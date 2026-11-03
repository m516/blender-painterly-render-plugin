# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 1: Value, RGB, Math and Vector Math (N1).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Each
scene drives one batch-1 node from Texture Coordinate's Generated output, except where the node has
no input socket (Value and RGB), which fold into a consumer (``## Open for Opus`` 5 of the card).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Value node's float (ShaderNodeValue's Value output), a dyadic rational so float32 holds it.
VALUE = 0.25

# The RGB node's colour (ShaderNodeRGB's Color output, RGBA). Three distinct channels, so a swap of
# channels changes the render.
RGBA = (0.25, 0.5, 0.75, 1.0)

# The Math node's constant second input (Value2) in math_scene. Dyadic, so float32 holds it.
MATH_SCALE = 0.25

# The Vector Math node's constant second input (Vector2) in vector_math_scene: (0.5, 0.25, 0.125).
# Dyadic, so float32 holds each component. With Generated in [0, 1]^3 the dot product is at most
# 0.5 + 0.25 + 0.125 = 0.875 <= 0.9921875 (the domain of B9's band).
DOT_VECTOR = (0.5, 0.25, 0.125)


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
    """The reference scene's plane material, with its node tree emptied for this batch's tree.

    The plane is the object ``GoldenPlane`` of ``build()``, whose one material is the one the tree
    is replaced in (N1's ruling: ``build()`` supplies the plane, the camera and the film).
    """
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


def value_scene() -> bpy.types.Scene:
    """Value (0.25) times Generated's float, the product as the Emission's Strength.

    ``value`` is folded into ``math``'s first input on the host (it has no input socket), so the
    Math node carries the constant; ``math.Value_001`` is linked from Texture Coordinate, so the
    constant folder cannot fold the whole graph (``constant_fold.cpp:20-29``). Generated lies in
    [0, 1] (the plane's bounding-box coordinates), so the radiance is at most 0.25 * 1 = 0.25,
    inside the domain [0, 0.9921875] (B9's rulings, "The band's domain").
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    value = _node(tree, "ShaderNodeValue", "value")
    value.outputs["Value"].default_value = VALUE
    math = _node(tree, "ShaderNodeMath", "math")
    math.operation = "MULTIPLY"
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], math.inputs["Value_001"])
    tree.links.new(value.outputs["Value"], math.inputs["Value"])
    tree.links.new(math.outputs["Value"], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def rgb_scene() -> bpy.types.Scene:
    """RGB colour times Generated, the Vector Math product as the Emission's Color.

    ``rgb`` has no input socket and folds into ``vmath``'s first input; ``vmath.Vector2`` is linked
    from Texture Coordinate, so ``fold_vector_math``'s zero rule cannot fire
    (``constant_fold.cpp:525-535``). Vector Math MULTIPLY is per component, and each component of
    Generated lies in [0, 1], so the largest radiance channel is 0.75 * 1 = 0.75, at most
    max(0.25, 0.5, 0.75) = 0.75 <= 0.9921875, inside the domain (B9's rulings, "The band's domain").
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    rgb = _node(tree, "ShaderNodeRGB", "rgb")
    rgb.outputs["Color"].default_value = RGBA
    vmath = _node(tree, "ShaderNodeVectorMath", "vmath")
    vmath.operation = "MULTIPLY"
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(rgb.outputs["Color"], vmath.inputs["Vector"])
    tree.links.new(coords.outputs["Generated"], vmath.inputs["Vector_001"])
    tree.links.new(vmath.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def math_scene() -> bpy.types.Scene:
    """Multiply-add of Generated's float with a constant, plus Blender's default third input.

    ``MULTIPLY_ADD`` is the operation that makes all three inputs available (step 1's probe), so
    ``Value3`` is exported at its Blender default, 0.5. ``Value1`` is linked from Texture
    Coordinate; ``Value2`` is the constant ``MATH_SCALE`` (0.25). The output is
    ``MATH_SCALE * g + 0.5`` with ``g`` the float of Generated, which lies in [0, 1] (the plane's
    bounding-box coordinates), so the radiance is at most 0.25 * 1 + 0.5 = 0.75, inside the domain.
    The earlier ``Generated * Generated + 0.5`` reaches 1.5 and is outside it (B9's rulings, "The
    band's domain").
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    math = _node(tree, "ShaderNodeMath", "math")
    math.operation = "MULTIPLY_ADD"
    math.inputs["Value_001"].default_value = MATH_SCALE
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], math.inputs["Value"])
    tree.links.new(math.outputs["Value"], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def vector_math_scene() -> bpy.types.Scene:
    """Dot product of Generated with the constant vector ``DOT_VECTOR``, as the Emission's Strength.

    ``DOT_PRODUCT`` makes the ``Value`` output available and the ``Vector`` output unavailable
    (step 1's probe), so the link is ``vmath.outputs["Value"]``. ``Vector2`` is the constant
    ``DOT_VECTOR`` = (0.5, 0.25, 0.125), dyadic so float32 holds it exactly. Generated lies in
    [0, 1]^3 (the plane's bounding-box coordinates), so the radiance ``dot(Generated, DOT_VECTOR)``
    is at most 0.5 + 0.25 + 0.125 = 0.875, inside the domain [0, 0.9921875] (B9's rulings, "The
    band's domain"). The earlier ``Generated . Generated`` reaches 2 and is outside it.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    vmath = _node(tree, "ShaderNodeVectorMath", "vmath")
    vmath.operation = "DOT_PRODUCT"
    vmath.inputs["Vector_001"].default_value = DOT_VECTOR
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], vmath.inputs["Vector"])
    tree.links.new(vmath.outputs["Value"], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene
