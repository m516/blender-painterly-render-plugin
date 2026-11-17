# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The constants of experiment 020 (ghost point and spot lights against Cycles), one place for every
script.

Imported by build_scenes.py, render_cycles.py and render_painterly.py (Blender's Python, by path)
and by
measure.py and trace_spot.py (the project's Python). Every value is set here before the renders.
"""

from __future__ import annotations

import math

EXPERIMENT = "020-2026-11-17-ghost-lights-vs-cycles"

# The image: square, Blender's 100 % scale. Rendered small because the question is a ratio of means.
RESOLUTION = 96

# The plane: a diffuse grey plane at z = 0, covering the whole view. Diffuse BSDF colour (ALBEDO,
# grey).
PLANE_SIZE = 2.4
ALBEDO = 0.5

# The camera: orthographic, looking straight down (-Z), at z = CAMERA_HEIGHT. Its view covers the
# plane.
# Pixel centres map to world x = (col + 0.5) / RESOLUTION * ORTHO_SCALE - ORTHO_SCALE / 2 (right =
# +X),
# and y likewise (up = +Y).
ORTHO_SCALE = 2.4
CAMERA_HEIGHT = 10.0

# The light sits off the view's centre so that its own disc (a ghost sphere is visible to camera
# rays) lies
# outside the measurement window: its disc spans x in [LIGHT_X - r, LIGHT_X + r] with r <= 0.5.
LIGHT_X = 0.9
# The light's height above the plane, in metres: the distances of the grid.
DISTANCES = (1.0, 2.0, 4.0)
# Point light radii (shadow_soft_size, metres). 0 is the degenerate sphere: the SPEC skips such a
# light (SPEC §6).
POINT_RADII = (0.0, 0.1, 0.5)
# The spot light's radius and its Blender defaults: spot_size (full cone angle) and spot_blend.
SPOT_RADIUS = 0.1
SPOT_SIZE = math.radians(45.0)
SPOT_BLEND = 0.15
# The spot is aimed at this point of the plane (the centre of the measurement window).
SPOT_TARGET = (-0.4, 0.0, 0.0)

# Power of every light, in watts. The same for points and spots.
POWER = 100.0

# The measurement window, in world coordinates on the plane (fixed for every scene): it excludes the
# light's disc.
WINDOW_X = (-1.1, 0.3)
WINDOW_Y = (-1.0, 1.0)

# Painterly: the output in scene_linear (the film writes L / emission_gain, SPEC §8), chain row
# (SPEC §3),
# 64 passes, and the two bounce modes (SPEC §4). Every other knob keeps its default.
PAINTERLY_CHAIN = "row"
PAINTERLY_PASSES = 64
PAINTERLY_BOUNCES = ("smallpaint", "cycles")
# Ghost lights on (the default: smallpaint's quadratic, SPEC §5) and off (the exact quadratic, SPEC
# §5).
GHOST_FLAGS = (True, False)
PAINTERLY_OUTPUT_MODE = "scene_linear"
PAINTERLY_EXPOSURE = 1.0

# Cycles: CPU, a fixed sample count, a BOX pixel filter of width 1 px (as experiment 014), no
# denoising, no
# clamping, the Standard view transform with exposure 0 and gamma 1 (so the EXR holds the radiance).
CYCLES_SAMPLES = 256
CYCLES_FILTER = "BOX"
CYCLES_FILTER_WIDTH = 1.0

SEEDS = (1, 2, 3)


# The scenes: name -> (kind, radius, height). Point scenes are named p_r{radius}_h{height}, spot
# scenes s_h{height}.
def scene_names() -> list[str]:
    names = [f"p_r{r:g}_h{h:g}" for r in POINT_RADII for h in DISTANCES]
    names += [f"s_h{h:g}" for h in DISTANCES]
    return names


def scene_spec(name: str) -> tuple[str, float, float]:
    """(kind, radius, height) of a scene name: kind is 'point' or 'spot'."""
    if name.startswith("p_"):
        radius = float(name.split("_r")[1].split("_h")[0])
        height = float(name.split("_h")[1])
        return "point", radius, height
    height = float(name.split("_h")[1])
    return "spot", SPOT_RADIUS, height
