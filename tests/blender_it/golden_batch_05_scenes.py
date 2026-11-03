# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 5: Color Ramp and RGB Curves (N5).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
replaces the node tree of that scene's one material with its own tree, and returns the scene. Each
scene drives one batch-5 node from Texture Coordinate's Generated output, and each scene's Emission
Strength is ``EMISSION_STRENGTH`` so that Cycles' radiance stays inside the band's domain.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``), so this module is loaded only when its scene is rendered.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp's elements (position, colour), in position order: black, a mid colour at 0.5, and
# white at 1.0. The colours are dyadic, so float32 holds each channel exactly.
RAMP_ELEMENTS = (
    (0.0, (0.0, 0.0, 0.0)),
    (0.5, (0.25, 0.5, 0.75)),
    (1.0, (1.0, 1.0, 1.0)),
)

# The position and the x of the third point of the RGB Curves' first curve (the red curve, which is
# curves[0]). The point lies off the identity line, so the curve is not the identity.
CURVE_POINT = (0.5, 0.25)

# The cross product's second vector in rgb_curves_scene. With Generated's z at 0.5, the chain's
# components are (|y - 0.5|, x, x): every channel varies. Dyadic, so float32 holds each component.
CROSS_VECTOR = (0.0, 1.0, 1.0)

# The Emission's Strength in both scenes. Generated lies in [0, 1] (the plane's bounding-box
# coordinates). The ramp's colour is at most 1.0, and the curve's value at most 1.0000001 (the
# three-point curve's last sample, measured by bpy: CurveMapping.evaluate at x = 1.0 gives
# 1.0000001192092896). With Strength 0.5 the radiance is at most 0.5000001 <= 0.9921875, the band's
# domain (B9's rulings, "The band's domain"). Strength is a scene input, not a knob of painterly.
EMISSION_STRENGTH = 0.5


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


def color_ramp_scene() -> bpy.types.Scene:
    """Generated's float as the Color Ramp's position; the ramp's colour as the Emission's Color.

    ``Fac`` is linked from Texture Coordinate, so ``ConstantFolder::all_inputs_constant`` is false
    (``constant_fold.cpp:20-29``) and the node stays in the SVM. The ramp is ``RAMP_ELEMENTS``, and
    its colour is at most white (1.0), so the radiance is at most ``EMISSION_STRENGTH``.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    ramp = _node(tree, "ShaderNodeValToRGB", "ramp")
    elements = ramp.color_ramp.elements
    # The default ramp has two elements (black at 0.0, white at 1.0); the mid colour is added as
    # a third one, and the element at 1.0 keeps white.
    elements[0].position, elements[0].color = RAMP_ELEMENTS[0][0], (*RAMP_ELEMENTS[0][1], 1.0)
    elements[1].position, elements[1].color = RAMP_ELEMENTS[2][0], (*RAMP_ELEMENTS[2][1], 1.0)
    middle = elements.new(RAMP_ELEMENTS[1][0])
    middle.color = (*RAMP_ELEMENTS[1][1], 1.0)
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(coords.outputs["Generated"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def rgb_curves_scene() -> bpy.types.Scene:
    """A colour of Generated's components, through the RGB Curves, as the Emission's Color.

    The colour is ``(|y - 0.5|, x, x)`` for Generated ``(x, y, z)``: Vector Math ABSOLUTE of Vector
    Math CROSS of Generated with ``CROSS_VECTOR = (0, 1, 1)``. The cross product's components are
    ``(y*1 - z*1, z*0 - x*1, x*1 - y*0)`` with ``z = 0.5``, the plane's Generated z, which the
    probe measured constant at 0.5 (Blender's flat-plane texture space). So the chain gives
    ``(y - 0.5, -x, x)``, and ABSOLUTE makes it ``(|y - 0.5|, x, x)``, which varies in every
    channel. A plain Generated link would leave blue constant, and Separate/Combine XYZ are not
    in the node table. ``Fac`` stays at Blender's 1.0. The red curve gets the third point
    ``CURVE_POINT``; ``update()`` rebuilds the mapping's table, because ``CurveMapping.evaluate``
    reads the cached table and a point added without the update changes no sample (measured by
    the card's probe). The other three curves stay at identity.

    Bound: ``|y - 0.5| <= 0.5`` and ``x <= 1``. The red curve on ``[0, 0.5]`` is at most its value
    at 0.5, 0.25 (the points (0, 0), (0.5, 0.25), (1, 1) are monotone), and the identity channels
    are at most 1.0000001192092896 (the table's last sample, measured). With Strength 0.5 the
    radiance is at most 0.5 * 1.0000001192092896 = 0.5000000596 <= 0.9921875.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    cross = _node(tree, "ShaderNodeVectorMath", "cross")
    cross.operation = "CROSS_PRODUCT"
    cross.inputs["Vector_001"].default_value = CROSS_VECTOR
    absolute = _node(tree, "ShaderNodeVectorMath", "absolute")
    absolute.operation = "ABSOLUTE"
    curves = _node(tree, "ShaderNodeRGBCurve", "curves")
    curves.mapping.curves[0].points.new(*CURVE_POINT)
    curves.mapping.update()
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(coords.outputs["Generated"], cross.inputs["Vector"])
    tree.links.new(cross.outputs["Vector"], absolute.inputs["Vector"])
    tree.links.new(absolute.outputs["Vector"], curves.inputs["Color"])
    tree.links.new(curves.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene
