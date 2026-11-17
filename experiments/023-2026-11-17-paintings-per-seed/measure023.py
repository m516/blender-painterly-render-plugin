# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experiment 023: bias, seed variance, persistence and look of the one-painting-per-seed variants.

Run with the project venv, plain Python, from anywhere:  measure023.py [--out results.json]

Reads the renders under test-builds/look-6a1a221 (diag/out/cornell/<variant>/seed-NN.npy for Cornell, 64 passes
unless named _256; showcase023/<scene>__<variant>__sNN__pPASSES.npy for the showcase scenes; showcase/ for 022's
smallpaint, current-cycles and Cycles renders). Uses 022's diagnose.py (masks, keys), judge.py (verdict) and
look_metric.py (statistics) unchanged, and adds the deviation-from-Cycles form of the look (``dev_stats``).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "experiments" / "022-2026-11-17-painterly-look-metric"))
sys.path.insert(0, str(REPO / "analysis"))
import diagnose as dg  # noqa: E402  (022)
import judge as jd  # noqa: E402  (022)
import look_metric as lm  # noqa: E402  (022)
from painterly_analysis import ensemble  # noqa: E402

TB = Path("/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221")
DIAG = TB / "diag"
SH22 = TB / "showcase"
SH23 = TB / "showcase023"
SCENES = ("materials", "suzanne", "reference")
CORNELL_VARIANTS = ("S0", "C0", "P0", "P1", "P2", "P3", "M1")
CHANNELS = ("r", "g", "b")


def files(d: Path, pattern: str = "seed-*.npy"):
    return sorted(d.glob(pattern))


def cycles_files():
    return files(TB / "e15" / "cycles")


def rms(a, b):
    return float(np.sqrt(np.mean((a[..., :3].astype(np.float64) - b[..., :3].astype(np.float64)) ** 2)))


# ---- deviation form: r_i = I_i - mean(Cycles), normalised and clipped as look_metric.residuals ----------------
def dev_fields(paths, cm):
    stack = lm.load_stack(paths)
    raw = stack - cm[None]
    scale = np.sqrt(ndi.gaussian_filter(np.mean(raw**2, 0), lm.SCALE_SIGMA))
    ok = (scale > lm.FLOOR * np.median(scale[scale > 0])) & (cm > 0)
    mask = ndi.binary_erosion(ok, iterations=lm.ERODE)
    r = np.clip(raw / np.where(scale > 0, scale, 1.0), -lm.CLIP, lm.CLIP)
    return r, scale, mask


def _geo_tensor(geo, mask):
    g = geo / np.maximum(ndi.gaussian_filter(geo, 8), 1e-6)
    return lm._tensor(g, lm.EDGE_SIGMA, mask, lm.TILE)


def dev_stats(paths, cm, geo):
    r, _, mask = dev_fields(paths, cm)
    ecoh, ephi = _geo_tensor(geo, mask)
    rows = [lm.render_stats(r[i], None, mask, ephi, ecoh) for i in range(r.shape[0])]
    out = {k: [row[k] for row in rows] for k in lm.STAT_NAMES}
    out["mask_fraction"] = float(mask.mean())
    return out


def dev_point(paths, cm, geo):
    """Statistics of one image: the mean of the candidate minus the Cycles mean, normalised by the candidate's own
    per-render deviation scale (the reference point the brief asks for: smallpaint's mean image minus Cycles)."""
    r, scale, mask = dev_fields(paths, cm)
    mean_img = lm.load_stack(paths).mean(0)
    rm = np.clip((mean_img - cm) / np.where(scale > 0, scale, 1.0), -lm.CLIP, lm.CLIP)
    ecoh, ephi = _geo_tensor(geo, mask)
    st = lm.render_stats(rm, None, mask, ephi, ecoh)
    return {k: float(st[k]) for k in jd.FINGERPRINT} | {"aniso": float(st["aniso"])}


def verdict_summary(v):
    return {
        "stroke_like": v["stroke_like"], "row_locked": v["row_locked"], "row_locked_bound": v["row_locked_bound"],
        "n_inside": sum(v["stats"][k]["inside"] for k in jd.FINGERPRINT),
        "inside": {k: v["stats"][k]["inside"] for k in jd.FINGERPRINT},
        "candidate_mean": {k: v["stats"][k]["candidate_mean"] for k in jd.FINGERPRINT},
        "reference_interval": {k: v["stats"][k]["reference_interval"] for k in jd.FINGERPRINT},
    }


def bias(vfiles, cfiles, M):
    ck = [dg.keyvals(np.load(f), M) for f in cfiles]
    vk = [dg.keyvals(np.load(f), M) for f in vfiles]
    cmp_ = ensemble.compare_ensembles(vk, ck, list(dg.KEYS))
    ratios = {k: float(np.mean([x[k] for x in vk]) / np.mean([x[k] for x in ck])) for k in dg.KEYS}
    sd = {k: float(np.std([x[k] for x in vk], ddof=1)) for k in dg.KEYS}
    return {
        "n": len(vfiles), "ratio": ratios, "ratio_min": min(ratios.values()), "ratio_max": max(ratios.values()),
        "p": cmp_.pvalues, "min_p": min(cmp_.pvalues.values()), "rejected": cmp_.rejected,
        "n_rejected": int(sum(cmp_.rejected.values())), "min_attainable_p": cmp_.min_attainable_p, "sd_key": sd,
    }


def showcase_bias(vfiles, cfiles):
    """Whole-image mean per channel (linear), 3 keys, against the Cycles ensemble."""
    cm = [np.load(f)[..., :3].mean((0, 1)).astype(np.float64) for f in cfiles]
    vm = [np.load(f)[..., :3].mean((0, 1)).astype(np.float64) for f in vfiles]
    ck = [dict(zip(CHANNELS, x)) for x in cm]
    vk = [dict(zip(CHANNELS, x)) for x in vm]
    cmp_ = ensemble.compare_ensembles(vk, ck, list(CHANNELS))
    ratios = {c: float(np.mean([x[c] for x in vk]) / np.mean([x[c] for x in ck])) for c in CHANNELS}
    return {"n": len(vfiles), "ncycles": len(cfiles), "ratio": ratios, "p": cmp_.pvalues,
            "rejected": cmp_.rejected, "n_rejected": int(sum(cmp_.rejected.values())),
            "min_attainable_p": cmp_.min_attainable_p}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE / "results.json")
    a = ap.parse_args()
    res = {"cornell": {}, "showcase": {}, "persistence": {}, "look": {}}
    M = dg.masks(DIAG)
    cyc = cycles_files()
    cyc_mean = np.stack([np.load(f)[..., :3] for f in cyc]).mean(0)

    # (a) bias, Cornell: 8 keys, compare_ensembles vs the Cycles ensemble (e15/cycles, 64 samples)
    cornell_p = {v: files(DIAG / "out" / "cornell" / v) for v in CORNELL_VARIANTS}
    for v, fs in cornell_p.items():
        res["cornell"][v] = bias(fs, cyc, M)
    # (b) seed-variance inflation per key: SD over seeds / SD of P0
    p0 = res["cornell"]["P0"]["sd_key"]
    res["cornell_seed_sd_ratio_to_P0"] = {
        v: {k: res["cornell"][v]["sd_key"][k] / p0[k] for k in dg.KEYS} for v in ("P1", "P2", "P3", "C0", "M1")}
    res["cornell_seed_sd_ratio_to_P0_median"] = {
        v: float(np.median(list(res["cornell_seed_sd_ratio_to_P0"][v].values()))) for v in ("P1", "P2", "P3", "C0", "M1")}

    # (c) persistence (Cornell, seeds 1 and 2)
    pers = {}
    for name, v64, v256 in (("P2", "P2", "P2_256"), ("C0", "C0", "C0_256")):
        d = {}
        for s in (1, 2):
            i64 = np.load(DIAG / "out" / "cornell" / v64 / f"seed-{s:02d}.npy")
            i256 = np.load(DIAG / "out" / "cornell" / v256 / f"seed-{s:02d}.npy")
            d[f"seed{s}"] = {"rms_64_vs_256": rms(i64, i256),
                             "rms_256_vs_cycles_mean": rms(i256, cyc_mean),
                             "rms_64_vs_cycles_mean": rms(i64, cyc_mean)}
        d["rms_256_seed1_vs_seed2"] = rms(np.load(DIAG / "out" / "cornell" / v256 / "seed-01.npy"),
                                          np.load(DIAG / "out" / "cornell" / v256 / "seed-02.npy"))
        d["rms_64_seed1_vs_seed2"] = rms(np.load(DIAG / "out" / "cornell" / v64 / "seed-01.npy"),
                                         np.load(DIAG / "out" / "cornell" / v64 / "seed-02.npy"))
        pers[name] = d
    res["persistence"]["cornell"] = pers
    res["persistence"]["cycles_ensemble_note"] = "Cycles mean = mean of 8 Cycles renders (64 samples); its own noise is part of the RMS to it."

    # (d) look, Cornell: seed residual (022) and deviation from Cycles (this experiment)
    geo_c = lm.geometry_image(cyc)
    grain_c = lm.ensemble_stats(cyc, geo_c)
    ref_c = lm.ensemble_stats(cornell_p["S0"], geo_c)
    cm_c = geo_c  # the Cycles mean luminance (geometry_image = mean of the luminance stack)
    ref_dev_c = dev_stats(cornell_p["S0"], cm_c, geo_c)
    res["look"]["cornell"] = {"S0_mask_fraction": ref_c["mask_fraction"], "residual": {}, "deviation": {}}
    for v in ("P0", "P2", "P3", "C0", "P1", "M1"):
        st = lm.ensemble_stats(cornell_p[v], geo_c)
        res["look"]["cornell"]["residual"][v] = verdict_summary(jd.verdict(ref_c, st, grain_c))
        res["look"]["cornell"]["residual"][v]["aniso_mean"] = float(np.nanmean(st["aniso"]))
        dv = dev_stats(cornell_p[v], cm_c, geo_c)
        res["look"]["cornell"]["deviation"][v] = verdict_summary(jd.verdict(ref_dev_c, dv, grain_c))
        res["look"]["cornell"]["deviation"][v]["aniso_mean"] = float(np.nanmean(dv["aniso"]))
        res["look"]["cornell"]["deviation"][v]["mask_fraction"] = dv["mask_fraction"]
    res["look"]["cornell"]["deviation"]["S0_mean_image_point"] = dev_point(cornell_p["S0"], cm_c, geo_c)

    # Showcase scenes: 022's smallpaint (12 seeds) and Cycles (12 seeds) and current-cycles (022, seeds 1-8); P0, P2 (023)
    for sc in SCENES:
        s12 = files(SH22, f"{sc}__painterly-smallpaint__s*.npy")
        c12 = files(SH22, f"{sc}__cycles__s*.npy")
        cur8 = files(SH22, f"{sc}__painterly-cycles__s0[1-8].npy")
        p0_8 = files(SH23, f"{sc}__P0__s0[1-8]__p64.npy")
        p2_8 = files(SH23, f"{sc}__P2__s0[1-8]__p64.npy")
        p2_256 = files(SH23, f"{sc}__P2__s0[1-2]__p256.npy")
        assert len(s12) == 12 and len(c12) == 12 and len(cur8) == 8, (sc, len(s12), len(c12), len(cur8))
        assert len(p0_8) == 8 and len(p2_8) == 8, (sc, len(p0_8), len(p2_8))
        res["showcase"][sc] = {
            "smallpaint_vs_cycles": showcase_bias(s12, c12),
            "current_cycles_022_vs_cycles": showcase_bias(cur8, c12),
            "P0_vs_cycles": showcase_bias(p0_8, c12),
            "P2_vs_cycles": showcase_bias(p2_8, c12),
            "P2_256_vs_cycles_n2": "not tested: 2 vs 12 renders cannot reject (power guard, min attainable p 0.011 > 0.01/3)",
        }
        geo = lm.geometry_image(c12)
        grain = lm.ensemble_stats(c12, geo)
        ref = lm.ensemble_stats(s12, geo)
        cm = geo  # Cycles mean luminance
        ref_dev = dev_stats(s12, cm, geo)
        look = {"S_mask_fraction": ref["mask_fraction"], "residual": {}, "deviation": {}}
        for name, fs in (("C0_022", cur8), ("P0", p0_8), ("P2", p2_8)):
            st = lm.ensemble_stats(fs, geo)
            look["residual"][name] = verdict_summary(jd.verdict(ref, st, grain))
            look["residual"][name]["aniso_mean"] = float(np.nanmean(st["aniso"]))
            dv = dev_stats(fs, cm, geo)
            look["deviation"][name] = verdict_summary(jd.verdict(ref_dev, dv, grain))
            look["deviation"][name]["aniso_mean"] = float(np.nanmean(dv["aniso"]))
        look["deviation"]["S_mean_image_point"] = dev_point(s12, cm, geo)
        res["look"][sc] = look
        print("showcase", sc, "done", flush=True)

    res["look"]["note"] = ("P3 is not rendered on the showcase scenes (brief iii lists P0 and P2 only). Residual form: 022's "
                           "judge.verdict against smallpaint (S0 for Cornell with 8 seeds; smallpaint 12 seeds on showcase) "
                           "with Cycles as geometry and grain. Deviation form: r_i = I_i - mean(Cycles), normalised and "
                           "clipped as look_metric.residuals, the same reference and grain.")
    a.out.write_text(json.dumps(res, indent=1, default=float) + "\n")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
