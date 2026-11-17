# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 17: Blackbody, Wavelength, RGB to BW and Vector Rotate (V1X-N17).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Every
scene is driven by Generated, which lies in [0, 1]^3 on the plane (the plane's bounding box), and
keeps Cycles' radiance inside the band's domain [0, DOMAIN_MAX = 0.9921875] (B9 rulings, "The
band's domain"); each bound below holds for every Generated in [0, 1]^3, so it does not depend on
the plane's constant Generated z.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# Blackbody: Temperature = BLACKBODY_SCALE * g + BLACKBODY_OFFSET, in kelvin, with g Generated's
# float (Cycles' vector-to-float conversion, the average of the three components, in [0, 1]), so
# Temperature lies in [1000, 7000] K: inside the fitted range [800, 12000) of
# svm_math_blackbody_color_rec709 (kernel/svm/math_util.h:211-243), across five of its seven
# segments (965, 1167, 1449, 1902, 3315 and 6365 K are the segment starts).
# Bound: the clamped colour over [1000, 7000] K, evaluated from kernel/tables.h's coefficients on a
# 200001-point grid in float64 (the "N17 bounds probe" of this commit's message), peaks at
# (4.6014, 0.9873, 1.1090); its maximum over the whole fitted range is 5.4139 (red). With
# BLACKBODY_STRENGTH = 0.2 the radiance is at most 0.2 * 4.6014 = 0.9203 < DOMAIN_MAX.
BLACKBODY_SCALE = 6000.0
BLACKBODY_OFFSET = 1000.0
BLACKBODY_STRENGTH = 0.2

# Wavelength: Wavelength = WAVELENGTH_SCALE * g + WAVELENGTH_OFFSET, in nanometres, in
# [400, 700] nm, inside the table's range [380, 780) (kernel/svm/math_util.h:264-280).
# Bound: kernel/svm/wavelength.h:24-31 (XYZ through Cycles' XYZ-to-Rec.709 rows, divided by 2.52,
# clamped at zero) peaks at (0.9987, 0.5988, 0.7531) over the whole table on the same probe, so
# with WAVELENGTH_STRENGTH = 0.5 the radiance is at most 0.4994.
WAVELENGTH_SCALE = 300.0
WAVELENGTH_OFFSET = 400.0
WAVELENGTH_STRENGTH = 0.5
# V1X-COLOUR-ROWS: the dim Wavelength scenes. The wavelength is a float32 in [400, 700] nm, whose
# step is 2^-15 nm below 512 nm and 2^-14 nm above. The node's colour changes by up to 0.0333 per
# nm (the largest slope of kernel/tables.h's cie_color_match through Blender 5.2.2's Linear Rec.709
# rows, divided by 2.52; 0.0295 under Linear Rec.2020, 0.0286 under ACEScg), so at
# WAVELENGTH_STRENGTH one float32 step of the wavelength changes the radiance by up to 3.23 band
# units (1.90, 1.84): wavelength_scene amplifies a last-bit difference of its own input past the
# band, and it is a golden gap under all three working spaces (1.31, 1.19, 1.12 band units,
# V1X-COLOURROWS commit message). At WAVELENGTH_DIM_STRENGTH = 1/16 the same step is at most 0.41
# band units (0.24, 0.23), and the radiance is at most 0.0625 * 0.9988 = 0.0624. A power of two, so
# the product with the colour is exact. The rows' pre-R6 error (376 band units at strength 0.5,
# docs/tasks/V1X/NODES-batch-17.md) is still 47 band units here.
WAVELENGTH_DIM_STRENGTH = 0.0625

# RGB to BW: the grey of Generated is the Emission's Strength, and the Color is RGB_TO_BW_COLOR.
# Bound: the grey is dot(Generated, rgb_to_y) (kernel/util/colorspace.h:34-37), whose weights are
# the Y row of the inverse of the XYZ-to-Rec.709 matrix, non-negative and summing to 1 up to float32
# rounding (test_cycles_svm_compiler.cpp:873-906 checks the row), so the grey is at most 1 plus a
# few ulps and the radiance at most 0.75 * (1 + 2^-21) < DOMAIN_MAX. The colour's three components
# differ, and each is dyadic, so float32 holds it exactly.
RGB_TO_BW_COLOR = (0.5, 0.25, 0.75)

# Vector Rotate: Generated rotated about ROTATE_CENTER, then a POINT Mapping
# out = v * ROTATE_MAPPING_SCALE + ROTATE_MAPPING_LOCATION (kernel/svm/mapping_util.h:24-25, zero
# rotation) into the Emission's Color at Strength 1. A rotation about the centre keeps the
# distance to it, at most sqrt(3) / 2 = 0.8660 for a point of [0, 1]^3, so each rotated component
# lies in [0.5 - 0.8660, 0.5 + 0.8660] and each mapped one in [0.0670, 0.9330]: inside the domain,
# and non-negative. The axis is not a coordinate axis and has length != 1, so the node's
# normalization runs and every channel varies.
ROTATE_CENTER = (0.5, 0.5, 0.5)
ROTATE_AXIS = (0.25, 0.5, 1.0)
ROTATE_ANGLE = 1.0
ROTATE_EULER = (0.25, 0.5, 0.75)
ROTATE_MAPPING_SCALE = (0.5, 0.5, 0.5)
ROTATE_MAPPING_LOCATION = (0.25, 0.25, 0.25)


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene's plane material, with its node tree emptied for this batch's tree."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _generated_ramp(tree: bpy.types.NodeTree, scale: float, offset: float) -> bpy.types.NodeSocket:
    """``scale * g + offset`` with ``g`` Generated's float: a Math ``MULTIPLY_ADD``'s output."""
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    math = _node(tree, "ShaderNodeMath", "ramp")
    math.operation = "MULTIPLY_ADD"
    math.inputs["Value_001"].default_value = scale
    math.inputs["Value_002"].default_value = offset
    tree.links.new(coords.outputs["Generated"], math.inputs["Value"])
    return math.outputs["Value"]


def _emit(tree: bpy.types.NodeTree, strength: float) -> bpy.types.Node:
    """An Emission of ``strength`` into the material output's Surface."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = strength
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return emit


def blackbody_scene() -> bpy.types.Scene:
    """Generated's ramp in [1000, 7000] K as the Blackbody's Temperature; its colour is emitted."""
    scene, tree = _plane_tree()
    temperature = _generated_ramp(tree, BLACKBODY_SCALE, BLACKBODY_OFFSET)
    blackbody = _node(tree, "ShaderNodeBlackbody", "blackbody")
    emit = _emit(tree, BLACKBODY_STRENGTH)
    tree.links.new(temperature, blackbody.inputs["Temperature"])
    tree.links.new(blackbody.outputs["Color"], emit.inputs["Color"])
    return scene


def wavelength_scene() -> bpy.types.Scene:
    """Generated's ramp in [400, 700] nm as the Wavelength's input; its colour is emitted."""
    scene, tree = _plane_tree()
    wavelength_in = _generated_ramp(tree, WAVELENGTH_SCALE, WAVELENGTH_OFFSET)
    wavelength = _node(tree, "ShaderNodeWavelength", "wavelength")
    emit = _emit(tree, WAVELENGTH_STRENGTH)
    tree.links.new(wavelength_in, wavelength.inputs["Wavelength"])
    tree.links.new(wavelength.outputs["Color"], emit.inputs["Color"])
    return scene


def wavelength_dim_scene() -> bpy.types.Scene:
    """:func:`wavelength_scene` at WAVELENGTH_DIM_STRENGTH (see the constant's comment)."""
    scene, tree = _plane_tree()
    wavelength_in = _generated_ramp(tree, WAVELENGTH_SCALE, WAVELENGTH_OFFSET)
    wavelength = _node(tree, "ShaderNodeWavelength", "wavelength")
    emit = _emit(tree, WAVELENGTH_DIM_STRENGTH)
    tree.links.new(wavelength_in, wavelength.inputs["Wavelength"])
    tree.links.new(wavelength.outputs["Color"], emit.inputs["Color"])
    return scene


def rgb_to_bw_scene() -> bpy.types.Scene:
    """The grey of Generated (RGB to BW's Val) as the Strength of an RGB_TO_BW_COLOR Emission."""
    scene, tree = _plane_tree()
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    to_bw = _node(tree, "ShaderNodeRGBToBW", "to_bw")
    emit = _emit(tree, 1.0)
    emit.inputs["Color"].default_value = (*RGB_TO_BW_COLOR, 1.0)
    tree.links.new(coords.outputs["Generated"], to_bw.inputs["Color"])
    tree.links.new(to_bw.outputs["Val"], emit.inputs["Strength"])
    return scene


def _vector_rotate_scene(rotation_type: str) -> bpy.types.Scene:
    """Generated through a Vector Rotate of ``rotation_type`` and the scaling Mapping, emitted."""
    scene, tree = _plane_tree()
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    rotate = _node(tree, "ShaderNodeVectorRotate", "rotate")
    rotate.rotation_type = rotation_type
    rotate.inputs["Center"].default_value = ROTATE_CENTER
    # bpy 5.2.2 finds only available sockets by name: Axis and Angle exist for AXIS_ANGLE, Rotation
    # for EULER_XYZ (the batch's probe of `is_unavailable` per rotation_type).
    if rotation_type == "EULER_XYZ":
        rotate.inputs["Rotation"].default_value = ROTATE_EULER
    else:
        rotate.inputs["Axis"].default_value = ROTATE_AXIS
        rotate.inputs["Angle"].default_value = ROTATE_ANGLE
    mapping = _node(tree, "ShaderNodeMapping", "mapping")
    mapping.inputs["Location"].default_value = ROTATE_MAPPING_LOCATION
    mapping.inputs["Scale"].default_value = ROTATE_MAPPING_SCALE
    emit = _emit(tree, 1.0)
    tree.links.new(coords.outputs["Generated"], rotate.inputs["Vector"])
    tree.links.new(rotate.outputs["Vector"], mapping.inputs["Vector"])
    tree.links.new(mapping.outputs["Vector"], emit.inputs["Color"])
    return scene


# V1X-COLOUR-ROWS: the colour rows of the working space (R6). Each of the three colour-row scenes
# also builds under Linear Rec.2020 and ACEScg, with the working space set after the scene is built
# (build() starts from a factory reset, which restores Linear Rec.709). convert_colors=False keeps
# every colour of the file as it is, as golden_colour_scenes.build_colour_scene does.
REC2020 = "Linear Rec.2020"
ACESCG = "ACEScg"


def _in_working_space(working_space: str, scene: bpy.types.Scene) -> bpy.types.Scene:
    """``scene`` with the file's working colour space set to ``working_space``."""
    if bpy.data.colorspace.working_space != working_space:
        result = bpy.ops.wm.set_working_color_space(
            convert_colors=False, working_space=working_space
        )
        if result != {"FINISHED"}:
            raise RuntimeError(f"set_working_color_space({working_space!r}) returned {result}")
    if bpy.data.colorspace.working_space != working_space:
        raise RuntimeError(
            f"the working space is {bpy.data.colorspace.working_space!r}, not {working_space!r}"
        )
    return scene


def blackbody_rec2020_scene() -> bpy.types.Scene:
    """:func:`blackbody_scene` under Linear Rec.2020."""
    return _in_working_space(REC2020, blackbody_scene())


def blackbody_acescg_scene() -> bpy.types.Scene:
    """:func:`blackbody_scene` under ACEScg."""
    return _in_working_space(ACESCG, blackbody_scene())


def wavelength_rec2020_scene() -> bpy.types.Scene:
    """:func:`wavelength_scene` under Linear Rec.2020."""
    return _in_working_space(REC2020, wavelength_scene())


def wavelength_acescg_scene() -> bpy.types.Scene:
    """:func:`wavelength_scene` under ACEScg."""
    return _in_working_space(ACESCG, wavelength_scene())


def wavelength_dim_rec2020_scene() -> bpy.types.Scene:
    """:func:`wavelength_dim_scene` under Linear Rec.2020."""
    return _in_working_space(REC2020, wavelength_dim_scene())


def wavelength_dim_acescg_scene() -> bpy.types.Scene:
    """:func:`wavelength_dim_scene` under ACEScg."""
    return _in_working_space(ACESCG, wavelength_dim_scene())


def rgb_to_bw_rec2020_scene() -> bpy.types.Scene:
    """:func:`rgb_to_bw_scene` under Linear Rec.2020."""
    return _in_working_space(REC2020, rgb_to_bw_scene())


def rgb_to_bw_acescg_scene() -> bpy.types.Scene:
    """:func:`rgb_to_bw_scene` under ACEScg."""
    return _in_working_space(ACESCG, rgb_to_bw_scene())


def vector_rotate_axis_scene() -> bpy.types.Scene:
    """Vector Rotate about ROTATE_AXIS by ROTATE_ANGLE radians (``AXIS_ANGLE``, the default)."""
    return _vector_rotate_scene("AXIS_ANGLE")


def vector_rotate_euler_scene() -> bpy.types.Scene:
    """Vector Rotate by the Euler XYZ angles ROTATE_EULER, in radians (``EULER_XYZ``)."""
    return _vector_rotate_scene("EULER_XYZ")
