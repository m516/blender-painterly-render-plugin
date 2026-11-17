# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verdict of the look metric: is a candidate draw stroke-like and not row-locked, relative to
bounce = smallpaint?

Both arguments are ensembles of renders of the SAME scene (glob of .npy files, >= 3 seeds). The
reference is
bounce = smallpaint. For each fingerprint statistic the reference's per-render values give a
prediction interval
for one new render at alpha = 0.01 / 8 per statistic (analysis/painterly_analysis/ensemble.py
``prediction_interval``); the candidate
is stroke-like when the mean of its per-render values lies inside the interval of every fingerprint
statistic.
It is row-locked when its row-locked anisotropy ``aniso`` (excess row autocorrelation minus excess
column
autocorrelation) lies above the upper bound of both the reference's interval and the Cycles
ensemble's (structureless grain; ``--geometry``). No hand-picked number enters: the numbers a draw
must reach
are the reference's own intervals, printed in the output.
"""

from __future__ import annotations

import glob
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "analysis"))
import look_metric as lm  # noqa: E402
from painterly_analysis.ensemble import student_t_ppf  # noqa: E402

FINGERPRINT = (
    "rho_row",
    "aniso",
    "coh_mean",
    "orient_R",
    "horiz_frac",
    "len_major",
    "elong",
    "edge_align",
)
ALPHA_FAMILY = 0.01  # ensemble.py DEFAULT_ALPHA, family-wise over the fingerprint statistics
ALPHA = ALPHA_FAMILY / len(FINGERPRINT)  # Bonferroni per statistic


def mean_interval(ref_values, n_cand: int) -> tuple[float, float]:
    """Interval for the mean of n_cand new renders: mean +- t_{1-alpha/2, n-1} * s * sqrt(1/n +
    1/n_cand).

    The reference's n per-render values give mean and s (ddof 1); this is ``prediction_interval`` of
    ensemble.py for a mean of n_cand draws instead of one.
    """
    v = np.asarray([x for x in ref_values if np.isfinite(x)], dtype=np.float64)
    n = v.size
    half = (
        student_t_ppf(1.0 - ALPHA / 2.0, n - 1)
        * float(np.std(v, ddof=1))
        * math.sqrt(1.0 / n + 1.0 / n_cand)
    )
    return float(v.mean()) - half, float(v.mean()) + half


def verdict(ref: dict, cand: dict, grain: dict | None = None) -> dict:
    out = {"stats": {}}
    inside_all = True
    for k in FINGERPRINT:
        lo, hi = mean_interval(ref[k], len(cand[k]))
        m = float(np.nanmean(cand[k]))
        inside = lo <= m <= hi
        inside_all &= inside
        out["stats"][k] = {
            "candidate_mean": m,
            "reference_interval": [lo, hi],
            "inside": bool(inside),
        }
    # Row-locked: anisotropy above the upper bound of both the reference (smallpaint's own) and, if
    # given, the
    # structureless grain of the scene (Cycles ensemble); smallpaint itself is a little row-
    # anisotropic.
    _, hi = mean_interval(ref["aniso"], len(cand["aniso"]))
    if grain is not None:
        hi = max(hi, mean_interval(grain["aniso"], len(cand["aniso"]))[1])
    out["row_locked_bound"] = hi
    out["stroke_like"] = bool(inside_all)
    out["row_locked"] = bool(out["stats"]["aniso"]["candidate_mean"] > hi)
    return out


def judge(args) -> int:
    geo = lm.geometry_image(sorted(glob.glob(args.geometry))) if args.geometry else None
    ref = lm.ensemble_stats(sorted(glob.glob(args.reference)), geo)
    cand = lm.ensemble_stats(sorted(glob.glob(args.candidate)), geo)
    v = verdict(
        ref,
        cand,
        lm.ensemble_stats(sorted(glob.glob(args.geometry)), geo) if args.geometry else None,
    )
    print(json.dumps(v, indent=1))
    return 0 if (v["stroke_like"] and not v["row_locked"]) else 1
