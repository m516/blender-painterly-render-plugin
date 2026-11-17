"""Experiment 024: noise-floor fit rms^2 = a / P + b for the image chain and omp-restart:8.

Usage: python -I fit_floor.py. rms^2 is the mean over pixels and channels of
(oracle - reference)^2 in grey levels squared. With two pass counts P (1024 and 4096) the
model has an exact two-point solution: a = (m1 - m2) / (1/P1 - 1/P2), b = m2 - a / P2.
Results are written to results.json under "noise_floor".
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python -I drops the script's folder from sys.path

from analyze import IMAGE_CHAIN, REF, metrics, read_ppm  # noqa: E402

WINNER = 8
ORIG_4096_IMAGE = (
    "/tmp/claude-1001/-scratch-code-little-puzzles-43-blender-smallpaint/"
    "44c4a59c-b3c5-4430-84ef-5481e696a217/scratchpad/orig-vs/oracle4096/image.ppm"
)


def mean_sq(path, ref):
    a = read_ppm(path)
    return float(((a - ref) ** 2).mean())


def fit(m1, p1, m2, p2):
    a = (m1 - m2) / (1.0 / p1 - 1.0 / p2)
    b = m2 - a / p2
    return {"a": a, "b": b, "rms2_1024": m1, "rms2_4096": m2}


def main():
    ref = read_ppm(REF)
    out = {}
    out["image"] = fit(mean_sq(IMAGE_CHAIN, ref), 1024, mean_sq(ORIG_4096_IMAGE, ref), 4096)
    win = os.path.join(HERE, "out", f"restart{WINNER}", "image.ppm")
    win4 = os.path.join(HERE, "out", f"p4096-restart{WINNER}", "image.ppm")
    out[f"omp-restart:{WINNER}"] = fit(mean_sq(win, ref), 1024, mean_sq(win4, ref), 4096)
    for k, v in out.items():
        print(
            f"{k:16s} a {v['a']:.3f} b {v['b']:.3f} "
            f"rms2(1024) {v['rms2_1024']:.3f} rms2(4096) {v['rms2_4096']:.3f}"
        )
    path = os.path.join(HERE, "results.json")
    with open(path) as f:
        res = json.load(f)
    res["noise_floor"] = out
    res["runs_4096"] = {
        "image": metrics(read_ppm(ORIG_4096_IMAGE), ref),
        f"omp-restart:{WINNER}": metrics(
            read_ppm(os.path.join(HERE, "out", f"p4096-restart{WINNER}", "image.ppm")), ref
        ),
        "omp-restart:6": metrics(
            read_ppm(os.path.join(HERE, "out", "p4096-restart6", "image.ppm")), ref
        ),
    }
    with open(path, "w") as f:
        json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
