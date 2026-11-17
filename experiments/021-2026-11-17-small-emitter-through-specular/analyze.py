# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-021: results.json from out/<tag>/{P,C}/<variant>.npy (run with PYTHONPATH=analysis).

Per variant: the ensemble mean over seeds of the whole-image mean (the plate itself is outside the
frame, so the image holds only the reflection or refraction of it, plus the emissive floor where the
variant has one), P/C, and, per group, ``ensemble.decide`` (alpha 0.01, Holm over the group's
keys; Painterly's seeds against the mean of Cycles' seeds).
"""

import json
import sys
from pathlib import Path

import numpy as np
from painterly_analysis import ensemble

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
# group -> run tag of its renders
SOURCES = {
    "lobes_default": "lobes",
    "lobes_box": "lobes",
    "shading_default": "main",
    "shading_box": "main",
    "dose": "main",
    "emitter": "main",
    "emitter_size": "main",
    "emitter_floor": "main",
}
RUNS = {
    "lobes": ("512 passes, 1024 samples"),
    "main": "128 passes, 256 samples",
    "glass": "512 passes, 1024 samples",
    "scan": "512 passes, 1024 samples",
}


def per_seed(tag, engine, name):
    return np.load(OUT / tag / engine / f"{name}.npy").mean(axis=(1, 2))


def group_result(tag, keys, alpha=0.01):
    p = {k: per_seed(tag, "P", k) for k in keys}
    c = {k: per_seed(tag, "C", k) for k in keys}
    n = len(next(iter(p.values())))
    dec = ensemble.decide(
        [{k: float(p[k][i]) for k in keys} for i in range(n)],
        [{k: float(c[k][i]) for k in keys} for i in range(n)],
        keys,
        alpha=alpha,
    )
    return {
        "seeds": n,
        "rejected": dec.rejected,
        "pvalues": dec.pvalues,
        "min_attainable_p": dec.min_attainable_p,
        "ratio": {k: float(p[k].mean() / c[k].mean()) for k in keys},
        "P_mean": {k: float(p[k].mean()) for k in keys},
        "C_mean": {k: float(c[k].mean()) for k in keys},
    }


def main():
    groups = json.loads((HERE / "groups_main.json").read_text())
    res = {"runs": RUNS, "groups": {}}
    for g, tag in SOURCES.items():
        res["groups"][g] = {"run": tag, **group_result(tag, groups[g])}
    # the glass follow-up and the position scan are separate runs
    for tag in ("glass", "scan"):
        keys = sorted(p.stem for p in (OUT / tag / "P").glob("*.npy"))
        if tag == "scan":
            for cfg in ("default", "box"):
                sub = [k for k in keys if k.startswith(f"scan_{cfg}__")]
                res["groups"][f"scan_{cfg}"] = {"run": tag, **group_result(tag, sub)}
        else:
            res["groups"]["glass_followup"] = {"run": tag, **group_result(tag, keys)}
    # Emission Sampling NONE against AUTO on the Cycles side: the same image?
    em = {}
    for d in ("down", "up"):
        a = np.load(OUT / "main" / "C" / f"emitter__AUTO_{d}.npy")
        b = np.load(OUT / "main" / "C" / f"emitter__NONE_{d}.npy")
        em[d] = {
            "max_abs_diff_of_mean_images": float(np.abs(a.mean(0) - b.mean(0)).max()),
            "mean_AUTO": float(a.mean()),
            "mean_NONE": float(b.mean()),
        }
    res["cycles_emission_sampling_auto_vs_none"] = em
    a = np.load(OUT / "glass" / "C" / "glass_r25.npy")
    b = np.load(OUT / "glass" / "C" / "glass_r25_nolight.npy")
    res["cycles_emission_sampling_auto_vs_none"]["glass_r25"] = {
        "mean_AUTO": float(a.mean()),
        "mean_NONE": float(b.mean()),
    }
    # Is Emission Sampling NONE effective? A diffuse sphere, where light sampling matters.
    chk = {}
    for sm in ("AUTO", "NONE"):
        x = np.load(OUT / "check" / "C" / f"diffuse_{sm}.npy")
        chk[sm] = {
            "mean": float(x.mean()),
            "per_pixel_sd_over_seeds": float(x.std(axis=0, ddof=1).mean()),
        }
    res["cycles_emission_sampling_effective_on_diffuse"] = chk
    # The analytic perfect mirror (Glossy BSDF, colour 0.8, no Fresnel) against both engines.
    sys.path.insert(0, str(HERE))
    from analytic import mirror_image

    ana = {}
    spec = json.loads((HERE / "variants_main.json").read_text())
    for k, v in spec.items():
        if not (k.startswith("lobes_") and "__glossy_" in k):
            continue
        a = (
            0.8
            * mirror_image(200, 1.0, v["r"], v["plate_pos"], v["plate_size"] / 2, 20.0, ss=8)[
                0
            ].mean()
        )
        pm = float(np.load(OUT / "lobes" / "P" / f"{k}.npy").mean())
        cm = float(np.load(OUT / "lobes" / "C" / f"{k}.npy").mean())
        ana[k] = {"analytic": float(a), "P_over_analytic": pm / a, "C_over_analytic": cm / a}
    res["analytic_mirror_glossy"] = ana
    (HERE / "results.json").write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    for g, r in res["groups"].items():
        rej = [k for k, v in r["rejected"].items() if v]
        print(
            f"{g:16s} run {r['run']:6s} seeds {r['seeds']} "
            f"rejected {len(rej)}/{len(r['rejected'])}  ratio range "
            f"{min(r['ratio'].values()):.3f}-{max(r['ratio'].values()):.3f}"
        )
        if rej and g.endswith("box"):
            print("    ", {k: round(r["ratio"][k], 4) for k in rej})
    print(json.dumps(em, indent=1))
    print(json.dumps(chk, indent=1))
    for k, v in ana.items():
        print(k, {a: round(b, 4) for a, b in v.items()})


main()
