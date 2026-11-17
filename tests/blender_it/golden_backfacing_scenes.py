# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of the Geometry node's Backfacing output (V1X-BACKFACE, SPEC section 6).

Each builder starts from the perspective plane of batch 18 (``golden_batch_18_scenes``: B9's
plane, scaled, seen by a perspective camera, flat shaded), replaces the node tree of that plane's
one material with its own tree, and returns the scene. The tree is

    colour = (0.25 * Generated.x + 0.25) + 0.25 * Backfacing

and feeds ``colour`` to an Emission's Color, so Backfacing (0 or 1) is the only thing that
differs between the two sides of the plane:

- ``backfacing_front_scene``: the plane is seen from its front (the normal (0, 0, 1) faces the
  camera), so Backfacing is 0 on every pixel and the colour lies in [0.25, 0.5].
- ``backfacing_back_scene``: the same plane with its face winding reversed, so the camera sees its
  back; Backfacing is 1 on every pixel and the colour lies in [0.5, 0.75].

Both ranges are inside the band's domain [0, 0.9921875] (B9 rulings, "The band's domain"): the
largest value is 0.25 + 0.25 + 0.25 = 0.75. Every constant is a dyadic rational, so it is exact in
float32. The gradient keeps each render non-degenerate (N1's rule), so a constant Backfacing cannot
pass by itself. A sign-inverted flag read would move both scenes out of their ranges and fail both
goldens.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bmesh
import bpy

# The gradient: GRADIENT_SCALE * Generated.x + GRADIENT_OFFSET lies in [0.25, 0.5] over the plane.
GRADIENT_SCALE = 0.25
GRADIENT_OFFSET = 0.25
# Backfacing's weight: 0 on the front, 1 on the back, times BACKFACING_WEIGHT (0.25).
BACKFACING_WEIGHT = 0.25


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _batch_18() -> ModuleType:
    """``golden_batch_18_scenes.py`` loaded by path, for its perspective plane."""
    return _load(Path(__file__).resolve().with_name("golden_batch_18_scenes.py"), "golden_batch_18")


def _empty_tree(scene: bpy.types.Scene) -> bpy.types.NodeTree:
    """The plane object's one material, with its node tree emptied for this batch's tree."""
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _math(
    tree: bpy.types.NodeTree, name: str, operation: str, b: float | None = None
) -> bpy.types.Node:
    """A Math node ``operation`` whose second input is ``b`` (unlinked when None)."""
    node = _node(tree, "ShaderNodeMath", name)
    node.operation = operation
    if b is not None:
        node.inputs[1].default_value = b
    return node


def _emit(tree: bpy.types.NodeTree, socket: bpy.types.NodeSocket) -> None:
    """Link ``socket`` into an Emission's Color, and the Emission into the material output."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = 1.0
    tree.links.new(socket, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def _backfacing_tree(scene: bpy.types.Scene) -> None:
    """Build the colour tree of the module docstring on the scene's plane material."""
    tree = _empty_tree(scene)
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    geometry = _node(tree, "ShaderNodeNewGeometry", "geometry")
    scale = _math(tree, "gradient_scale", "MULTIPLY", GRADIENT_SCALE)
    offset = _math(tree, "gradient_offset", "ADD", GRADIENT_OFFSET)
    weight = _math(tree, "backfacing_weight", "MULTIPLY", BACKFACING_WEIGHT)
    total = _math(tree, "colour", "ADD")
    tree.links.new(coords.outputs["Generated"], scale.inputs[0])
    tree.links.new(scale.outputs["Value"], offset.inputs[0])
    tree.links.new(geometry.outputs["Backfacing"], weight.inputs[0])
    tree.links.new(offset.outputs["Value"], total.inputs[0])
    tree.links.new(weight.outputs["Value"], total.inputs[1])
    _emit(tree, total.outputs["Value"])


def _reverse_plane_winding(scene: bpy.types.Scene) -> bpy.types.Scene:
    """Reverses the winding of the plane's faces, so the camera sees the plane's back.

    The plane's normal flips from (0, 0, 1) to (0, 0, -1); the camera on the +z side then sees a
    back face, dot(Ng, wi) < 0, so Cycles sets SD_BACKFACING (kernel/geom/shader_data.h:116-121).
    The mesh is flat and the object's transform is unchanged.
    """
    mesh = scene.objects["GoldenPlane"].data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return scene


def backfacing_front_scene() -> bpy.types.Scene:
    """Geometry Backfacing driving the colour of the plane seen from its front: in [0.25, 0.5]."""
    scene = _batch_18().layer_weight_facing_scene()
    _backfacing_tree(scene)
    return scene


def backfacing_back_scene() -> bpy.types.Scene:
    """Geometry Backfacing driving the colour of the plane seen from its back: in [0.5, 0.75]."""
    scene = _batch_18().layer_weight_facing_scene()
    _reverse_plane_winding(scene)
    _backfacing_tree(scene)
    return scene
