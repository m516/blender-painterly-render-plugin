# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The pre-registered constants of experiment 014 (EXP-UNITS), one place for every script.

Imported by build_scenes.py and render_*.py (Blender's Python, by path) and by measure.py. Every
value
here is fixed before any measurement; a change after the freeze is a deviation and is reported as
one.
"""

from __future__ import annotations

# Experiment identity.
EXPERIMENT = "014-2026-11-03-units"

# The inputs, by SHA-256 (the item's values). run.sh checks them before anything else.
INPUTS = {
    "cornell_box": {
        "file": "Cycles.blend",
        "relative_to": "cornell-box",
        "sha256": "f29e06f286a23d877c70fc2f403c561c88d34dc8490b28a36d317e4147655862",
        "source": "LucasReSilva/Cornell-Box at b4164de (Apache-2.0)",
    },
    "indirect_lighting": {
        "file": "indirect-lighting.blend",
        "relative_to": "tests",
        "sha256": "90ac4d6cc229d0a157e436f9050d6ae003c459aeeb972d2a3a768cf5f8f40f85",
        "source": "tests/indirect-lighting.blend (Micah's)",
    },
}

# Render size, both engines (square, 100 %).
RESOLUTION = 256

# Cycles: CPU, a fixed sample count, four seeds so that its own noise is measured.
CYCLES_SAMPLES = 1024
CYCLES_SEEDS = (1, 2, 3, 4)
CYCLES_THREADS = 4
# Cycles pixel filter: a box one pixel wide, so each pixel averages only its own area. Blender's
# default Blackman-Harris filter is 1.5 px wide and would blend the emitter edges into neighbouring
# pixels.
CYCLES_FILTER = "BOX"
CYCLES_FILTER_WIDTH = 1.0

# Painterly: the chain of the Blender default (SPEC §3), a fixed pass count, and eight seeds of an
# ensemble.
PAINTERLY_CHAIN = "row"
PAINTERLY_PASSES = 64
PAINTERLY_SEEDS = (1, 2, 3, 4, 5, 6, 7, 8)
PAINTERLY_THREADS = 4

# The scene variants (S2): the point light's radius (Blender units, the scenes' unit) and power (W).
POINT_RADII = (0.1, 10.0)
POINT_POWERS = (120.0, 1000.0)
# Painterly's ghost switch: S2 is rendered with ghost lights on (the default) and off.
S2_GHOST_FLAGS = (True, False)

# Units. SPEC §8: the film's byte scale; the output of scene_linear is L / BYTE_MAX * exposure.
BYTE_MAX = 255.0
EXPOSURE = 1.0
# Painterly's output space: scene_linear, the knob the item fixes.
OUTPUT_MODE = "scene_linear"

# The emitter of S1, as the input file gives it (build_scenes.py asserts the strength and makes the
# colour white). Cycles' emitter closure weight is colour · strength (shader_nodes.cpp:3072-3090),
# and a camera hit on its front face is that weight (surface_shader.h:1201-1206).
EMITTER_COLOUR = 1.0
EMITTER_STRENGTH = 100.0

# H1 and H4 use exact equality on the stored float32 values, as the item registers. No tolerance:
# the expected values are float32(colour · strength · emission_gain / BYTE_MAX) and float32 of the
# Cycles-side value, and each pixel must equal its expected value bit for bit. (An earlier draft
# used a tolerance of 4 · 2**-24, whose count of roundings was asserted, not derived; it is
# withdrawn, see README Deviations.)

# The regions. Object names of the input scenes; the ids come from Painterly's object_id (SPEC §9).
CORNELL_EMITTER = "Light"
CORNELL_SURFACES = ("cornell_box", "large_box", "small_box")
INDIRECT_SURFACES = ("Plane", "Plane.001", "Suzanne")
BACKGROUND_ID = -1
