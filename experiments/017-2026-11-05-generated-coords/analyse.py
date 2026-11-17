# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-017: compare the renders of ``render.py`` (and, if present, ``emulate.py``'s output).

Usage: ``python analyse.py`` from anywhere; reads ``out/``, writes ``results.json`` beside this
file.
Every comparison is over the 64x64 pixels and the three colour channels, on the float32 values
the engines wrote: the count of values whose bits differ, max |a - b| in the scene's own units, in
band units after B9's ``/255`` (``golden_rule.scene_linear``), and in float32 ulps (bit patterns
subtracted; every value here is positive, so the patterns are monotone).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
BAND = 2.0**-30  # tests/blender_it/golden_rule.py:BAND
BYTE_MAX = 255.0  # golden_rule.scene_linear's /255
SCENES = ("gen", "gen_baked", "pos", "pos_baked", "magic")
RENDERS = ("C", "C_centre", "P")
PAIRS = (("C", "C_centre"), ("P", "C"), ("P", "C_centre"))
# The ``extra`` stage (render.py), added after the results commit: each scene with the Generated
# scene that has its plane and camera, whose P-vs-C_centre agreement gives the pixels where both
# engines fed the node a bit-identical Generated.
EXTRA_SCENES = {
    "magic": "gen",
    "magic_baked": "gen_baked",
    "wave_bands": "gen",
    "wave_bands_baked": "gen_baked",
    "wave_rings": "gen",
    "wave_rings_baked": "gen_baked",
    "noise": "gen",
    "noise_baked": "gen_baked",
}


def load(run: str, scene: str) -> np.ndarray:
    return np.load(OUT / run / f"{scene}.npy")[..., :3]


def compare(a: np.ndarray, b: np.ndarray) -> dict[str, object]:
    bits_a = a.view(np.int32).astype(np.int64)
    bits_b = b.view(np.int32).astype(np.int64)
    ulps = np.abs(bits_a - bits_b)
    diff = np.abs(a.astype(np.float64) - b.astype(np.float64))
    values, counts = np.unique(ulps[ulps > 0], return_counts=True)
    return {
        "differing_values_per_channel": (ulps > 0).sum(axis=(0, 1)).tolist(),
        "max_abs": float(diff.max()),
        "max_band_units": float(diff.max() / BYTE_MAX / BAND),
        "max_ulps": int(ulps.max()),
        "ulp_histogram": {str(int(v)): int(c) for v, c in zip(values, counts, strict=True)},
    }


def extra() -> dict[str, object]:
    """Node scenes driven by Generated, split by whether the node's input agreed.

    For each scene: P vs C and P vs C_centre over every pixel, then P vs C_centre over the pixels
    whose Generated (all three channels) was bit-identical between P and C_centre in the
    matching Generated scene (``EXTRA_SCENES``), and over the others. A difference on the first
    set is a difference of the node's evaluation alone.
    """
    out: dict[str, object] = {}
    for scene, generated_scene in EXTRA_SCENES.items():
        main_set = scene == "magic"
        runs = {
            r: (f"{r}-r1", f"{r}-r2") if main_set else (f"{r}-extra-r1", f"{r}-extra-r2")
            for r in RENDERS
        }
        for render, (r1, r2) in runs.items():
            if not np.array_equal(load(r1, scene).view(np.int32), load(r2, scene).view(np.int32)):
                raise SystemExit(f"analyse: {render} not deterministic on {scene}")
        p, c, cc = (load(runs[r][0], scene) for r in ("P", "C", "C_centre"))
        g_p = load("P-r1", generated_scene)
        g_c = load("C_centre-r1", generated_scene)
        same_input = (g_p.view(np.int32) == g_c.view(np.int32)).all(axis=-1)
        row: dict[str, object] = {
            "deterministic": True,
            "pixels_with_identical_generated": int(same_input.sum()),
            "P vs C": compare(p, c),
            "P vs C_centre": compare(p, cc),
        }
        for label, mask in (("identical", same_input), ("different", ~same_input)):
            if mask.any():
                row[f"P vs C_centre, Generated {label}"] = compare(
                    p[mask][None, ...], cc[mask][None, ...]
                )
        out[scene] = row
        print(
            scene,
            {
                k: (v["differing_values_per_channel"], round(v["max_band_units"], 4))
                for k, v in row.items()
                if isinstance(v, dict)
            },
            "pixels with identical Generated:",
            row["pixels_with_identical_generated"],
        )
    return out


def main() -> int:
    results: dict[str, object] = {"determinism": {}, "pairs": {}}
    for scene in SCENES:
        for render in RENDERS:
            r1, r2 = load(f"{render}-r1", scene), load(f"{render}-r2", scene)
            same = bool(np.array_equal(r1.view(np.int32), r2.view(np.int32)))
            results["determinism"][f"{scene}/{render}"] = same
            if not same:
                raise SystemExit(f"analyse: {render} not deterministic on {scene}")
        for a, b in PAIRS:
            results["pairs"][f"{scene}: {a} vs {b}"] = compare(
                load(f"{a}-r1", scene), load(f"{b}-r1", scene)
            )
    if (OUT / "P-extra-r1").exists():
        results["extra"] = extra()
    wave_check = OUT / "wave_check.json"
    if wave_check.exists():
        results["wave_check"] = json.loads(wave_check.read_text(encoding="utf-8"))
    emulation = OUT / "emulation.json"
    if emulation.exists():
        results["emulation"] = json.loads(emulation.read_text(encoding="utf-8"))
    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    for key, value in results["pairs"].items():
        print(
            f"{key}: n={value['differing_values_per_channel']} max={value['max_abs']:.4g} "
            f"({value['max_band_units']:.4g} band) ulps={value['ulp_histogram']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
