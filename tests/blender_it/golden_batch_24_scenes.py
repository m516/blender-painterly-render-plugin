# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 24 (V1X-VECTRANSFORM): Vector Transform.

Each builder starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``), replaces the node tree of that scene's one material with its own tree, turns
the plane object a quarter turn about z (the square maps onto itself, so the plane still covers the
image), and returns the scene. Each scene drives Vector Transform's Vector input by Generated, and
its output reaches the colour through Separate XYZ, MULTIPLY_ADD by 1/2 with offset 1/2, and a
Color Ramp (N5's row) of that value: the ramp clamps Fac to [0, 1], so the colour lies in
[RAMP_LOW, RAMP_HIGH], whatever the transform does, and every channel varies.

The Emission strength is 1, so Cycles' radiance is at most RAMP_MAX = 0.875 < DOMAIN_MAX
(B9 rulings, "The band's domain"). Generated is in [0, 1]^3 on the plane, so the three scenes differ
only in the transform they apply.

The scenes need `bpy` and run inside Blender only. `golden_scenes.py` registers each builder lazily
by path (`_batch_builder`).
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp of every scene: two stops at 0 and 1, the same colours as batch 21's ramp.
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
# The Emission strength: the ramp colour is at most 0.875 < DOMAIN_MAX = 0.9921875.
STRENGTH = 1.0
# The plane's quarter turn about z (radians). The plane is the square [-1, 1]^2, which a quarter
# turn maps onto itself, so the orthographic camera still sees only the plane.
PLANE_TURN = math.pi / 2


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
    """The reference scene with the plane turned a quarter turn, and its node tree emptied."""
    scene = _golden_scenes().build()
    plane = scene.objects["GoldenPlane"]
    plane.rotation_euler = (0.0, 0.0, PLANE_TURN)
    tree = plane.data.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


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


def _transform_scene(transform_type: str, convert_from: str, convert_to: str) -> bpy.types.Scene:
    """Generated through Vector Transform (``transform_type``, from ``convert_from`` to
    ``convert_to``), its X component mapped to [0, 1] and used as the ramp's Fac."""
    scene, tree = _plane_tree()
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    transform = _node(tree, "ShaderNodeVectorTransform", "transform")
    transform.vector_type = transform_type
    transform.convert_from = convert_from
    transform.convert_to = convert_to
    tree.links.new(coords.outputs["Generated"], transform.inputs["Vector"])
    split = _node(tree, "ShaderNodeSeparateXYZ", "split")
    tree.links.new(transform.outputs["Vector"], split.inputs["Vector"])
    # X * 1/2 + 1/2: the component of a unit vector lies in [-1, 1], and the ramp clamps Fac.
    scale = _node(tree, "ShaderNodeMath", "scale")
    scale.operation = "MULTIPLY_ADD"
    scale.inputs[1].default_value = 0.5
    scale.inputs[2].default_value = 0.5
    tree.links.new(split.outputs["X"], scale.inputs[0])
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = STRENGTH
    tree.links.new(_ramp(tree, scale.outputs["Value"]), emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def point_world_to_object_scene() -> bpy.types.Scene:
    """Point, from world to object, of Generated."""
    return _transform_scene("POINT", "WORLD", "OBJECT")


def vector_camera_to_world_scene() -> bpy.types.Scene:
    """Vector, from camera to world, of Generated."""
    return _transform_scene("VECTOR", "CAMERA", "WORLD")


def normal_object_to_camera_scene() -> bpy.types.Scene:
    """Normal, from object to camera, of Generated."""
    return _transform_scene("NORMAL", "OBJECT", "CAMERA")
