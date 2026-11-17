# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experiment 023, many seeds: the mean test, the 8-seed artefact, the typical render, the
paintings knob, the look of the painting and the persistence decomposition.

Adds the ``many_seeds`` and ``persistence_decomposition`` keys to results.json and keeps every key
the first round (measure023.py) wrote.

Run with the project venv, plain Python:  many023.py [--out results.json]

Cornell, 64 passes, row chain, bounce cycles. Variants (paintings per render = passes / shift
interval): P2 (1 painting, 256 seeds), P3 (4 paintings, 64 seeds), P4 (16 paintings, 64 seeds),
P0 (64 paintings, 64 seeds). Reference: the Cycles ensemble e15/cycles (8 renders, 64 samples);
its value per key is the mean of the 8 renders.

(a) Mean test: each variant's seeds are split into 16 blocks of equal size in seed order (16 seeds
    per block for P2, 4 for the others). The block means of each key minus the Cycles value are
    tested with ensemble.sign_flip_pvalue (two-sided, exact: 2**16 patterns); Holm over the 8 keys
    at alpha 0.01.
(b) 8-seed artefact: 1000 subsets of 8 seeds (numpy Generator seed 0, without replacement within a
    subset) of P2's 256 seeds and of P0's 64 seeds, each run through ensemble.compare_ensembles
    against the Cycles ensemble.
(c) Typical render: median, mean, fraction of seeds below the Cycles value, sample skewness, and
    SD relative to P0.
(d) Knob: paintings per render against the median ratio to Cycles, fraction below, and SD ratio
    to P0, per key.
(e) Look: 022's fingerprint statistics on the deviation r_i = I_i - mean(Cycles) for each P2 seed
    (0.5th to 99.5th percentile over the 256 seeds) and at smallpaint's painting point; 022's
    row-lock flag on the seed residual.
(f) Persistence: d^2 = p^2 + n^2 at 64 passes and p^2 + n^2/4 at 256 passes, from RMS(seed 1 -
    seed 2).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import stats as sps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "analysis"))
sys.path.insert(0, str(HERE.parents[1] / "experiments" / "022-2026-11-17-painterly-look-metric"))
import diagnose as dg  # noqa: E402  (022)
import judge as jd  # noqa: E402  (022)
import look_metric as lm  # noqa: E402  (022)
import measure023 as m23  # noqa: E402  (023, first round: files, rms, cycles_files)
from measure023 import dev_point, dev_stats  # noqa: E402
from painterly_analysis import ensemble  # noqa: E402

KEYS = list(dg.KEYS)
N_BLOCKS = 16
ALPHA = 0.01
SUBSETS = 1000
SUBSET_SIZE = 8
# variant folder -> (paintings per render, label)
VARIANTS = {"P2": 1, "P3": 4, "P4": 16, "P0": 64}


def keyvals_list(files, M):
    return [dg.keyvals(np.load(f), M) for f in files]


def column(kv, key):
    return np.array([x[key] for x in kv], dtype=np.float64)


def cycles_reference(cyc_kv):
    """Per key: the mean of the Cycles renders (the reference value) and its SE over them."""
    ref, se = {}, {}
    for k in KEYS:
        x = column(cyc_kv, k)
        ref[k] = float(x.mean())
        se[k] = float(x.std(ddof=1) / math.sqrt(len(x)))
    return ref, se


def block_test(kv, ref):
    """(a): 16 equal blocks in seed order; sign-flip test of the block means about Cycles."""
    n = len(kv)
    blocks = np.array_split(np.arange(n), N_BLOCKS)
    pvals, bmeans = {}, {}
    for k in KEYS:
        x = column(kv, k)
        bm = np.array([x[b].mean() for b in blocks])
        bmeans[k] = bm
        pvals[k] = ensemble.sign_flip_pvalue(bm - ref[k], "two-sided")
    rejected = ensemble.holm(pvals, ALPHA)
    rows = {}
    for k in KEYS:
        x = column(kv, k)
        mean = float(x.mean())
        sd = float(x.std(ddof=1))
        se = sd / math.sqrt(n)
        rows[k] = {
            "mean": mean,
            "sd": sd,
            "se": se,
            "ratio": mean / ref[k],
            "se_ratio": se / ref[k],
            # z = (mean - ref)/SE = (ratio - 1)/(SE/ref): the t-like size of the mean's offset
            "z": (mean - ref[k]) / se,
            "block_size": int(len(blocks[0])),
            "block_mean_min": float(bmeans[k].min()),
            "block_mean_max": float(bmeans[k].max()),
            "p": pvals[k],
            "rejected": bool(rejected[k]),
        }
    return {
        "n": n,
        "n_blocks": N_BLOCKS,
        "min_attainable_p": 2.0 / 2**N_BLOCKS,
        "per_key": rows,
        "n_rejected": int(sum(rejected.values())),
    }


def subset_test(kv, cyc_kv, rng_seed=0):
    """(b): 1000 random 8-seed subsets through compare_ensembles against the Cycles ensemble."""
    rng = np.random.default_rng(rng_seed)
    n_any = 0
    counts = []
    per_key = {k: 0 for k in KEYS}
    for _ in range(SUBSETS):
        idx = rng.choice(len(kv), SUBSET_SIZE, replace=False)
        cmp_ = ensemble.compare_ensembles([kv[i] for i in idx], cyc_kv, KEYS, alpha=ALPHA)
        n_rej = int(sum(cmp_.rejected.values()))
        counts.append(n_rej)
        n_any += n_rej > 0
        for k in KEYS:
            per_key[k] += int(cmp_.rejected[k])
    counts = np.array(counts)
    return {
        "subsets": SUBSETS,
        "subset_size": SUBSET_SIZE,
        "rng": f"numpy default_rng({rng_seed}), without replacement within a subset",
        "fraction_any_rejected": float(n_any / SUBSETS),
        "mean_rejected_keys": float(counts.mean()),
        "rejections_histogram": {int(i): int(np.sum(counts == i)) for i in range(len(KEYS) + 1)},
        "fraction_rejected_per_key": {k: per_key[k] / SUBSETS for k in KEYS},
    }


def typical(kv, ref, sd_p0):
    """(c): per key, median, mean, fraction below Cycles, sample skewness, SD relative to P0."""
    out = {}
    for k in KEYS:
        x = column(kv, k)
        out[k] = {
            "median": float(np.median(x)),
            "mean": float(x.mean()),
            "median_ratio": float(np.median(x) / ref[k]),
            "fraction_below": float(np.mean(x < ref[k])),
            "skewness": float(sps.skew(x, bias=False)),
            "sd": float(x.std(ddof=1)),
            "sd_ratio_to_P0": float(x.std(ddof=1) / sd_p0[k]),
        }
    return out


def look_seeds(p2_files, s0_files, cyc_files, p0_files):
    """(e): 022's fingerprint statistics on r = I_seed - mean(Cycles) for each P2 seed (the
    spread), smallpaint's painting point (mean of S0's 8 seeds minus mean(Cycles)), and 022's
    row-lock flag (aniso against its bound) on the seed residual (ensemble_stats + judge.verdict)
    for P0 and P2."""
    geo = lm.geometry_image(cyc_files)
    cm = geo  # Cycles mean luminance, as in measure023
    dv = dev_stats(p2_files, cm, geo)
    point = dev_point(s0_files, cm, geo)
    stats = {}
    for k in jd.FINGERPRINT:
        x = np.asarray(dv[k], dtype=np.float64)
        lo, hi = (float(v) for v in np.nanpercentile(x, [0.5, 99.5]))
        stats[k] = {
            "p2_median": float(np.nanmedian(x)),
            "p2_p0_5": lo,
            "p2_p99_5": hi,
            "smallpaint_point": point[k],
            "inside_p2_99": bool(lo <= point[k] <= hi),
            "smallpaint_percentile_rank": float(np.mean(x < point[k]) * 100.0),
        }
    ref = lm.ensemble_stats(s0_files, geo)
    grain = lm.ensemble_stats(cyc_files, geo)
    rowlock = {}
    for name, fs in (("P0", p0_files), ("P2", p2_files)):
        st = lm.ensemble_stats(fs, geo)
        v = jd.verdict(ref, st, grain)
        rowlock[name] = {
            "n": len(fs),
            "aniso_candidate_mean": v["stats"]["aniso"]["candidate_mean"],
            "row_locked_bound": v["row_locked_bound"],
            "row_locked": v["row_locked"],
            "stroke_like": v["stroke_like"],
            "n_inside": int(sum(v["stats"][k]["inside"] for k in jd.FINGERPRINT)),
        }
    return {
        "n_p2": len(p2_files),
        "n_smallpaint": len(s0_files),
        "n_cycles": len(cyc_files),
        "mask_fraction_p2": dv["mask_fraction"],
        "fingerprint": stats,
        "rowlock_residual": rowlock,
        "note": (
            "fingerprint: r_i = I_i - mean(Cycles), normalised and clipped as look_metric; "
            "the P2 range is the 0.5th-99.5th percentile over its 256 seeds; smallpaint's "
            "point is dev_point (its mean image minus Cycles, normalised by S0's per-render "
            "deviation scale). rowlock: ensemble_stats residual of each variant against S0 "
            "(8 seeds) with Cycles as geometry and grain, judge.verdict as in 022."
        ),
    }


def persistence(seed_paths_64, seed_paths_256):
    d64 = m23.rms(np.load(seed_paths_64[0]), np.load(seed_paths_64[1]))
    d256 = m23.rms(np.load(seed_paths_256[0]), np.load(seed_paths_256[1]))
    # d^2 = p^2 + n^2 at 64 passes; d^2 = p^2 + n^2 / 4 at 256 passes (noise halves as passes x4).
    n2 = (d64**2 - d256**2) * 4.0 / 3.0
    p2 = d64**2 - n2
    return {
        "rms_seed1_vs_seed2_64": d64,
        "rms_seed1_vs_seed2_256": d256,
        "noise_n_at_64": math.sqrt(n2) if n2 >= 0 else None,
        "noise_n2_at_64": n2,
        "painting_p2": p2,
        "painting_p": math.sqrt(p2) if p2 >= 0 else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE / "results.json")
    a = ap.parse_args()
    M = dg.masks(m23.DIAG)
    cyc_files = m23.cycles_files()
    cyc_kv = keyvals_list(cyc_files, M)
    ref, ref_se = cycles_reference(cyc_kv)

    kvs, files = {}, {}
    for var in VARIANTS:
        files[var] = m23.files(m23.DIAG / "out" / "cornell" / var)
        kvs[var] = keyvals_list(files[var], M)
        print(var, "renders", len(files[var]), flush=True)
    s0_files = m23.files(m23.DIAG / "out" / "cornell" / "S0")
    sd_p0 = {k: float(column(kvs["P0"], k).std(ddof=1)) for k in KEYS}
    cyc_sd = {k: float(column(cyc_kv, k).std(ddof=1)) for k in KEYS}

    out = {
        "cycles_reference": {
            "n": len(cyc_files),
            "value": ref,
            "se": ref_se,
            "sd": cyc_sd,
            "note": "reference value = mean of the 8 Cycles renders (e15/cycles, 64 samples each)",
        },
        "variants": {
            var: {"paintings_per_render": VARIANTS[var], "n": len(files[var])} for var in VARIANTS
        },
    }
    # first-8-seed check: the 8-seed compare of 023's first round must reproduce here.
    first8 = ensemble.compare_ensembles(kvs["P2"][:8], cyc_kv, KEYS, alpha=ALPHA)
    first_round = json.loads((HERE / "results.json").read_text())["cornell"]["P2"]["p"]
    out["first8_check_P2"] = {
        "max_abs_p_difference_vs_first_round": float(
            max(abs(first8.pvalues[k] - first_round[k]) for k in KEYS)
        )
    }

    out["a_mean_test"] = {var: block_test(kvs[var], ref) for var in ("P2", "P4", "P3", "P0")}
    out["b_subset_artefact"] = {
        "P2_256_seeds": subset_test(kvs["P2"], cyc_kv),
        "P0_64_seeds": subset_test(kvs["P0"], cyc_kv),
    }
    out["e_look"] = look_seeds(files["P2"], s0_files, cyc_files, files["P0"])
    out["c_typical_render"] = {
        "Cycles": {
            k: {
                "median": float(np.median(column(cyc_kv, k))),
                "mean": float(column(cyc_kv, k).mean()),
                "skewness": float(sps.skew(column(cyc_kv, k), bias=False)),
                "sd": cyc_sd[k],
            }
            for k in KEYS
        }
    }
    for var in ("P2", "P4", "P3", "P0"):
        out["c_typical_render"][var] = typical(kvs[var], ref, sd_p0)
    out["d_knob"] = {
        str(VARIANTS[var]): {
            "variant": var,
            "n": len(files[var]),
            "per_key": {
                k: {
                    "median_ratio": out["c_typical_render"][var][k]["median_ratio"],
                    "fraction_below": out["c_typical_render"][var][k]["fraction_below"],
                    "sd_ratio_to_P0": out["c_typical_render"][var][k]["sd_ratio_to_P0"],
                }
                for k in KEYS
            },
        }
        for var in ("P2", "P3", "P4", "P0")
    }

    pers = {
        "C0": persistence(
            (m23.DIAG / "out/cornell/C0/seed-01.npy", m23.DIAG / "out/cornell/C0/seed-02.npy"),
            (
                m23.DIAG / "out/cornell/C0_256/seed-01.npy",
                m23.DIAG / "out/cornell/C0_256/seed-02.npy",
            ),
        ),
        "P2": persistence(
            (m23.DIAG / "out/cornell/P2/seed-01.npy", m23.DIAG / "out/cornell/P2/seed-02.npy"),
            (
                m23.DIAG / "out/cornell/P2_256/seed-01.npy",
                m23.DIAG / "out/cornell/P2_256/seed-02.npy",
            ),
        ),
        "note": "one pair of seeds (1, 2) at both pass counts; precision of one pair",
    }

    res = json.loads(a.out.read_text())
    res["many_seeds"] = out
    res["persistence_decomposition"] = pers
    a.out.write_text(json.dumps(res, indent=1, default=float) + "\n")
    print("wrote", a.out, flush=True)


if __name__ == "__main__":
    main()
