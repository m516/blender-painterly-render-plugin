# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experiment 022, Diagnosis: look metric and Cycles bias of each controlled variant of the
cycles-mode draw.

Run (venv python, -I): diagnose.py [--data <test-builds>/look-6a1a221/diag] [--only SCENE]
Reads <data>/out/<scene>/<variant>/seed-*.npy (64 passes, seeds 1-8; ``cycles`` = Cycles, 64
samples),
<data>/out/labels (material label render) and writes diagnosis.json beside this file.

Look: judge.verdict of each variant against the same scene's ``S0`` (smallpaint) with the Cycles
ensemble as
geometry and grain reference. Bias: per key (mean of one channel over an eroded material mask,
015's keys)
ensemble.compare_ensembles against Cycles, two-sided, Holm at alpha 0.01 over the 8 keys.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "analysis"))
import judge as jd  # noqa: E402
import look_metric as lm  # noqa: E402
from painterly_analysis import ensemble  # noqa: E402

DATA = Path("/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221/diag")
LABELS = {"cbox_Material": 1, "cbox_red": 2, "cbox_green": 3, "box_Material": 4}
# 015's keys: key -> (label, channel)
KEYS = {
    "boxes.r": ("box_Material", 0),
    "boxes.g": ("box_Material", 1),
    "boxes.b": ("box_Material", 2),
    "white.r": ("cbox_Material", 0),
    "white.g": ("cbox_Material", 1),
    "white.b": ("cbox_Material", 2),
    "red.r": ("cbox_red", 0),
    "green.g": ("cbox_green", 1),
}
ERODE = 3


def masks(data: Path) -> dict:
    lab = np.round(np.load(data / "out/labels/seed-01.npy")[..., 0]).astype(int)
    out = {}
    for name, v in LABELS.items():
        out[name] = ndi.binary_erosion(
            lab == v,
            structure=ndi.generate_binary_structure(2, 1),
            iterations=ERODE,
            border_value=0,
        )
    return out


def keyvals(img, m):
    return {k: float(img[..., ch][m[lab]].mean(dtype=np.float64)) for k, (lab, ch) in KEYS.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--only")
    a = ap.parse_args()
    M = masks(a.data)
    res = {}
    for sdir in sorted((a.data / "out").iterdir()):
        if not sdir.is_dir() or sdir.name == "labels" or (a.only and sdir.name != a.only):
            continue
        scene = sdir.name
        cyc_dir = sdir / "cycles"
        if scene == "cornell":
            cyc_dir = a.data.parent / "e15/cycles"
        cyc = sorted(cyc_dir.glob("seed-*.npy"))
        geo = lm.geometry_image(cyc)
        grain = lm.ensemble_stats(cyc, geo)
        ref = lm.ensemble_stats(sorted((sdir / "S0").glob("seed-*.npy")), geo)
        ref_ok = (
            bool(np.isfinite(ref["aniso"]).all() and np.isfinite(ref["edge_align"]).all())
            and ref["mask_fraction"] > 0.01
        )
        ckeys = [keyvals(np.load(f), M) for f in cyc]
        res[scene] = {}
        # seed-to-seed variance of the pixel (luminance), median over the pixels that Cycles lights
        # (mean luminance > 0.05), relative to the hash-grain variant H_hash:
        # near 0 = the image is (almost) the same for every seed, i.e. its structure is a bias-like
        # fixed pattern.
        lit = geo > 0.05  # pixels that Cycles lights

        def med_var(fs, lit):
            L = lm.load_stack(fs)
            return float(np.median(L.var(0, ddof=1)[lit]))

        hv = med_var(sorted((sdir / "H_hash").glob("seed-*.npy")), lit)
        for vdir in sorted(sdir.iterdir()):
            files = sorted(vdir.glob("seed-*.npy"))
            if not vdir.is_dir() or len(files) < 8:
                continue
            v = vdir.name
            st = lm.ensemble_stats(files, geo)
            if ref_ok:
                verd = jd.verdict(ref, st, grain)
            else:  # no usable smallpaint reference (glossy scene): row-locked against the Cycles
                # grain only
                hi = jd.mean_interval(grain["aniso"], len(st["aniso"]))[1]
                verd = {
                    "stats": {k: {"inside": False} for k in jd.FINGERPRINT},
                    "stroke_like": None,
                    "row_locked_bound": hi,
                    "row_locked": bool(np.nanmean(st["aniso"]) > hi),
                }
            vkeys = [keyvals(np.load(f), M) for f in files]
            cmp_ = ensemble.compare_ensembles(vkeys, ckeys, list(KEYS))
            ratios = {
                k: float(np.mean([x[k] for x in vkeys]) / np.mean([x[k] for x in ckeys]))
                for k in KEYS
            }
            res[scene][v] = {
                "n": len(files),
                "look": {k: float(np.nanmean(st[k])) for k in lm.STAT_NAMES if k in jd.FINGERPRINT},
                "inside": {k: verd["stats"][k]["inside"] for k in jd.FINGERPRINT},
                "n_inside": sum(verd["stats"][k]["inside"] for k in jd.FINGERPRINT)
                if ref_ok
                else None,
                "stroke_like": verd["stroke_like"],
                "row_locked": verd["row_locked"],
                "row_locked_bound": verd["row_locked_bound"],
                "mask_fraction": st["mask_fraction"],
                "seed_var_vs_hash": med_var(files, lit) / hv,
                "ratios": ratios,
                "ratio_min": min(ratios.values()),
                "ratio_max": max(ratios.values()),
                "p": cmp_.pvalues,
                "min_p": min(cmp_.pvalues.values()),
                "min_attainable_p": cmp_.min_attainable_p,
                "n_rejected": int(sum(cmp_.rejected.values())),
                "rejected": cmp_.rejected,
            }
            r = res[scene][v]
            print(
                f"{scene:8s} {v:26s} aniso {r['look']['aniso']:6.2f} "
                f"rho {r['look']['rho_row']:6.3f} "
                f"inside {r['n_inside']}/8 stroke={r['stroke_like']!s:5} "
                f"rowlock={r['row_locked']!s:5} "
                f"ratio {r['ratio_min']:.3f}-{r['ratio_max']:.3f} "
                f"rej {r['n_rejected']}/8 minp {r['min_p']:.1e} "
                f"mask {r['mask_fraction']:.2f} svar {r['seed_var_vs_hash']:.3f}",
                flush=True,
            )
    (HERE / "diagnosis.json").write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
