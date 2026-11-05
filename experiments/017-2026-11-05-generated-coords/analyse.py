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
