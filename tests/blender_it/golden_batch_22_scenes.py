# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 22 (V1X-NODES-22): the nodes Cycles drops, and AOV Output.

Each builder starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``), replaces the node tree of the plane's one material with its own tree, and
returns the scene. Each scene is driven by Generated through a Color Ramp (N5's row), whose two
stops differ in every channel, so every channel of the render varies (as in
golden_batch_21_scenes.py).

Cycles drops a dropped node and its links (shader.cpp:1449-1452), so each scene's render must equal
the render of the same scene without the dropped node. Script has no sockets without a script, so
its scene only adds the node beside the emission; Squeeze's output feeds a Principled Roughness, and
the Principled BSDF is lit by nothing, so its radiance is its Emission alone (Emission Strength 1,
Emission Colour the ramp), which keeps the scene non-degenerate. Every radiance is at most RAMP_MAX
= 0.875 < DOMAIN_MAX (golden_batch_21_scenes.py documents the band's domain).

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp of every scene: two stops at 0 and 1, each channel at most RAMP_MAX = 0.875 and
# differing between the stops (the batch-21 ramp, so the same bounds apply).
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
# The Emission strength of every scene: 1.0, so the radiance is the ramp colour, at most 0.875.
STRENGTH = 1.0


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


def _emit(tree: bpy.types.NodeTree) -> bpy.types.Node:
    """An Emission of STRENGTH into the material output's Surface."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = STRENGTH
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return emit


def script_dropped_scene() -> bpy.types.Scene:
    """The ramp of Generated in an Emission, and a Script node beside it, unlinked.

    A Script has no sockets without a script, so nothing links to it; the scene checks that the node
    alone does not change the render (Cycles drops it, shader.cpp:878-893).
    """
    scene, tree = _plane_tree()
    emit = _emit(tree)
    tree.links.new(_ramp(tree, _generated(tree)), emit.inputs["Color"])
    _node(tree, "ShaderNodeScript", "script")
    return scene


def squeeze_dropped_scene() -> bpy.types.Scene:
    """A Squeeze of Generated into a Principled Roughness; the ramp on Base Color and Emission.

    The Squeeze is dropped and its link with it, so the Principled keeps Roughness 0.5 (Blender's
    default). Its Base Color is the ramp too, but it is lit by nothing, so the radiance is the
    Emission (ramp times strength 1) alone.
    """
    scene, tree = _plane_tree()
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    squeeze = _node(tree, "ShaderNodeSqueeze", "squeeze")
    tree.links.new(_generated(tree), squeeze.inputs["Value"])
    tree.links.new(squeeze.outputs["Value"], principled.inputs["Roughness"])
    ramp = _ramp(tree, _generated(tree))
    tree.links.new(ramp, principled.inputs["Base Color"])
    tree.links.new(ramp, principled.inputs["Emission Color"])
    principled.inputs["Emission Strength"].default_value = STRENGTH
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    return scene


def aov_output_unaffected_scene() -> bpy.types.Scene:
    """The ramp of Generated in an Emission and in an AOV Output's Color, which writes no pass.

    The AOV Output has no output, so nothing leaves it; the surface's render is the ramp's, as
    without the AOV Output.
    """
    scene, tree = _plane_tree()
    emit = _emit(tree)
    ramp = _ramp(tree, _generated(tree))
    tree.links.new(ramp, emit.inputs["Color"])
    aov = _node(tree, "ShaderNodeOutputAOV", "aov")
    tree.links.new(ramp, aov.inputs["Color"])
    return scene
