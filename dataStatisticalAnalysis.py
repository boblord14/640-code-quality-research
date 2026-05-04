import csv
import os
import statistics

import scipy.stats


def main():
    bad_data = []
    with open("output/bad_repo_results.csv", newline="", encoding="utf-8") as reaper_file:
        reader = csv.reader(reaper_file)
        header = next(reader, None)  # skip header

        for line in reader:
            if not line:
                continue

            bad_data.append(float(line[1].strip()))

    good_data = []
    with open("output/good_repo_results.csv", newline="", encoding="utf-8") as reaper_file:
        reader = csv.reader(reaper_file)
        header = next(reader, None)  # skip header

        for line in reader:
            if not line:
                continue

            good_data.append(float(line[1].strip()))

    print("Repo Data Overviews:")
    print(f"Engineered Repos- mean: {statistics.mean(good_data)}, median: {statistics.median(good_data)}, size: {len(good_data)}")
    print(f"Nonengineered Repos- mean: {statistics.mean(bad_data)}, median: {statistics.median(bad_data)}, size: {len(bad_data)}")

    result = scipy.stats.mannwhitneyu(good_data, bad_data, alternative="greater")

    print("Mann Whitney U Test Results:")
    print("U Statistic: " + str(result.statistic))
    print("P-Value: " + str(result.pvalue))

    n1 = len(good_data)
    n2 = len(bad_data)
    effect_size = result.statistic / (n1 * n2)
    print("Effect size: " + str(effect_size))



if __name__ == "__main__":
    main()