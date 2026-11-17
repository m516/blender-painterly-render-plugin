# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The smallpaint reference configuration (SPEC §8, §9)."""

import bpy

# The smallpaint reference configuration (SPEC §8, §9): smallpaint's built-in GUI scene, driven by
# the image chain of smallpaint itself. The preset panel's `reset_cb` unsets every setting of
# `presets.PRESET_VALUES` before this file runs, so each knob this file does not name is at its
# generated default, which is the reference behaviour. The `property_unset()` calls below keep
# that true when the file is run on its own, as `tests/blender/test_properties.py` does.
#
# The image size is the user's, not the preset's: the reference scene needs a square image (SPEC §7,
# `session.py`). R7 (Micah, 2026-11-16): the preset writes scene-linear output (SPEC §8's
# `scene_linear` mode, `L/255 · exposure`) and shows it with Blender's Raw view transform, so the
# on-screen image equals smallpaint's PPM while float results (EXR) keep values above 1. The
# reference builder pins the smallpaint-unit knobs (gains, epsilon, frame) itself; see T4.3.
painterly = bpy.context.scene.painterly

painterly.chain = "image"
painterly.reference_scene = True
# SPEC §6: the reference look is smallpaint's own units, so its emission and light power are read
# as smallpaint reads them.
painterly.units = "smallpaint"
# R7: the scene-linear output mode (SPEC §8), written as the float values smallpaint's image holds.
painterly.output_mode = "scene_linear"
# R7: Blender's Raw view transform (`datafiles/colormanagement/config.ocio`, the `Raw` view), which
# passes the scene-linear values to the sRGB display unchanged, so the display encodes them as
# smallpaint's PPM does. The Film panel's display-settings operator is for display_referred only.
bpy.context.scene.view_settings.view_transform = "Raw"

painterly.property_unset("passes")
