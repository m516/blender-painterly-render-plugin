# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 33 (V1X-NODES, Ray Portal BSDF): a portal plane whose restart
meets an emitter behind it.

Each builder starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``) and adds a second object: a wall of constant emission, at x = WALL_X, that the
restart from the plane meets. The plane's material is Output <- Ray Portal, whose Color is a Color
Ramp of Generated's x (the ramp of golden_batch_21), whose Position is unlinked (the hit point, as
Cycles takes it) and whose Direction is (1, 0, 0). So each pixel's radiance is its ramp colour times
the wall's emission, the constant WALL_EMISSION = 0.5, with emission_gain 1: at most
0.875 * 0.5 = 0.4375 < DOMAIN_MAX = 0.9921875, and non-constant over the image, as the golden rule
requires.

``ray_portal`` is the scene in Painterly's default bounce mode (smallpaint), where a restart counts
against max_depth, so its knobs raise max_depth to 2 (golden_scenes.SCENE_KNOB_OVERRIDES).
``ray_portal_cycles`` is bounce = cycles, where the restart is a transparent vertex and the knobs
keep max_depth 1.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp of the portal's Color: two stops, each channel at most RAMP_MAX = 0.875 and
# differing between the stops (golden_batch_21's values).
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
# The wall's emission, a constant grey: the radiance is ramp colour * WALL_EMISSION <= 0.4375.
WALL_EMISSION = 0.5
# The wall lies at x = WALL_X, in world units, over the ranges WALL_Y and WALL_Z. The plane (at
# golden_scenes.LOCATION) spans x in [-0.7, 1.3] and y in [-1.7, 0.3], all inside the wall's
# y range and z range, so every restart meets the wall. The camera is an orthographic one looking
# down -Z, which sees the wall edge-on, so the wall is invisible to it.
WALL_X = 2.0
WALL_Y = (-2.5, 1.5)
WALL_Z = (-1.0, 2.0)


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _wall(scene: bpy.types.Scene) -> None:
    """The emitter wall: a quad in the plane x = WALL_X, of a constant grey Emission."""
    vertices = [
        (WALL_X, WALL_Y[0], WALL_Z[0]),
        (WALL_X, WALL_Y[1], WALL_Z[0]),
        (WALL_X, WALL_Y[1], WALL_Z[1]),
        (WALL_X, WALL_Y[0], WALL_Z[1]),
    ]
    mesh = bpy.data.meshes.new("GoldenWall")
    mesh.from_pydata(vertices, [], ((0, 1, 2), (0, 2, 3)))
    mesh.update()
    material = bpy.data.materials.new("GoldenWallMaterial")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Color"].default_value = (WALL_EMISSION, WALL_EMISSION, WALL_EMISSION, 1.0)
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    obj = bpy.data.objects.new("GoldenWall", mesh)
    obj.data.materials.append(material)
    scene.collection.objects.link(obj)


def _portal_scene() -> bpy.types.Scene:
    """The golden scene: the plane is a Ray Portal of a ramp colour; the wall emits behind it."""
    scene = _golden_scenes().build()
    plane = scene.objects["GoldenPlane"]
    tree = plane.data.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    portal = _node(tree, "ShaderNodeBsdfRayPortal", "portal")
    portal.inputs["Direction"].default_value = (1.0, 0.0, 0.0)
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    ramp = _node(tree, "ShaderNodeValToRGB", "ramp")
    elements = ramp.color_ramp.elements
    elements[0].position = 0.0
    elements[0].color = (*RAMP_LOW, 1.0)
    elements[1].position = 1.0
    elements[1].color = (*RAMP_HIGH, 1.0)
    tree.links.new(coords.outputs["Generated"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], portal.inputs["Color"])
    tree.links.new(portal.outputs["BSDF"], output.inputs["Surface"])
    _wall(scene)
    return scene


def ray_portal_scene() -> bpy.types.Scene:
    """The portal scene in Painterly's default bounce mode (smallpaint, max_depth 2 in knobs)."""
    return _portal_scene()


def ray_portal_cycles_scene() -> bpy.types.Scene:
    """The portal scene for bounce = cycles (a transparent restart; max_depth 1)."""
    return _portal_scene()
