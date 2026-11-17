# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Smallpaint Reference Scene (built-in) preset: smallpaint's GUI scene (SPEC §8, §9)."""

import bpy

# The Smallpaint Reference Scene (built-in) preset (SPEC §8, §9): smallpaint's built-in GUI scene,
# driven by the image chain of smallpaint itself. The preset panel's `reset_cb` unsets every setting
# of `presets.PRESET_VALUES` before this file runs, so each knob this file does not name is at its
# generated default, which is the reference behaviour. The `property_unset()` calls below keep that
# true when the file is run on its own, as `tests/blender/test_properties.py` does.  The image size
# is the user's, not the preset's: the reference scene needs a square image (SPEC §7, `session.py`).
# R7 (Micah, 2026-11-16): the preset writes scene-linear output (SPEC §8's `scene_linear` mode,
# `L/255 · exposure`) and shows it with Blender's Raw view transform, so the on-screen image equals
# smallpaint's PPM while float results (EXR) keep values above 1. The reference builder pins the
# smallpaint-unit knobs (gains, epsilon, frame) itself; see T4.3.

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
# The other display settings are pinned too, because any of them changes the displayed bytes (the
# values are the ones `operators.DISPLAY_SETTINGS` names for smallpaint's display):
#   - look "None": no look is applied on top of the view (Blender 5.2.2's enum name is "None").
#     Setting the Raw view also clears the look in 5.2.2, so this pin states the intent rather than
#     adding an effect.
#   - exposure 0.0 and gamma 1.0: no extra scale or power on the displayed values.
#   - use_curve_mapping False: the view's Curves are not applied.
#   - use_white_balance False: the White Balance is not applied to the displayed values.
#   - display_device "sRGB": the display encodes with sRGB, the device smallpaint's PPM assumes.
#   - dither_intensity 0.0: an 8-bit write adds no dither noise (Blender's default of 1.0 does).
scene = bpy.context.scene
view_settings = scene.view_settings
view_settings.view_transform = "Raw"
view_settings.look = "None"
view_settings.exposure = 0.0
view_settings.gamma = 1.0
view_settings.use_curve_mapping = False
view_settings.use_white_balance = False
scene.display_settings.display_device = "sRGB"
scene.render.dither_intensity = 0.0

painterly.property_unset("passes")
