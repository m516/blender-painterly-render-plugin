# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 16b (N16b): Mix, Map Range and the legacy Mix RGB.

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Every
scene's Emission Strength is ``EMISSION_STRENGTH`` = 0.5, and each builder states the largest value
``m`` its colour can take, so Cycles' radiance is at most ``0.5 * m``; the largest ``m`` below is
1.125 (the unclamped float mix), so the largest radiance is 0.5625 < DOMAIN_MAX = 0.9921875 (B9
rulings, "The band's domain").

Two inputs drive the scenes:
- ``N``, the unit vector of Generated (a Vector Math NORMALIZE), as in batch 16: Generated's z is
  the plane's constant 0.5, so N varies in every component, and every component is in [0, 1].
- ``G``, the vector ``(x, y, x)`` of Generated's x and y (Separate and Combine XYZ), for the Map
  Range scenes. The image is 64 px square (experiments/012's lever_set.json), so a pixel centre's
  x and y are ``(i + 0.5) / 64`` exactly (golden_scenes.py:25). Every Map Range bound below is a
  multiple of 1/8, so each STEPPED boundary (``floor(factor * (steps + 1))`` changes where
  ``factor * 4`` is an integer, map_range.h:39-42, :85-91) lies at a multiple of 1/32 in x or y,
  half a pixel (1/128) from every centre: the edge rule of batch 14 holds with no offset.

Five builders are golden gaps, not registered in ``golden_scenes.py``: the DODGE, DIVIDE, SATURATION
and VALUE colour mixes and the SMOOTHERSTEP vector Map Range miss the band (the V1X-N16b commit's
gaps table); they stay here so experiment 016 can render them with the same recipe.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Emission's Strength in every scene: a dyadic rational, so the scaling is exact in float32.
EMISSION_STRENGTH = 0.5

# Mix (float, vector, colour) and Mix RGB: the factor and the constant B (dyadic rationals). With
# A in [0, 1] and B in [0, 1] a clamped-factor MIX stays in [0, 1].
MIX_FACTOR = 0.25
MIX_FLOAT_B = 1.0
MIX_VECTOR_B = (1.0, 0.0, 0.5)
MIX_NON_UNIFORM_FACTOR = (0.25, 0.5, 0.75)
MIX_NON_UNIFORM_B = (0.0, 1.0, 0.5)
# The colour scenes: B and a factor other than the default; Clamp Result on keeps every blend in
# [0, 1] (mix.h: svm_node_mix_color clamps the result when use_clamp_result is set).
MIX_COLOR_B = (0.25, 0.5, 0.75)
MIX_COLOR_FACTOR = 0.75
# The unclamped-factor scenes: a factor above 1 extrapolates past B. Float: 1.5 * 0.75 - 0.5 * a
# with a in [1/6, 5/6] (Generated's average) is in [0.708, 1.042], so m = 1.125 bounds it. Colour:
# 1.5 * 0.5 - 0.5 * N is in [0.25, 0.75].
UNCLAMPED_FACTOR = 1.5
UNCLAMPED_FLOAT_B = 0.75
UNCLAMPED_COLOR_B = (0.5, 0.5, 0.5)
# Every blend_type of bpy 5.2.2's Mix (and Mix RGB), in RNA order.
BLEND_TYPES = (
    "MIX",
    "DARKEN",
    "MULTIPLY",
    "BURN",
    "LIGHTEN",
    "SCREEN",
    "DODGE",
    "ADD",
    "OVERLAY",
    "SOFT_LIGHT",
    "LINEAR_LIGHT",
    "DIFFERENCE",
    "EXCLUSION",
    "SUBTRACT",
    "DIVIDE",
    "HUE",
    "SATURATION",
    "COLOR",
    "VALUE",
)

# Map Range, float: Value is Generated's x. From [0.25, 0.75] to [0.375, 0.625]: clamped, the
# output is in [0.375, 0.625]; unclamped, LINEAR gives 0.25 + 0.5 x in [0.25, 0.75].
MAP_FROM_MIN = 0.25
MAP_FROM_MAX = 0.75
MAP_TO_MIN = 0.375
MAP_TO_MAX = 0.625
# STEPPED's steps: not the default 4, so the Steps default is exported and checked.
MAP_STEPS = 3.0
# Map Range, vector: Vector is G = (x, y, x). Per channel: R maps [0.25, 0.75] to [0.375, 0.625],
# G [0, 1] to [0.25, 0.75] and B [0.5, 1] to [0.25, 0.5]. Unclamped LINEAR: R = 0.25 + 0.5 x,
# G = 0.25 + 0.5 y, B = 0.5 x, all in [0, 0.75].
VECTOR_FROM_MIN = (0.25, 0.0, 0.5)
VECTOR_FROM_MAX = (0.75, 1.0, 1.0)
VECTOR_TO_MIN = (0.375, 0.25, 0.25)
VECTOR_TO_MAX = (0.625, 0.75, 0.5)
VECTOR_STEPS = (3.0, 3.0, 3.0)


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree, bpy.types.Node]:
    """The reference plane material emptied, with a new Material Output node."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree, _node(tree, "ShaderNodeOutputMaterial", "output")


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _unit_generated(tree: bpy.types.NodeTree) -> bpy.types.NodeSocket:
    """N: the ``Vector`` output of a Vector Math NORMALIZE of Generated."""
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    normalize = _node(tree, "ShaderNodeVectorMath", "normalize")
    normalize.operation = "NORMALIZE"
    tree.links.new(coords.outputs["Generated"], normalize.inputs["Vector"])
    return normalize.outputs["Vector"]


def _generated_xyx(tree: bpy.types.NodeTree) -> tuple[bpy.types.NodeSocket, bpy.types.NodeSocket]:
    """Generated's x (a float socket) and G = (x, y, x) (a vector socket)."""
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    separate = _node(tree, "ShaderNodeSeparateXYZ", "separate")
    combine = _node(tree, "ShaderNodeCombineXYZ", "combine")
    tree.links.new(coords.outputs["Generated"], separate.inputs["Vector"])
    tree.links.new(separate.outputs["X"], combine.inputs["X"])
    tree.links.new(separate.outputs["Y"], combine.inputs["Y"])
    tree.links.new(separate.outputs["X"], combine.inputs["Z"])
    return separate.outputs["X"], combine.outputs["Vector"]


def _emit(tree: bpy.types.NodeTree, output: bpy.types.Node, colour: bpy.types.NodeSocket) -> None:
    """An Emission of Strength EMISSION_STRENGTH coloured by ``colour``, on the output's Surface."""
    emission = _node(tree, "ShaderNodeEmission", "emit")
    emission.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(colour, emission.inputs["Color"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])


def _available(node: bpy.types.Node, name: str) -> bpy.types.NodeSocket:
    """The available input of ``node`` whose UI name is ``name`` (Mix has one per data type)."""
    return next(s for s in node.inputs if s.name == name and not s.is_unavailable)


def _input(node: bpy.types.Node, identifier: str) -> bpy.types.NodeSocket:
    """The input of ``node`` whose identifier is ``identifier``, available or not.

    ``node.inputs[key]`` finds only available sockets on bpy 5.2.2 (a KeyError for Map Range's
    ``Steps`` outside STEPPED), so the scenes look sockets up by identifier.
    """
    return next(s for s in node.inputs if s.identifier == identifier)


def _available_output(node: bpy.types.Node) -> bpy.types.NodeSocket:
    """The one available output of a Mix or Map Range node."""
    return next(s for s in node.outputs if not s.is_unavailable)


def mix_float_scene(
    factor: float = MIX_FACTOR, b: float = MIX_FLOAT_B, clamp_factor: bool = True
) -> bpy.types.Scene:
    """Mix, FLOAT: A is Generated (its average, in [1/6, 5/6]), B a constant; a grey.

    With the defaults the output is 0.75 a + 0.25 <= 1 (m = 1).
    """
    scene, tree, output = _plane_tree()
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    mix = _node(tree, "ShaderNodeMix", "mix")
    mix.data_type = "FLOAT"
    mix.clamp_factor = clamp_factor
    _available(mix, "Factor").default_value = factor
    _available(mix, "B").default_value = b
    tree.links.new(coords.outputs["Generated"], _available(mix, "A"))
    _emit(tree, output, _available_output(mix))
    return scene


def mix_float_unclamped_factor_scene() -> bpy.types.Scene:
    """Mix, FLOAT, Clamp Factor off with factor 1.5: in [0.708, 1.042] (m = 1.125)."""
    return mix_float_scene(UNCLAMPED_FACTOR, UNCLAMPED_FLOAT_B, clamp_factor=False)


def mix_vector_scene() -> bpy.types.Scene:
    """Mix, VECTOR, UNIFORM: 0.75 N + 0.25 MIX_VECTOR_B, each component in [0, 1] (m = 1)."""
    scene, tree, output = _plane_tree()
    mix = _node(tree, "ShaderNodeMix", "mix")
    mix.data_type = "VECTOR"
    mix.factor_mode = "UNIFORM"
    _available(mix, "Factor").default_value = MIX_FACTOR
    _available(mix, "B").default_value = MIX_VECTOR_B
    tree.links.new(_unit_generated(tree), _available(mix, "A"))
    _emit(tree, output, _available_output(mix))
    return scene


def mix_vector_non_uniform_scene() -> bpy.types.Scene:
    """Mix, VECTOR, NON_UNIFORM: a factor per component, each output in [0, 1] (m = 1)."""
    scene, tree, output = _plane_tree()
    mix = _node(tree, "ShaderNodeMix", "mix")
    mix.data_type = "VECTOR"
    mix.factor_mode = "NON_UNIFORM"
    _available(mix, "Factor").default_value = MIX_NON_UNIFORM_FACTOR
    _available(mix, "B").default_value = MIX_NON_UNIFORM_B
    tree.links.new(_unit_generated(tree), _available(mix, "A"))
    _emit(tree, output, _available_output(mix))
    return scene


def mix_color_scene(
    blend_type: str,
    factor: float = MIX_COLOR_FACTOR,
    b: tuple[float, float, float] = MIX_COLOR_B,
    clamp_factor: bool = True,
    clamp_result: bool = True,
) -> bpy.types.Scene:
    """Mix, RGBA, of ``blend_type``: A is N, B a constant colour.

    With Clamp Result on, the output is in [0, 1] whatever the blend (m = 1).

    Args:
        blend_type: a Mix ``blend_type``.
        factor: the Factor.
        b: the B colour (RGB; alpha 1).
        clamp_factor: Clamp Factor.
        clamp_result: Clamp Result.

    Returns:
        The golden scene.
    """
    scene, tree, output = _plane_tree()
    mix = _node(tree, "ShaderNodeMix", "mix")
    mix.data_type = "RGBA"
    mix.blend_type = blend_type
    mix.clamp_factor = clamp_factor
    mix.clamp_result = clamp_result
    _available(mix, "Factor").default_value = factor
    _available(mix, "B").default_value = (*b, 1.0)
    tree.links.new(_unit_generated(tree), _available(mix, "A"))
    _emit(tree, output, _available_output(mix))
    return scene


def mix_color_unclamped_factor_scene() -> bpy.types.Scene:
    """Mix, RGBA, MIX, Clamp Factor and Clamp Result off, factor 1.5: in [0.25, 0.75] (m = 1)."""
    return mix_color_scene(
        "MIX", UNCLAMPED_FACTOR, UNCLAMPED_COLOR_B, clamp_factor=False, clamp_result=False
    )


def _mix_color_builder(blend_type: str):
    """The builder of the Mix RGBA scene of ``blend_type``."""

    def builder() -> bpy.types.Scene:
        return mix_color_scene(blend_type)

    builder.__name__ = f"mix_color_{blend_type.lower()}_scene"
    builder.__doc__ = f"Mix, RGBA, {blend_type}, Clamp Result on (m = 1)."
    return builder


# One module-level builder per blend type: mix_color_mix_scene, ..., mix_color_value_scene.
for _blend in BLEND_TYPES:
    globals()[f"mix_color_{_blend.lower()}_scene"] = _mix_color_builder(_blend)


def mix_rgb_scene(blend_type: str = "MIX", use_clamp: bool = False) -> bpy.types.Scene:
    """Legacy Mix RGB of ``blend_type``: Color1 is N, Color2 is MIX_COLOR_B, Fac MIX_FACTOR.

    MIX stays in [0, 1]; OVERLAY with Clamp on is clamped to [0, 1] (m = 1).
    """
    scene, tree, output = _plane_tree()
    mix = _node(tree, "ShaderNodeMixRGB", "mix")
    mix.blend_type = blend_type
    mix.use_clamp = use_clamp
    mix.inputs["Fac"].default_value = MIX_FACTOR
    mix.inputs["Color2"].default_value = (*MIX_COLOR_B, 1.0)
    tree.links.new(_unit_generated(tree), mix.inputs["Color1"])
    _emit(tree, output, mix.outputs["Color"])
    return scene


def mix_rgb_overlay_clamp_scene() -> bpy.types.Scene:
    """Legacy Mix RGB, OVERLAY, Clamp on."""
    return mix_rgb_scene("OVERLAY", use_clamp=True)


def map_range_scene(interpolation: str, clamp: bool = True) -> bpy.types.Scene:
    """Map Range, FLOAT, of ``interpolation``: Value is Generated's x; a grey (m = 0.75).

    Args:
        interpolation: the ``interpolation_type``.
        clamp: the node's Clamp.

    Returns:
        The golden scene.
    """
    scene, tree, output = _plane_tree()
    x, _ = _generated_xyx(tree)
    node = _node(tree, "ShaderNodeMapRange", "map_range")
    node.data_type = "FLOAT"
    node.interpolation_type = interpolation
    node.clamp = clamp
    _input(node, "From Min").default_value = MAP_FROM_MIN
    _input(node, "From Max").default_value = MAP_FROM_MAX
    _input(node, "To Min").default_value = MAP_TO_MIN
    _input(node, "To Max").default_value = MAP_TO_MAX
    _input(node, "Steps").default_value = MAP_STEPS
    tree.links.new(x, node.inputs["Value"])
    _emit(tree, output, node.outputs["Result"])
    return scene


def vector_map_range_scene(interpolation: str, clamp: bool = True) -> bpy.types.Scene:
    """Map Range, FLOAT_VECTOR, of ``interpolation``: Vector is G = (x, y, x) (m = 0.75).

    Args:
        interpolation: the ``interpolation_type``.
        clamp: the node's Clamp.

    Returns:
        The golden scene.
    """
    scene, tree, output = _plane_tree()
    _, xyx = _generated_xyx(tree)
    node = _node(tree, "ShaderNodeMapRange", "map_range")
    node.data_type = "FLOAT_VECTOR"
    node.interpolation_type = interpolation
    node.clamp = clamp
    _input(node, "From_Min_FLOAT3").default_value = VECTOR_FROM_MIN
    _input(node, "From_Max_FLOAT3").default_value = VECTOR_FROM_MAX
    _input(node, "To_Min_FLOAT3").default_value = VECTOR_TO_MIN
    _input(node, "To_Max_FLOAT3").default_value = VECTOR_TO_MAX
    _input(node, "Steps_FLOAT3").default_value = VECTOR_STEPS
    tree.links.new(xyx, node.inputs["Vector"])
    _emit(tree, output, node.outputs["Vector"])
    return scene


def map_range_linear_scene() -> bpy.types.Scene:
    """Map Range, FLOAT, LINEAR, Clamp on."""
    return map_range_scene("LINEAR")


def map_range_linear_unclamped_scene() -> bpy.types.Scene:
    """Map Range, FLOAT, LINEAR, Clamp off."""
    return map_range_scene("LINEAR", clamp=False)


def map_range_stepped_scene() -> bpy.types.Scene:
    """Map Range, FLOAT, STEPPED (Steps 3), Clamp on."""
    return map_range_scene("STEPPED")


def map_range_smoothstep_scene() -> bpy.types.Scene:
    """Map Range, FLOAT, SMOOTHSTEP, Clamp on."""
    return map_range_scene("SMOOTHSTEP")


def map_range_smootherstep_scene() -> bpy.types.Scene:
    """Map Range, FLOAT, SMOOTHERSTEP, Clamp on."""
    return map_range_scene("SMOOTHERSTEP")


def vector_map_range_linear_scene() -> bpy.types.Scene:
    """Map Range, FLOAT_VECTOR, LINEAR, Clamp on."""
    return vector_map_range_scene("LINEAR")


def vector_map_range_linear_unclamped_scene() -> bpy.types.Scene:
    """Map Range, FLOAT_VECTOR, LINEAR, Clamp off."""
    return vector_map_range_scene("LINEAR", clamp=False)


def vector_map_range_stepped_scene() -> bpy.types.Scene:
    """Map Range, FLOAT_VECTOR, STEPPED (Steps 3 per component), Clamp on."""
    return vector_map_range_scene("STEPPED")


def vector_map_range_smoothstep_scene() -> bpy.types.Scene:
    """Map Range, FLOAT_VECTOR, SMOOTHSTEP, Clamp on."""
    return vector_map_range_scene("SMOOTHSTEP")


def vector_map_range_smootherstep_scene() -> bpy.types.Scene:
    """Map Range, FLOAT_VECTOR, SMOOTHERSTEP, Clamp on."""
    return vector_map_range_scene("SMOOTHERSTEP")
