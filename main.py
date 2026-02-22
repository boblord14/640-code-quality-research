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


def main(argv=["boblord14/downscaling-optimization", "--max-commits", "10"]):
    argv = argv or sys.argv[1:]
    p = argparse.ArgumentParser(description="Clone a repository (or use local path) and run git_miner")
    p.add_argument("owner_repo", help="owner/repo (e.g. octocat/Hello-World) or local repo path")
    p.add_argument("--token", help="GitHub token (or set GITHUB_TOKEN) for private repo cloning")
    p.add_argument("--max-commits", type=int, default=None, help="Stop after this many commits (optional)")
    p.add_argument("--no-record-run", action="store_true", help="Do not write a run_log entry")
    args = p.parse_args(argv)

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
        n = git_miner.mine_history(repo_path, max_commits=args.max_commits, record_run=(not args.no_record_run))
        head = git_miner.extract_head_commit(repo_path)
        print(f"Mined {n} commits; HEAD {head.get('hash')} by {head.get('author_name')} at {head.get('timestamp')}")

        provider = "github"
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
        sampleData = sampling_algorithms.sample_systematic(commitData, len(commitData)//popSize, 222222)
        for commit in sampleData:
            print(commit)

        xmlData = run_srcml_on_repo_file(repo_path, "main/loadCharacter.cpp")
        aggdData = build_file_identifier_dataset({"loadCharacter.cpp": xmlData})

        with open("output/output.json", "w") as json_file:
            json.dump(aggdData, json_file, indent=4)

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        raise
    finally:
        if tmp_repo_dir:
            try:
                shutil.rmtree(tmp_repo_dir)
            except Exception:
                pass


if __name__ == "__main__":
    main()