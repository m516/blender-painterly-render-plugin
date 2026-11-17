# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experiment 022: per-class statistics, class separation tests and the metric verdicts ->
results.json.

Run (venv python, -I): analyse.py [--data /scratch/.../look-6a1a221]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "analysis"))
import judge as jd  # noqa: E402
import look_metric as lm  # noqa: E402
from painterly_analysis.ensemble import holm, permutation_pvalue  # noqa: E402

DATA = Path("/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221")
SCENES = ("reference", "materials", "textures", "suzanne")
# class -> showcase mode / 015 variant
CLASSES = {
    "smallpaint": ("painterly-smallpaint", "V0"),
    "streak": ("painterly-cycles", "V3"),
    "grain": ("cycles", "V1"),
}
STATS = tuple(s for s in lm.STAT_NAMES)


def groups(data: Path) -> dict:
    g = {}
    for sc in SCENES:
        for cls, (mode, _) in CLASSES.items():
            g[f"{sc}/{cls}"] = sorted((data / "showcase").glob(f"{sc}__{mode}__s*.npy"))
    for name, d in (("V0", "V0"), ("V1", "V1"), ("V2", "V2"), ("V3", "V3"), ("Cycles", "cycles")):
        g[f"cornell015/{name}"] = sorted((data / "e15" / d).glob("seed-*.npy"))
    return g


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DATA)
    args = ap.parse_args()
    G = groups(args.data)
    geo = {}
    for sc in SCENES:
        geo[sc] = lm.geometry_image(G[f"{sc}/grain"])
    geo["cornell015"] = lm.geometry_image(G["cornell015/Cycles"])
    S = {name: lm.ensemble_stats(paths, geo[name.split("/")[0]]) for name, paths in G.items()}
    res = {"n_renders": {k: len(v) for k, v in G.items()}, "stats": {}, "tests": {}, "verdicts": {}}
    for name, st in S.items():
        res["stats"][name] = {
            k: {
                "mean": float(np.nanmean(st[k])),
                "sd": float(np.nanstd(st[k], ddof=1)),
                "values": [float(x) for x in st[k]],
            }
            for k in STATS
        }
        res["stats"][name]["hist"] = np.mean(st["hist"], 0).tolist()
        res["stats"][name]["mask_fraction"] = st["mask_fraction"]
    # pairwise class tests per scene: permutation p-value (two-sided) on per-render values, Holm
    # over statistics
    pairs = (("smallpaint", "streak"), ("smallpaint", "grain"), ("streak", "grain"))
    for sc in (*SCENES,):
        for a, b in pairs:
            ps = {k: permutation_pvalue(S[f"{sc}/{a}"][k], S[f"{sc}/{b}"][k]) for k in STATS}
            rej = holm(ps, 0.01)
            res["tests"][f"{sc}:{a}-vs-{b}"] = {
                k: {"p": ps[k], "holm_reject": rej[k]} for k in STATS
            }
    for a, b in (("V0", "V3"), ("V0", "V1"), ("V3", "V1"), ("V1", "Cycles")):
        ps = {
            k: permutation_pvalue(S[f"cornell015/{a}"][k], S[f"cornell015/{b}"][k]) for k in STATS
        }
        rej = holm(ps, 0.01)
        res["tests"][f"cornell015:{a}-vs-{b}"] = {
            k: {"p": ps[k], "holm_reject": rej[k]} for k in STATS
        }
    # metric verdicts: every candidate class against smallpaint of the same scene
    for sc in SCENES:
        for cls in ("streak", "grain"):
            res["verdicts"][f"{sc}/{cls}"] = jd.verdict(
                S[f"{sc}/smallpaint"], S[f"{sc}/{cls}"], S[f"{sc}/grain"]
            )
        # self-check: leave the last seed out of the reference and judge the left-out half as a
        # candidate
    for cand in ("V1", "V2", "V3", "Cycles"):
        res["verdicts"][f"cornell015/{cand}"] = jd.verdict(
            S["cornell015/V0"], S[f"cornell015/{cand}"], S["cornell015/Cycles"]
        )
    # self-consistency: split each smallpaint ensemble into halves; the second half judged against
    # the first
    for sc in SCENES:
        paths = G[f"{sc}/smallpaint"]
        a, b = paths[::2], paths[1::2]
        res["verdicts"][f"{sc}/smallpaint-split-half"] = jd.verdict(
            lm.ensemble_stats(a, geo[sc]), lm.ensemble_stats(b, geo[sc]), S[f"{sc}/grain"]
        )
    (HERE / "results.json").write_text(json.dumps(res, indent=1))
    for k, v in res["verdicts"].items():
        print(
            f"{k:34s} stroke_like={v['stroke_like']!s:5} row_locked={v['row_locked']!s:5} inside="
            + ",".join(s for s, d in v["stats"].items() if d["inside"])
        )


if __name__ == "__main__":
    main()
