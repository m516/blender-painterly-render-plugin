# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Markdown tables of results.json (per-class statistics, mean +- sd over seeds)."""

import json
from pathlib import Path

r = json.loads((Path(__file__).resolve().parent / "results.json").read_text())
cols = [
    "rho_row",
    "rho_col",
    "aniso",
    "coh_mean",
    "orient_R",
    "horiz_frac",
    "orient_entropy",
    "len_major",
    "elong",
    "edge_align",
]
for sc in ("reference", "materials", "textures", "suzanne", "cornell015"):
    names = [n for n in r["stats"] if n.startswith(sc + "/")]
    print(f"\n{sc} (n = {[r['n_renders'][n] for n in names]})\n")
    print("| class | " + " | ".join(cols) + " |\n|---|" + "---|" * len(cols))
    for n in names:
        s = r["stats"][n]
        print(
            f"| {n.split('/')[1]} | "
            + " | ".join(f"{s[c]['mean']:.3g} ± {s[c]['sd']:.2g}" for c in cols)
            + " |"
        )
print("\nHolm-rejected statistics (alpha 0.01, permutation test), per pair\n")
for k, v in r["tests"].items():
    print(f"- {k}: " + ", ".join(s for s, d in v.items() if d["holm_reject"]))
print(
    "\nVerdicts\n\n"
    "| ensemble | stroke_like | row_locked | statistics inside smallpaint's interval |\n"
    "|---|---|---|---|"
)
for k, v in r["verdicts"].items():
    print(
        f"| {k} | {v['stroke_like']} | {v['row_locked']} | "
        + ", ".join(s for s, d in v["stats"].items() if d["inside"])
        + " |"
    )
print("\nSmallpaint intervals (mean of 12 renders)\n")
for k, v in r["verdicts"].items():
    if k.endswith("/streak"):
        print(
            f"- {k.split('/')[0]}: "
            + "; ".join(
                f"{s} [{d['reference_interval'][0]:.3g}, {d['reference_interval'][1]:.3g}]"
                for s, d in v["stats"].items()
            )
            + f"; row-locked above {v['row_locked_bound']:.3g}"
        )
