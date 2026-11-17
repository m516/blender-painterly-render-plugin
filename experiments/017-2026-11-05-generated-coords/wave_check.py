# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-017, added after the results commit: does ``-freciprocal-math`` explain Wave's remainder?

The ``extra`` stage (render.py) showed that the Wave scenes still differ between Painterly and
``C_centre`` on pixels whose Generated input is bit-identical. Experiment 016's review (d17985d)
found that Painterly's P0 and P1 builds (P1 adds Cycles' ``-freciprocal-math``) render different
Generated-driven Wave images. ``svm_wave`` divides by a constant twice
(``cycles/kernel/svm/wave.h:71`` and ``:75``, ``n /= M_2PI_F``); under ``-freciprocal-math`` GCC
may compute that as ``n * (1 / M_2PI_F)``.

This script evaluates ``svm_wave`` (``wave.h:15-77``) in binary32 on each engine's own rendered
Generated values, once with the division and once with the multiplication by the reciprocal of
``M_2PI_F`` rounded to binary32, and compares each with each engine's Wave render. Scenes:
``golden_batch_14_scenes.py``'s ``wave_scene`` (Bands, Diagonal, Triangle) and
``wave_rings_scene`` (Rings, Spherical, Sawtooth), Scale 1, Distortion 0 and Phase 0 (the node's
defaults), Emission Strength 0.5. Every float3 operation is written in the order the vendored code
performs it on SSE4.2 without FMA; ``len`` is ``sqrt((x*x + y*y) + z*z)``, which is ``_mm_dp_ps``'s
order with mask 0x7F (``util/math_float3.h:288-295``).

Usage: ``python wave_check.py`` after ``render.py`` (main and ``extra`` stages). Writes
``out/wave_check.json``; ``analyse.py`` copies it into ``results.json``.
"""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
F = np.float32
M_2PI_F = F(6.2831853071795864)  # util/math_base.h:63
EMISSION_STRENGTH = F(0.5)  # golden_batch_14_scenes.py:EMISSION_STRENGTH
OFFSET = F(0.000001)  # wave.h:27
SHRINK = F(0.999999)  # wave.h:27
BANDS_DIAGONAL_SCALE = F(10.0)  # wave.h:42
RINGS_SCALE = F(20.0)  # wave.h:58
HALF = F(0.5)  # wave.h:76
TWO = F(2.0)  # wave.h:76


def reciprocal_binary32(value: np.float32) -> np.float32:
    """1 / value rounded to the nearest binary32 (ties to even), from the exact rational."""
    exact = Fraction(1) / Fraction(float(value))
    candidate = np.float32(float(exact))
    below = np.nextafter(candidate, np.float32(-np.inf))
    above = np.nextafter(candidate, np.float32(np.inf))
    best = min(
        (candidate, below, above),
        key=lambda c: (abs(Fraction(float(c)) - exact), int(np.array(c).view(np.int32)) & 1),
    )
    return np.float32(best)


def svm_wave(co: np.ndarray, rings: bool, reciprocal: bool) -> np.ndarray:
    """``svm_wave`` in binary32 for an (H, W, 3) float32 array of Generated values."""
    p = ((co + OFFSET).astype(F) * SHRINK).astype(F)
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    if rings:
        squared = ((x * x).astype(F) + (y * y).astype(F)).astype(F) + (z * z).astype(F)
        n = (np.sqrt(squared.astype(F)).astype(F) * RINGS_SCALE).astype(F)
    else:
        n = (((x + y).astype(F) + z).astype(F) * BANDS_DIAGONAL_SCALE).astype(F)
    # n /= M_2PI_F (wave.h:71, :75): as written, or as -freciprocal-math may compile it.
    n = (n * reciprocal_binary32(M_2PI_F)).astype(F) if reciprocal else (n / M_2PI_F).astype(F)
    if rings:  # Sawtooth, wave.h:70-72
        f = (n - np.floor(n)).astype(F)
    else:  # Triangle, wave.h:75-76
        f = (np.abs((n - np.floor((n + HALF).astype(F))).astype(F)) * TWO).astype(F)
    # Colour (f, f, f) (wave.h:104-105), times the Emission Strength.
    return np.repeat((f * EMISSION_STRENGTH).astype(F)[..., None], 3, axis=-1)


def differing(a: np.ndarray, b: np.ndarray) -> int:
    """Pixels where any of the three colour channels differs in its bits."""
    return int((a.view(np.int32) != b.view(np.int32)).any(axis=-1).sum())


def main() -> int:
    rgb = slice(0, 3)
    result: dict[str, object] = {
        "M_2PI_F": float(M_2PI_F),
        "reciprocal": float(reciprocal_binary32(M_2PI_F)),
    }
    renders = {"P": "P", "C_centre": "C_centre", "C": "C"}
    for scene, rings in (
        ("wave_bands", False),
        ("wave_bands_baked", False),
        ("wave_rings", True),
        ("wave_rings_baked", True),
    ):
        generated_scene = "gen_baked" if scene.endswith("_baked") else "gen"
        rows = {}
        for engine, run in renders.items():
            generated = np.load(OUT / f"{run}-r1" / f"{generated_scene}.npy")[..., rgb]
            wave = np.load(OUT / f"{run}-extra-r1" / f"{scene}.npy")[..., rgb]
            rows[engine] = {
                "division": differing(svm_wave(generated, rings, False), wave),
                "reciprocal": differing(svm_wave(generated, rings, True), wave),
            }
        result[scene] = rows
        print(scene, rows)
    (OUT / "wave_check.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
