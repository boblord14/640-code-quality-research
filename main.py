import argparse
import os
import sys
import tempfile
import shutil
import json
from git import Repo

from src import git_miner, db_utils
from src.da1_identifiers import build_file_identifier_dataset
from src.db_utils import exec_sql_file
from src.git_ingest import ingest_issues, ingest_pull_requests, ingest_ci
from src.git_ingest_helpers import collect_github_issues, collect_github_pulls, collect_github_actions_runs
from src.qual_clean_helpers import ensure_columns, clean_issues_db, clean_prs_db, clean_commits_db
from src import sampling_algorithms
from src.srcml_runner import run_srcml_on_repo_file
import xml.etree.ElementTree as ET


def cmd_analyze(args) -> None:
    """Run DA2 vocabulary analysis from DB. No network calls.

    Produces:
      <output_dir>/commit_clusters.png      k-means scatter (commit vocab)
      <output_dir>/identifier_clusters.png  k-means scatter (identifier vocab)
      <output_dir>/comment_clusters.png     k-means scatter (comment vocab)
      <output_dir>/alignment_report.txt     cluster inspection + alignment metrics
    """
    from src import da2_vocabulary
    import os

    out = args.output_dir
    os.makedirs(out, exist_ok=True)
    k = args.clusters

    # 1. Build vocabulary dataset from DB
    print("Building vocabulary dataset from DB...")
    dataset = da2_vocabulary.build_vocabulary_dataset(
        commit_limit=args.commit_limit,
        file_limit=args.file_limit,
    )

    commit_tokens = dataset["commit_tokens"]
    identifier_tokens = dataset["identifier_tokens"]
    comment_tokens = dataset["comment_tokens"]

    print(f"  commit tokens:     {len(commit_tokens)}")
    print(f"  identifier tokens: {len(identifier_tokens)}")
    print(f"  comment tokens:    {len(comment_tokens)}")

    # 2. k-means clustering + scatter plots
    sources = [
        ("commit", commit_tokens, "Commit Message Vocabulary"),
        ("identifier", identifier_tokens, "Code Identifier Vocabulary"),
        ("comment", comment_tokens, "Code Comment Vocabulary"),
    ]

    kmeans_labels = {}
    cluster_inspection = {}  # name -> {cluster_id: [top tokens]}
    for name, tokens, title in sources:
        if not tokens:
            print(f"  [{name}] no tokens – skipping k-means")
            kmeans_labels[name] = None
            cluster_inspection[name] = {}
            continue
        print(f"  Clustering {name} tokens (k={k})...")
        labels, vectors, _ = da2_vocabulary.cluster_vocabulary(tokens, k=k)
        kmeans_labels[name] = labels
        cluster_inspection[name] = da2_vocabulary.inspect_clusters(tokens, labels, top_n=10)
        coords = da2_vocabulary.reduce_dimensions(vectors, method="pca")
        da2_vocabulary.visualize_clusters(
            coords, labels, tokens,
            title=f"{title} – k-means (k={k})",
            output_path=os.path.join(out, f"{name}_clusters.png"),
        )
        print(f"    → {out}/{name}_clusters.png")

    # 3. Alignment metrics + report
    alignment = dataset.get("alignment", {})

    report_lines = ["VOCABULARY ALIGNMENT REPORT", "=" * 40, ""]

    source_titles = {
        "commit": "Commit Message Vocabulary",
        "identifier": "Code Identifier Vocabulary",
        "comment": "Code Comment Vocabulary",
    }
    for name, title in source_titles.items():
        clusters = cluster_inspection.get(name, {})
        if not clusters:
            continue
        report_lines += [f"{title} Clusters", "-" * 36]
        for cluster_id, top_tokens in sorted(clusters.items()):
            report_lines.append(f"  Cluster {cluster_id}: {', '.join(top_tokens)}")
        report_lines.append("")

    report_lines += ["Alignment Metrics", "=" * 40, ""]

    pair_names = {
        "commits_identifiers": ("commit", "identifier"),
        "commits_comments": ("commit", "comment"),
        "identifiers_comments": ("identifier", "comment"),
    }
    for key, (a, b) in pair_names.items():
        m = alignment.get(key)
        if not m:
            report_lines.append(f"{a} ↔ {b}: no data")
            continue
        report_lines += [
            f"{a} ↔ {b}",
            f"  Vocabulary overlap (Jaccard): {m['vocab_overlap']:.1%}",
            f"  Shared vocabulary size:       {m['shared_vocab_size']}",
            f"  Cluster similarity (ARI):     {m['cluster_similarity']:.3f}",
            "",
        ]

    report_path = os.path.join(out, "alignment_report.txt")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))
    print(f"  → {report_path}")

    for line in report_lines:
        print(line)


def _mine_code_artifacts(repo_path: str, file_limit: int = None) -> None:
    """Run srcML on the entire cloned repo directory, then store identifiers
    and comments to the DB.

    Must be called *before* the temp directory is cleaned up.  Clears existing
    rows first so re-running mine is idempotent.

    Silently exits if srcML is not installed rather than failing the whole
    mine stage.
    """
    from src import db_utils, srcml_runner
    from src import da1_identifiers
    from src import da2_vocabulary

    # Ensure new tables exist (idempotent)
    db_utils.exec_sql_file('data/schema.sql')

    # Clear previous run's data -- REMOVE IF YOU DO NOT WANT IT
    db_utils.exec_commit("TRUNCATE code_identifiers, code_comments;")

    # Single srcML call on the whole directory
    print("  Running srcML on repository directory...")
    try:
        dir_xml = srcml_runner.run_srcml_on_directory(repo_path)
    except RuntimeError as exc:
        print(f"  Warning: srcML unavailable - skipping code artifact mining ({exc})",
              file=sys.stderr)
        return
    except Exception as exc:
        print(f"  Warning: srcML failed - {exc}", file=sys.stderr)
        return

    # Parse the multi-unit document; each child <unit> is one source file
    try:
        root = ET.fromstring(dir_xml.encode("utf-8"))
    except ET.ParseError as exc:
        print(f"  Warning: could not parse srcML output - {exc}", file=sys.stderr)
        return

    units = [c for c in root if c.tag.split('}')[-1] == 'unit']
    if file_limit:
        units = units[:file_limit]

    print(f"  Processing {len(units)} source files...")

    id_rows = []
    cm_rows = []

    for unit in units:
        rel_path = unit.get('filename', '')
        unit_xml = ET.tostring(unit, encoding='unicode')

        # DA1 - identifiers
        try:
            for row in da1_identifiers.extract_identifiers_dom(unit_xml):
                id_rows.append({"fp": rel_path, "name": row["name"], "kind": row["kind"]})
        except Exception:
            pass

        # DA2 - comments
        try:
            for text in da2_vocabulary.extract_comments_from_srcml(unit_xml):
                if text.strip():
                    cm_rows.append({"fp": rel_path, "ct": text})
        except Exception:
            pass

    # Batch insert
    db_utils.exec_many(
        "INSERT INTO code_identifiers (file_path, name, kind) VALUES (%(fp)s, %(name)s, %(kind)s);",
        id_rows,
    )
    db_utils.exec_many(
        "INSERT INTO code_comments (file_path, comment_text) VALUES (%(fp)s, %(ct)s);",
        cm_rows,
    )

    print(f"    -> {len(id_rows)} identifiers, {len(cm_rows)} comments from {len(units)} files")


def mineCode(args):
    token = args.token or os.environ.get("GITHUB_TOKEN")
    owner_repo = args.owner_repo

    tmp_repo_dir = None
    repo_path = owner_repo

    try:
        # If given an owner/repo string and it's not a local path, clone it
        if "/" in owner_repo and not os.path.isdir(owner_repo):
            tmp_repo_dir = tempfile.mkdtemp(prefix="gitminer_")
            if token:
                clone_url = f"https://{token}@github.com/{owner_repo}.git"
            else:
                clone_url = f"https://github.com/{owner_repo}.git"
            print(f"Cloning {owner_repo} into {tmp_repo_dir}...")
            Repo.clone_from(clone_url, tmp_repo_dir)
            repo_path = tmp_repo_dir

        exec_sql_file("data/schema.sql")

        print(f"Mining repository at {repo_path}...")
        try:
            n = git_miner.mine_history(repo_path, max_commits=args.max_commits)
            head = git_miner.extract_head_commit(repo_path)
            print(f"Mined {n} commits; HEAD {head.get('hash')} by {head.get('author_name')} at {head.get('timestamp')}")
        except Exception as e:  # shallow clones can raise here; don't let it
            print(f"Warning: {e}")  # block the step below

        if tmp_repo_dir:  # dont blow up please
            _mine_code_artifacts(tmp_repo_dir, args.file_limit)

        provider = "github"
        if args.ingest:
            ingest_issues(provider, owner_repo, collect_github_issues(owner_repo))
            ingest_pull_requests(provider, owner_repo, collect_github_pulls(owner_repo))
            ingest_ci(provider, owner_repo, collect_github_actions_runs(owner_repo))

        ensure_columns()
        clean_issues_db()
        clean_prs_db()
        clean_commits_db()

        #  grab commit data, figure out how many commits we want, then pick that number of them(default args are a ton of commits but whatever)
        commitData = db_utils.exec_get_all("SELECT * FROM commits")
        popSize = sampling_algorithms.sample_size_proportion(len(commitData))
        sampleData = sampling_algorithms.sample_systematic(commitData, len(commitData) // popSize, 222222)
        for commit in sampleData:
            print(commit)

        # xmlData = run_srcml_on_repo_file(repo_path, "main/loadCharacter.cpp")
        # aggdData = build_file_identifier_dataset({"loadCharacter.cpp": xmlData})

        # with open("output/output.json", "w") as json_file:
            # json.dump(aggdData, json_file, indent=4)

        # I'm pretty sure the above bits aren't needed anymore because _mine_code_artifacts does it for me.

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)

    finally:
        if tmp_repo_dir:

            try:
                shutil.rmtree(tmp_repo_dir)
            except Exception:
                pass


def main(argv=None):
    if argv is None:
        argv = ["mine", "boblord14/downscaling-optimization", "--max-commits", "10", "--ingest"]
    argv = argv or sys.argv[1:]
    p = argparse.ArgumentParser(description="Clone a repository (or use local path) and run git_miner")
    subparser = p.add_subparsers(dest="choice", help="Mine or Analyze")

    mineparser = subparser.add_parser("mine", help="Mine Mode")
    analyzeparser = subparser.add_parser("analyze", help="Analyze Mode")

    mineparser.add_argument("owner_repo", help="owner/repo (e.g. octocat/Hello-World) or local repo path")
    mineparser.add_argument("--token", help="GitHub token (or set GITHUB_TOKEN) for private repo cloning")
    mineparser.add_argument("--max-commits", type=int, default=None, help="Stop after this many commits (optional)")
    mineparser.add_argument("--file-limit", type=int, default=100, help="How many files to look at in the repo")
    mineparser.add_argument("--no-record-run", action="store_true", help="Do not write a run_log entry")
    mineparser.add_argument("--ingest", action="store_true", help="Run ingest functions")

    analyzeparser.add_argument("--output-dir", help="Output directory to write results to")
    analyzeparser.add_argument("--clusters", type=int, help="Number of clusters to run")
    analyzeparser.add_argument("--commit-limit", type=int, default=100, help="Commit limit to analyze")
    analyzeparser.add_argument("--file-limit", type=int, default=100, help="How many files to look at in the repo")

    args = p.parse_args(argv)

    if args.choice == "mine":
        mineCode(args)
    elif args.choice == "analyze":
        cmd_analyze(args)


if __name__ == "__main__":
    main()
