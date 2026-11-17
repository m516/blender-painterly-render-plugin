# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The pre-registered per-pixel decision rule of the golden test (B9, experiment 012).

The rule, frozen at approval (BRIEF.md:247-252, AGENTS.md "Expected values are evidence"): for a
golden scene, with ``P`` Painterly's render and ``C`` Cycles' render, both in Painterly's output
space,

    the scene meets X-golden's rule   iff   max |P - C| <= BAND

over every pixel and every colour channel. ``BAND`` is the measured largest per-pixel spread of
Cycles' own float32 values over the registered lever set (``lever_set.json``'s ``rule.band``). It is
never widened, and no scene is re-measured to fit its own output.

This module is pure numpy: ``bpy`` is not imported, so ``make check`` runs its tests.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

# X-golden's band: lever_set.json's rule.band, 2.0**-30 = 9.313225746154785e-10. Written as a power
# of two because the measurement lands on one; test_the_committed_lever_set_agrees_with_the_rule
# pins the literal to the JSON.
BAND = 2.0**-30

# film.py:111's `passes` and `exposure` and the identities of the card's Interface. A golden scene
# uses one pass and exposure 1, so these divide and multiply by one.
PASSES = 1
EXPOSURE = 1.0

# The byte scale of both output modes (film.py:43, SPEC §8: L/255).
BYTE_MAX = 255.0

# The number of channels of a Render Result: R, G, B and A.
RGBA_CHANNELS = 4

# Blender's log at info level in every category. Cycles writes "Using <uarch> CPU kernels." in its
# category `cycles` at info level (experiment 016: a "cycles*" filter printed no Cycles line, "*"
# did). The reference renders pass these arguments to Blender before ``--python``, so that
# render_golden.require_sse42_kernel can check the kernel from Cycles' log.
CYCLES_LOG_ARGS = ("--log", "*", "--log-level", "info")


def render_command(blender: str | Path, script: str | Path, *script_args: str) -> list[str]:
    """The Blender command line of one golden render: the log arguments, then the script.

    Args:
        blender: the Blender executable (``$(BLENDER)``).
        script: the script Blender runs, normally ``render_golden.py``.
        script_args: the arguments after ``--``, which the script reads from ``sys.argv``.

    Returns:
        ``[blender, -b, --factory-startup, *CYCLES_LOG_ARGS, --python-exit-code, 1, --python,
        script, --, *script_args]``.
    """
    return [
        str(blender),
        "-b",
        "--factory-startup",
        *CYCLES_LOG_ARGS,
        "--python-exit-code",
        "1",
        "--python",
        str(script),
        "--",
        *script_args,
    ]


def scene_linear(cycles_rgb: np.ndarray) -> np.ndarray:
    """Map Cycles' float32 radiance into Painterly's output space (``film.scene_linear``).

    The colour channels get film.py:111's operations in its order, ``/ PASSES``, ``/ BYTE_MAX``,
    ``* EXPOSURE``, all in float64, then one float32 cast (BRIEF.md:243-244). The alpha channel
    passes through unchanged: film.py sets it to 1, and Cycles' alpha of an opaque plane is 1.

    Args:
        cycles_rgb: an (H, W, 4) float32 array of Cycles' Render Result, bottom row first (Blender's
            order, which both sides of the rule share).

    Returns:
        A new (H, W, 4) float32 array in Painterly's output space.
    """
    values = np.asarray(cycles_rgb, dtype=np.float32)
    if values.ndim != 3 or values.shape[-1] != RGBA_CHANNELS:
        raise ValueError(
            f"scene_linear expects an (H, W, {RGBA_CHANNELS}) array, got {values.shape}"
        )
    mapped = values[..., :3].astype(np.float64) / PASSES / BYTE_MAX * EXPOSURE
    out = np.empty(values.shape, dtype=np.float32)
    out[..., :3] = mapped.astype(np.float32)
    out[..., 3] = values[..., 3]
    return out


def max_abs_difference(painterly: np.ndarray, cycles: np.ndarray) -> float:
    """The largest |P - C| over every pixel and every RGBA channel, in Painterly's output space.

    ``cycles`` is Cycles' raw float32 Render Result, so it is mapped with :func:`scene_linear`
    first; ``painterly`` is already in the output space. The difference is taken in float64, which
    is exact for two float32 values, so the result is the exact largest float32 difference.

    Args:
        painterly: an (H, W, 4) float32 array in Painterly's output space, bottom row first.
        cycles: an (H, W, 4) float32 array of Cycles' radiance, in the same order.

    Returns:
        The largest absolute difference, a float.

    Raises:
        ValueError: if the shapes differ, if the arrays are not RGBA, or if either is not float32.
    """
    if painterly.shape != cycles.shape:
        raise ValueError(f"shape mismatch: painterly {painterly.shape}, cycles {cycles.shape}")
    if painterly.ndim != 3 or painterly.shape[-1] != RGBA_CHANNELS:
        raise ValueError(f"expected (H, W, {RGBA_CHANNELS}) arrays, got {painterly.shape}")
    if painterly.dtype != np.float32 or cycles.dtype != np.float32:
        raise ValueError(f"expected float32 arrays, got {painterly.dtype} and {cycles.dtype}")
    cycles_space = scene_linear(cycles)
    difference = np.abs(painterly.astype(np.float64) - cycles_space.astype(np.float64))
    return float(difference.max())


def meets_rule(painterly: np.ndarray, cycles: np.ndarray) -> bool:
    """True iff ``max |P - C| <= BAND`` over every pixel and colour channel.

    ``cycles`` is Cycles' raw radiance, as in :func:`max_abs_difference`. The comparison is ``<=``:
    a difference of exactly BAND meets the rule (see the band test in test_golden_rule.py).
    """
    return max_abs_difference(painterly, cycles) <= BAND
