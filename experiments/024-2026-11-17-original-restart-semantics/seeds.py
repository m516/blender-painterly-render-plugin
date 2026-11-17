"""Experiment 024: seed robustness of the top and left ratios for omp-restart:6 and :8.

Usage: python -I seeds.py. Renders at 1024 passes, seeds 0 (out/restart<T>) and 1-4
(out/seed<S>-restart<T>), against the reference PPM. Writes seeds.json: per seed, the top and
left ratios and the interior mean |d|, and the count of seeds where T=8 has the lower top ratio,
with its two-sided sign-test p.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python -I drops the script's folder from sys.path

from analyze import REF, metrics, read_ppm  # noqa: E402


def path_for(seed, t):
    if seed == 0:
        return os.path.join(HERE, "out", f"restart{t}", "image.ppm")
    return os.path.join(HERE, "out", f"seed{seed}-restart{t}", "image.ppm")


def main():
    ref = read_ppm(REF)
    rows = {}
    for seed in range(5):
        for t in (6, 8):
            m = metrics(read_ppm(path_for(seed, t)), ref)
            rows[f"seed{seed}-T{t}"] = {
                "top_over_interior": m["top_over_interior"],
                "left_over_interior": m["left_over_interior"],
                "interior_mean_abs": m["interior_mean_abs"],
                "whole_mean_abs": m["whole_mean_abs"],
            }
            print(
                f"seed {seed} T={t}: top/int {m['top_over_interior']:.3f} "
                f"left/int {m['left_over_interior']:.3f} "
                f"interior {m['interior_mean_abs']:.3f} whole {m['whole_mean_abs']:.3f}"
            )
    wins = sum(
        rows[f"seed{s}-T8"]["top_over_interior"] < rows[f"seed{s}-T6"]["top_over_interior"]
        for s in range(5)
    )
    out = {
        "per_run": rows,
        "T8_lower_top_ratio_wins": wins,
        "seeds": 5,
        "sign_test_two_sided_p": 2 * 0.5**wins if wins >= 2 else 1.0,
    }
    print(
        f"T=8 has the lower top ratio on {wins} of 5 seeds (two-sided sign test p for the count "
        f"{out['sign_test_two_sided_p']:.4f})"
    )
    with open(os.path.join(HERE, "seeds.json"), "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
