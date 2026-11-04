# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The pre-registered constants of experiment 015 (V1X-BOUNCE), one place for every script.

Imported by export_scene.py, make_scene.py, render_*.py (Blender's Python, by path) and by
analyse.py. Every value is fixed by the README's Method section before any render; a change is a
deviation and is recorded under Results. This module imports nothing from bpy.
"""

from __future__ import annotations

RESOLUTION = 500

# Cycles (README Method, "Cycles").
CYCLES_SAMPLES = 512
CYCLES_SEEDS = tuple(range(1, 17))
CYCLES_FILTER_WIDTH = 1.5
# What every reference render used. The Method says "the default", which is BLACKMAN_HARRIS in
# Cycles; the runs used GAUSSIAN (Results, deviation 5). Its effect is measured on seeds 1-4.
CYCLES_FILTER_TYPE = "GAUSSIAN"
CYCLES_MAX_BOUNCES = 128
CYCLES_CLAMP = 0.0
# The scene check (Results) renders the original file with these seeds.
ORIGINAL_CHECK_SEEDS = tuple(range(1, 5))

# Mask render (README Method, "Masks").
MASK_SAMPLES = 1
MASK_FILTER_WIDTH = 0.01
MASK_MAX_BOUNCES = 0
MASK_SEED = 1
# The 1.5 px filter's support, doubled: three iterations of a 4-neighbour erosion.
MASK_ERODE_ITERATIONS = 3
# Material name -> integer label of the mask render. The emitter is labelled but not a key.
LABELS = {"cbox_Material": 1, "cbox_red": 2, "cbox_green": 3, "box_Material": 4, "Emitter": 5}

# Painterly (README Method, "Painterly").
PAINTERLY_SEEDS = tuple(range(1, 17))
PASSES_MAIN = 256
PASSES_H4 = 64
PAINTERLY_CHAIN = "row"
PAINTERLY_MAX_DEPTH = 20
PAINTERLY_SPIRAL_FRAME = "camera"
PAINTERLY_UNITS = "blender"
# Not in the Method: the render threads per process. Four processes run at once on this 32-thread
# host, so each takes 8. Recorded under Results (deviation 1). Thread-count identity was checked
# after the runs, for one render (V0-p64 seed 1 at 4 threads, Results), not for all groups.
PAINTERLY_THREADS = 8
# Variant name -> environment of the prototype build (prototype.patch). V0 is the unmodified bounce.
VARIANTS = {
    "V0": {},
    "V1": {"PAINTERLY_PROTO": "1", "PAINTERLY_PROTO_U1": "hash"},
    "V2": {"PAINTERLY_PROTO": "1", "PAINTERLY_PROTO_U1": "cp"},
    "V3": {"PAINTERLY_PROTO": "1", "PAINTERLY_PROTO_U1": "cs"},
}
PROTO_ENV_NAMES = ("PAINTERLY_PROTO", "PAINTERLY_PROTO_U1", "PAINTERLY_PROTO_U2")

# The eight keys (README Method, "Keys"): key -> (mask label, channel index in RGB).
KEYS = {
    "boxes.r": ("box_Material", 0),
    "boxes.g": ("box_Material", 1),
    "boxes.b": ("box_Material", 2),
    "white.r": ("cbox_Material", 0),
    "white.g": ("cbox_Material", 1),
    "white.b": ("cbox_Material", 2),
    "red.r": ("cbox_red", 0),
    "green.g": ("cbox_green", 1),
}
# H4's statistic is taken over the white wall's mask (the label of key white.*).
H4_LABEL = "cbox_Material"
PREVIEW_VARIANTS = ("V0", "V1", "V2", "V3")
PREVIEW_SEED = 1
