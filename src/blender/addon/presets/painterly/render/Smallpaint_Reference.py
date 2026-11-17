# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Smallpaint Reference preset for scenes built from Blender objects (SPEC §8, §9)."""

import bpy

# The Smallpaint Reference preset (SPEC §8): the configuration that reproduces smallpaint's
# reference image for a §9 scene built from Blender objects (authoring through Blender, §9). The
# preset panel's `reset_cb` unsets every setting of `presets.PRESET_VALUES` before this file runs,
# so a knob this file does not name is at its generated default. The `property_unset()` calls below
# would keep that true if the file ran alone.
#
# The menu name is the file name's stem with `_` read as a space, shown without title case
# (`bpy.path.display_name(..., title_case=False)`), so the capital letters in the file name are the
# menu's. The built-in scene preset is `Smallpaint_Reference_Scene_(built-in).py`.

painterly = bpy.context.scene.painterly

# The reference configuration (SPEC §8, "Presets").
painterly.chain = "smallpaint_gui"
# SPEC §3, §8: the 2017 GUI build's schedule: 8 virtual threads and a timing noise of 4 (experiments
# 024 and 027).
painterly.gui_threads = 8
painterly.gui_timing_noise = 4.0
painterly.passes = 50
painterly.seed = 0
# SPEC §6: the reference look is smallpaint's own units.
painterly.units = "smallpaint"
# SPEC §8: the scene-linear output mode, which writes the float values smallpaint's image holds.
painterly.output_mode = "scene_linear"
# SPEC §8: smallpaint's colour albedo scale for the diffuse bounce. The stored value is float32, the
# value `reference.apply_reference_knobs()` pins (tests/blender/test_properties.py compares them).
painterly.diffuse_gain = 0.1
# SPEC §1, §7: the camera frame. With the camera object at the origin and unrotated (SPEC §9), it
# gives F = M_s->cam, which is smallpaint's own frame, F = I, in camera-aligned axes.
painterly.spiral_frame = "camera"
# SPEC §9: the scene is built from Blender objects, so the built-in GUI scene is off.
painterly.reference_scene = False

# SPEC §8: a 400x400 image at 100 %, the reference image size (SPEC §9 says 400 x 400).
render = bpy.context.scene.render
render.resolution_x = 400
render.resolution_y = 400
render.resolution_percentage = 100

# R7 (Micah, 2026-11-16): the view and display settings below show the scene-linear values as
# smallpaint's PPM does. They are the same as the built-in scene preset's (see its comments).
#   - view transform "Raw": passes the scene-linear values to the sRGB display unchanged.
#   - look "None", exposure 0.0, gamma 1.0, no curves, no white balance: nothing is applied on top.
#   - display device "sRGB": the encoding smallpaint's PPM assumes.
#   - dither 0.0: an 8-bit write adds no dither noise.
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
