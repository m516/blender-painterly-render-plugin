# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 31 (V1X-NODES batch 31): Raycast.

Each builder starts from B9's ``build()`` (the plane GoldenPlane at golden_scenes.LOCATION, so at
z = 0.5, the orthographic camera looking down -Z over x in [-0.7, 1.3] and y in [-1.7, 0.3], and
the film of ``golden_scenes``), replaces the node tree of the plane's material with its own, and
adds RaycastGround, a planar quad below GoldenPlane that the camera never sees (GoldenPlane covers
the image). A Raycast at each shading point of GoldenPlane casts straight down (its Direction is
a Combine XYZ of (0, 0, -1); unlinked, Direction would be the normal N, +Z) with Length
RAYCAST_LENGTH.

RaycastGround's z is -0.5 + 0.5 y (every corner of GROUND_CORNERS satisfies it, so both triangles
lie in that plane), so Hit Distance = 0.5 - z = 1 - 0.5 y lies in [0.85, 1.85] over the image,
below the Length. Its right edge is at x = GROUND_RIGHT = 0.55 = -0.7 + 40 * 2 / 64, a pixel
boundary of the 64-pixel image (golden_scenes.WORLD_UNITS_PER_PIXEL), so columns 0-39 hit, 40-63
miss, and no pixel centre is within half a pixel of the edge.

Cycles' radiance stays in the band's domain [0, DOMAIN_MAX = 0.9921875] (B9 rulings, "The band's
domain"): every colour below is at most 0.875 in each channel and the Emission strength is 1.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp of the hit-distance scene: two stops at 0 and 1, linear, each channel at most
# 0.875 and differing between the stops (golden_batch_21_scenes.py's ramp).
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
# The Emission strength of every scene: a colour of at most 0.875 times 1 stays below DOMAIN_MAX.
STRENGTH = 1.0
# The card's Length (NODES-batch-31-raycast.md, "Goldens"): longer than every hit distance.
RAYCAST_LENGTH = 5.0
# The ramp's Fac is DISTANCE_SCALE * Hit Distance, in [0.425, 0.925]: inside [0, 1], so the ramp
# never clamps it. Dyadic, so Blender's float32 socket holds it exactly.
DISTANCE_SCALE = 0.5
# The colours where the ray misses and, in the Is Hit scene, where it hits. Dyadic, at most 0.875.
MISS_COLOUR = (0.25, 0.5, 0.75)
HIT_COLOUR = (0.75, 0.25, 0.5)
# RaycastGround's corners in world space (the object stays at the origin): x from -1 to
# GROUND_RIGHT, y from -2 to 0.5, z = -0.5 + 0.5 y. It reaches past the image on three sides.
GROUND_RIGHT = 0.55
GROUND_CORNERS = (
    (-1.0, -2.0, -1.5),
    (GROUND_RIGHT, -2.0, -1.5),
    (GROUND_RIGHT, 0.5, -0.25),
    (-1.0, 0.5, -0.25),
)
GROUND_TRIANGLES = ((0, 1, 2), (0, 2, 3))
# GoldenPlane's own triangulation. Its two-triangle quad has a diagonal (local (-1, -1) to (1, 1))
# whose edge passes through all 64 pixel centres of that diagonal (x - y = 1 in world space,
# measured 2026-11-17). A ray cast from such a centre starts on that shared edge, and Cycles'
# Raycast reports a hit at t = 0 there (Is Hit 1, Hit Distance 0), so the reference is not the
# ray the scene asks for.
# The fan keeps the four corners and adds one centre vertex off the pixel grid, so no triangle edge
# passes through a pixel centre (the nearest is 4.1e-4 world units away). Generated's bounds are the
# corners' bounds, so the texture space is unchanged.
PLANE_FAN_CENTRE = (-0.3863, -0.3093)
PLANE_FAN_TRIANGLES = ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4))


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plane_fan(mesh: bpy.types.Mesh) -> None:
    """Re-triangulate ``mesh`` (the GoldenPlane quad) as PLANE_FAN_TRIANGLES.

    The material slots are kept, because clear_geometry leaves the mesh's materials in place.
    """
    corners = [tuple(float(c) for c in corner) for corner in _golden_scenes().PLANE]
    centre = (*PLANE_FAN_CENTRE, 0.0)
    mesh.clear_geometry()
    mesh.from_pydata([*corners, centre], [], PLANE_FAN_TRIANGLES)
    mesh.update()


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene's plane material, with its node tree emptied for this batch's tree."""
    scene = _golden_scenes().build()
    plane = scene.objects["GoldenPlane"]
    _plane_fan(plane.data)
    material = plane.data.materials[0]
    tree = material.node_tree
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


def _emit(tree: bpy.types.NodeTree, strength: float) -> bpy.types.Node:
    """An Emission of ``strength`` into the material output's Surface."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = strength
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return emit


def _ground(scene: bpy.types.Scene) -> None:
    """RaycastGround: GROUND_CORNERS as a mesh object at the origin, with no material."""
    mesh = bpy.data.meshes.new("RaycastGround")
    mesh.from_pydata(GROUND_CORNERS, [], GROUND_TRIANGLES)
    mesh.update()
    obj = bpy.data.objects.new("RaycastGround", mesh)
    scene.collection.objects.link(obj)


def _raycast_down(tree: bpy.types.NodeTree) -> bpy.types.Node:
    """A Raycast of Length RAYCAST_LENGTH whose Direction is a Combine XYZ of (0, 0, -1)."""
    raycast = _node(tree, "ShaderNodeRaycast", "raycast")
    raycast.inputs["Length"].default_value = RAYCAST_LENGTH
    down = _node(tree, "ShaderNodeCombineXYZ", "down")
    down.inputs["Z"].default_value = -1.0
    tree.links.new(down.outputs["Vector"], raycast.inputs["Direction"])
    return raycast


def raycast_hit_distance_scene() -> bpy.types.Scene:
    """The ramp of DISTANCE_SCALE * Hit Distance where the ray hits, MISS_COLOUR where it misses.

    Hit Distance through a ramp, and Is Hit as the factor of a Mix (Legacy) between MISS_COLOUR
    (Color1) and the ramp colour (Color2): the card's raycast_hit_distance.
    """
    scene, tree = _plane_tree()
    _ground(scene)
    raycast = _raycast_down(tree)
    scale = _node(tree, "ShaderNodeMath", "scale")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = DISTANCE_SCALE
    tree.links.new(raycast.outputs["Hit Distance"], scale.inputs[0])
    colour = _ramp(tree, scale.outputs["Value"])
    mix = _node(tree, "ShaderNodeMixRGB", "mix")
    mix.inputs["Color1"].default_value = (*MISS_COLOUR, 1.0)
    tree.links.new(raycast.outputs["Is Hit"], mix.inputs["Fac"])
    tree.links.new(colour, mix.inputs["Color2"])
    emit = _emit(tree, STRENGTH)
    tree.links.new(mix.outputs["Color"], emit.inputs["Color"])
    return scene


def raycast_is_hit_scene() -> bpy.types.Scene:
    """HIT_COLOUR where the ray hits RaycastGround and MISS_COLOUR where it misses.

    Is Hit alone, as the factor of a Mix (Legacy) between two constant colours: an image of two
    flat regions, whose only dependence on the ray is hit or miss.
    """
    scene, tree = _plane_tree()
    _ground(scene)
    raycast = _raycast_down(tree)
    mix = _node(tree, "ShaderNodeMixRGB", "mix")
    mix.inputs["Color1"].default_value = (*MISS_COLOUR, 1.0)
    mix.inputs["Color2"].default_value = (*HIT_COLOUR, 1.0)
    tree.links.new(raycast.outputs["Is Hit"], mix.inputs["Fac"])
    emit = _emit(tree, STRENGTH)
    tree.links.new(mix.outputs["Color"], emit.inputs["Color"])
    return scene
