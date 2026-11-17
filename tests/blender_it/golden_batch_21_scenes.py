# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 21 (V1X-N21): Float Curve, Mix (Legacy), Normal, Radial Tiling,
Light Falloff and Gabor Texture.

Each builder starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``), replaces the node tree of that scene's one material with its own tree, and
returns the scene. Every scene is driven by Generated. The plane's Generated z is a constant, so a
colour taken from Generated alone would not vary in blue; the scenes take their colour from a Color
Ramp (N5's row) of Generated's float instead, whose two stops differ in every channel, so every
channel varies. Cycles' radiance must stay in the band's domain [0, DOMAIN_MAX = 0.9921875] (B9
rulings, "The band's domain"); each bound is written beside its constants. Where a node's range has
no closed form (Radial Tiling's outputs), the bound is a clamp the scene applies itself.

The Curves Info, Point Info and Volume Info nodes have no scene: every output is a constant on a
mesh, which the golden rule's non-degeneracy refuses (batches 13-15, ruling 3).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp of every scene: two stops at 0 and 1, linear, each channel at most RAMP_MAX = 0.875
# and differing between the stops, so every channel of its output varies with its Fac and lies in
# [0.125, 0.875] (a linear ramp stays between its stops; its Fac is clamped to [0, 1]).
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
# The Emission strength of a scene whose colour is a ramp colour: 0.875 * 1 = 0.875 < DOMAIN_MAX.
STRENGTH = 1.0

# Float Curve: three points, all with VECTOR handles, so the curve is the polyline through them
# (y in [0.125, 0.875], so the curve, and the ramp's Fac, stay in [0, 1]). Its Value input is
# Generated's float (the average of the three components) and its Factor is Blender's default 1.
FLOAT_CURVE_POINTS = ((0.0, 0.125), (0.5, 0.875), (1.0, 0.25))

# Mix (Legacy): Color1 is the ramp of Generated, Color2 is Generated, at a constant Fac. For each
# blend below both colours lie in [0, 1]^3 and the blend of two such colours lies in [0, 1]^3
# (MULTIPLY: a product; OVERLAY: each branch maps [0, 1]^2 into [0, 1]; HUE: an HSV round trip of
# colours in [0, 1]; ADD with Clamp: clamped to [0, 1] by use_clamp, kernel/svm/mix.h). The Emission
# strength is MIX_STRENGTH, so the radiance is at most 0.875 < DOMAIN_MAX.
MIX_FAC = 0.75
MIX_STRENGTH = 0.875

# Normal: the direction is the unit vector (0.48, 0.6, 0.64) (0.48^2 + 0.6^2 + 0.64^2 = 1), and the
# Normal input is Generated, whose components are non-negative, so Dot = dot(direction,
# normalize(Generated)) lies in [0, 1]. Dot is the Emission strength of a ramp colour: <= 0.875.
NORMAL_DIRECTION = (0.48, 0.6, 0.64)

# Radial Tiling: its Vector is Generated mapped to [-1, 1]^2 by a POINT Mapping
# (out = v * 2 - 1, kernel/svm/mapping_util.h:24-25), with RADIAL_SIDES sides. The colour is a
# clamped Mix (Legacy) MIX of the ramp (Color2) and Segment Coordinates (Color1) at Fac = Segment
# Width; use_clamp clamps the result to [0, 1]^3. Segment ID (an integer in [0, RADIAL_SIDES - 1])
# drives the strength RADIAL_ID_SCALE * id + RADIAL_ID_OFFSET, at most 0.125 * 4 + 0.375 = 0.875.
RADIAL_SIDES = 5.0
RADIAL_ID_SCALE = 0.125
RADIAL_ID_OFFSET = 0.375

# Light Falloff: the ray length on the plane is the camera's height above it,
# golden_scenes.CAMERA_OFFSET_Z = 5.5 (an orthographic camera looking down -Z). Linear is
# Strength * 5.5 and Constant is Strength * 5.5^2, times 5.5^2 / (Smooth + 5.5^2) when Smooth > 0
# (kernel/svm/light_path.h:116-137). The strengths are dyadic: 0.15625 * 5.5 = 0.859375 and
# 0.03125 * 30.25 * 30.25 / 31.25 = 0.9150625 (at Smooth 1), each below DOMAIN_MAX, and the ramp
# colour is at most 0.875, so the radiance is lower still.
FALLOFF_LINEAR_STRENGTH = 0.15625
FALLOFF_CONSTANT_STRENGTH = 0.03125
FALLOFF_SMOOTH = 1.0

# Gabor: Blender's defaults (Scale 5, Frequency 2, Anisotropy 1), Vector = Generated; the Value
# output is the ramp's Fac (the ramp clamps it to [0, 1]), so the radiance is at most 0.875.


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


def _generated(tree: bpy.types.NodeTree) -> bpy.types.NodeSocket:
    """Texture Coordinate's Generated output."""
    return _node(tree, "ShaderNodeTexCoord", "coords").outputs["Generated"]


def _ramp(tree: bpy.types.NodeTree, fac: bpy.types.NodeSocket) -> bpy.types.NodeSocket:
    """A linear Color Ramp from RAMP_LOW to RAMP_HIGH of ``fac``; its Color output."""
    ramp = _node(tree, "ShaderNodeValToRGB", "ramp")
    elements = ramp.color_ramp.elements
    elements[0].position = 0.0
    elements[0].color = (*RAMP_LOW, 1.0)
    elements[1].position = 1.0
    elements[1].color = (*RAMP_HIGH, 1.0)
    tree.links.new(fac, ramp.inputs["Fac"])
    return ramp.outputs["Color"]


def _emit(tree: bpy.types.NodeTree, strength: float) -> bpy.types.Node:
    """An Emission of ``strength`` into the material output's Surface."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = strength
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return emit


def float_curve_scene() -> bpy.types.Scene:
    """The ramp colour at Fac = Float Curve(Generated's float), the polyline FLOAT_CURVE_POINTS."""
    scene, tree = _plane_tree()
    curve = _node(tree, "ShaderNodeFloatCurve", "curve")
    points = curve.mapping.curves[0].points
    points[0].location = FLOAT_CURVE_POINTS[0]
    points[1].location = FLOAT_CURVE_POINTS[2]
    points.new(*FLOAT_CURVE_POINTS[1])
    for point in points:
        point.handle_type = "VECTOR"
    curve.mapping.update()
    tree.links.new(_generated(tree), curve.inputs["Value"])
    emit = _emit(tree, STRENGTH)
    tree.links.new(_ramp(tree, curve.outputs["Value"]), emit.inputs["Color"])
    return scene


def _mix_legacy_scene(blend_type: str, use_clamp: bool) -> bpy.types.Scene:
    """Mix (Legacy) of the ramp of Generated (Color1) and Generated (Color2) at MIX_FAC."""
    scene, tree = _plane_tree()
    generated = _generated(tree)
    mix = _node(tree, "ShaderNodeMixRGB", "mix")
    mix.blend_type = blend_type
    mix.use_clamp = use_clamp
    mix.inputs["Fac"].default_value = MIX_FAC
    tree.links.new(_ramp(tree, generated), mix.inputs["Color1"])
    tree.links.new(generated, mix.inputs["Color2"])
    emit = _emit(tree, MIX_STRENGTH)
    tree.links.new(mix.outputs["Color"], emit.inputs["Color"])
    return scene


def mix_legacy_multiply_scene() -> bpy.types.Scene:
    """Mix (Legacy), ``MULTIPLY``."""
    return _mix_legacy_scene("MULTIPLY", False)


def mix_legacy_overlay_scene() -> bpy.types.Scene:
    """Mix (Legacy), ``OVERLAY``."""
    return _mix_legacy_scene("OVERLAY", False)


def mix_legacy_hue_scene() -> bpy.types.Scene:
    """Mix (Legacy), ``HUE``."""
    return _mix_legacy_scene("HUE", False)


def mix_legacy_add_clamp_scene() -> bpy.types.Scene:
    """Mix (Legacy), ``ADD`` with Clamp."""
    return _mix_legacy_scene("ADD", True)


def normal_scene() -> bpy.types.Scene:
    """Normal's Dot of Generated against NORMAL_DIRECTION as the strength of the ramp colour."""
    scene, tree = _plane_tree()
    generated = _generated(tree)
    normal = _node(tree, "ShaderNodeNormal", "normal")
    normal.outputs["Normal"].default_value = NORMAL_DIRECTION
    tree.links.new(generated, normal.inputs["Normal"])
    emit = _emit(tree, STRENGTH)
    tree.links.new(_ramp(tree, generated), emit.inputs["Color"])
    tree.links.new(normal.outputs["Dot"], emit.inputs["Strength"])
    return scene


def radial_tiling_scene() -> bpy.types.Scene:
    """Radial Tiling of Generated in [-1, 1]^2: its coordinates, width and id, emitted."""
    scene, tree = _plane_tree()
    generated = _generated(tree)
    mapping = _node(tree, "ShaderNodeMapping", "to_unit_square")
    mapping.inputs["Location"].default_value = (-1.0, -1.0, 0.0)
    mapping.inputs["Scale"].default_value = (2.0, 2.0, 1.0)
    tree.links.new(generated, mapping.inputs["Vector"])
    tiling = _node(tree, "ShaderNodeRadialTiling", "tiling")
    tiling.inputs["Sides"].default_value = RADIAL_SIDES
    tree.links.new(mapping.outputs["Vector"], tiling.inputs["Vector"])
    mix = _node(tree, "ShaderNodeMixRGB", "mix")
    mix.use_clamp = True
    tree.links.new(tiling.outputs["Segment Width"], mix.inputs["Fac"])
    tree.links.new(tiling.outputs["Segment Coordinates"], mix.inputs["Color1"])
    tree.links.new(_ramp(tree, generated), mix.inputs["Color2"])
    strength = _node(tree, "ShaderNodeMath", "strength")
    strength.operation = "MULTIPLY_ADD"
    strength.inputs[1].default_value = RADIAL_ID_SCALE
    strength.inputs[2].default_value = RADIAL_ID_OFFSET
    tree.links.new(tiling.outputs["Segment ID"], strength.inputs[0])
    emit = _emit(tree, STRENGTH)
    tree.links.new(mix.outputs["Color"], emit.inputs["Color"])
    tree.links.new(strength.outputs["Value"], emit.inputs["Strength"])
    return scene


def _light_falloff_scene(output: str, strength: float, smooth: float) -> bpy.types.Scene:
    """The ramp colour at the strength of Light Falloff's ``output``."""
    scene, tree = _plane_tree()
    falloff = _node(tree, "ShaderNodeLightFalloff", "falloff")
    falloff.inputs["Strength"].default_value = strength
    falloff.inputs["Smooth"].default_value = smooth
    emit = _emit(tree, STRENGTH)
    tree.links.new(_ramp(tree, _generated(tree)), emit.inputs["Color"])
    tree.links.new(falloff.outputs[output], emit.inputs["Strength"])
    return scene


def light_falloff_linear_scene() -> bpy.types.Scene:
    """Light Falloff's Linear output at FALLOFF_LINEAR_STRENGTH, Smooth 0."""
    return _light_falloff_scene("Linear", FALLOFF_LINEAR_STRENGTH, 0.0)


def light_falloff_constant_smooth_scene() -> bpy.types.Scene:
    """Light Falloff's Constant output at FALLOFF_CONSTANT_STRENGTH, Smooth FALLOFF_SMOOTH."""
    return _light_falloff_scene("Constant", FALLOFF_CONSTANT_STRENGTH, FALLOFF_SMOOTH)


def _gabor_scene(gabor_type: str) -> bpy.types.Scene:
    """The ramp colour at Fac = the Gabor Texture's Value of Generated, at Blender's defaults."""
    scene, tree = _plane_tree()
    gabor = _node(tree, "ShaderNodeTexGabor", "gabor")
    gabor.gabor_type = gabor_type
    tree.links.new(_generated(tree), gabor.inputs["Vector"])
    emit = _emit(tree, STRENGTH)
    tree.links.new(_ramp(tree, gabor.outputs["Value"]), emit.inputs["Color"])
    return scene


def gabor_2d_scene() -> bpy.types.Scene:
    """Gabor Texture, ``2D``."""
    return _gabor_scene("2D")


def gabor_3d_scene() -> bpy.types.Scene:
    """Gabor Texture, ``3D``."""
    return _gabor_scene("3D")


# Vector Curves (V1X-VECCURVES, N21's deviation 1): the colour is the node's Vector output, and its
# input is ABSOLUTE(CROSS(Generated, (0, 1, 1))) = (|y - 0.5|, x, x), the chain of rgb_curves_scene
# (golden_batch_05_scenes.py) with z = 0.5, so every channel varies. The three curves are polylines
# with VECTOR handles (the table is then the polyline through the points), with x in [0, 1] at both
# ends of every curve, so min_x = 0 and max_x = 1 for curves 0-2 (curvemapping_minmax with three
# curves, shader.cpp:387). Each curve's points have y in [0.125, 0.875] and the curve is not
# monotone, so the curves are not the identity. The Fac input stays at Blender's 1.0.
VECTOR_CURVES_X_POINTS = ((0.0, 0.125), (0.5, 0.875), (1.0, 0.25))
VECTOR_CURVES_Y_POINTS = ((0.0, 0.75), (0.25, 0.25), (1.0, 0.875))
VECTOR_CURVES_Z_POINTS = ((0.0, 0.875), (0.75, 0.125), (1.0, 0.5))
# The Emission strength of vector_curves_scene: 1.0, so the radiance is the curves' output. Every
# output is a table sample of a curve whose points lie in [0.125, 0.875]; a polyline's table stays
# within its points' range up to float32 round-off (float_curve's measured overshoot is 2.1e-7), so
# the radiance is at most 0.875 + 2^-20 < DOMAIN_MAX.
VECTOR_CURVES_STRENGTH = 1.0


def _set_curve(curve: bpy.types.CurveMap, points: tuple[tuple[float, float], ...]) -> None:
    """Give ``curve`` the three ``points`` (x ascending) with VECTOR handles; the caller updates."""
    curve_points = curve.points
    curve_points[0].location = points[0]
    curve_points[1].location = points[2]
    curve_points.new(*points[1])
    for point in curve_points:
        point.handle_type = "VECTOR"


def vector_curves_scene() -> bpy.types.Scene:
    """Vector Curves on ABSOLUTE(CROSS(Generated, (0, 1, 1))), its Vector output as the colour.

    Bound: the input is (|y - 0.5|, x, x) with x, y in [0, 1] (the plane's Generated), so each
    curve's argument lies in [0, 1], and each output lies in [0.125, 0.875] (plus the float32
    overshoot above), so Cycles' radiance is at most 0.875 + 2^-20 <= DOMAIN_MAX.
    """
    scene, tree = _plane_tree()
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    cross = _node(tree, "ShaderNodeVectorMath", "cross")
    cross.operation = "CROSS_PRODUCT"
    cross.inputs["Vector_001"].default_value = (0.0, 1.0, 1.0)
    absolute = _node(tree, "ShaderNodeVectorMath", "absolute")
    absolute.operation = "ABSOLUTE"
    curves = _node(tree, "ShaderNodeVectorCurve", "curves")
    mapping = curves.mapping
    _set_curve(mapping.curves[0], VECTOR_CURVES_X_POINTS)
    _set_curve(mapping.curves[1], VECTOR_CURVES_Y_POINTS)
    _set_curve(mapping.curves[2], VECTOR_CURVES_Z_POINTS)
    mapping.update()
    emit = _emit(tree, VECTOR_CURVES_STRENGTH)
    tree.links.new(coords.outputs["Generated"], cross.inputs["Vector"])
    tree.links.new(cross.outputs["Vector"], absolute.inputs["Vector"])
    tree.links.new(absolute.outputs["Vector"], curves.inputs["Vector"])
    tree.links.new(curves.outputs["Vector"], emit.inputs["Color"])
    return scene
