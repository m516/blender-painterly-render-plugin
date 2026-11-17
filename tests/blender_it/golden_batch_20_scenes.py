# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 20: Attribute and UV Map (V1X-N20).

Each builder starts from B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``),
gives the plane two UV maps, replaces the node tree of its one material, and returns the scene.

The UV maps (``docs/tasks/V1X/NODES-batch-20.md``, "Tests"): ``FIRST_UV`` is the first map and stays
the active (editing) one; ``RENDER_UV`` is second and is the active *render* map, which Cycles
reads as ATTR_STD_UV (blender/mesh.cpp:288-300) and the geometry sync passes as ``corner_uvs``. A
sync that took the first or the merely active map renders different colours, so the scenes tell
them apart.
Every UV corner is a dyadic rational, exact in float32.

Every scene feeds the node's output through a POINT Mapping (batch 6's row) that rotates about Y, so
the blue channel varies: a UV has z = 0 and a flat plane's Generated a constant z, so without the
rotation the blue channel would be constant and fail the non-degeneracy check.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The names and per-corner coordinates of the two UV maps, in the order of golden_scenes.PLANE's
# corners. Each triangle corner of the mesh takes its vertex's coordinate.
FIRST_UV = "First"
FIRST_UV_CORNERS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
RENDER_UV = "Render"
RENDER_UV_CORNERS = ((0.25, 0.125), (0.75, 0.125), (0.75, 0.875), (0.25, 0.875))

# The Mapping after the node (POINT: out = R_y(0.5)(v * scale) + location,
# kernel/svm/mapping_util.h:24-25). Derivation of the bound, with v = (a, b, c) in [0, 1]^3 (each
# input below lies there: UV with c = 0, Generated over the plane's texture space) and
# s = 0.5, cos(0.5) < 0.8776, sin(0.5) < 0.4795:
#   x = 0.25 + s (cos a + sin c) <= 0.25 + 0.5 (0.8776 + 0.4795) < 0.94
#   y = 0.25 + s b               <= 0.75
#   z = 0.5 + s (-sin a + cos c) <= 0.5 + 0.5 * 0.8776 < 0.94, and >= 0.5 - 0.5 * 0.4795 > 0.26
# so every component lies in [0, 0.94), and z varies with a. With EMISSION_STRENGTH = 0.5 the
# radiance is below 0.47, inside the band's domain [0, 0.9921875] (B9 rulings).
MAPPING_LOCATION = (0.25, 0.25, 0.5)
MAPPING_ROTATION = (0.0, 0.5, 0.0)
MAPPING_SCALE = (0.5, 0.5, 0.5)

# The Emission's Strength in every scene (batch 6's value and reason: the bound above is then
# halved, well inside the domain).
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


def _add_uv_map(mesh: bpy.types.Mesh, name: str, corners: tuple) -> bpy.types.MeshUVLoopLayer:
    """A UV map on ``mesh`` whose every loop takes the coordinate of its vertex in ``corners``."""
    layer = mesh.uv_layers.new(name=name)
    for loop in mesh.loops:
        layer.data[loop.index].uv = corners[loop.vertex_index]
    return layer


def _plane_tree() -> tuple[bpy.types.Scene, bpy.types.NodeTree]:
    """The reference scene with the two UV maps on its plane and the material's tree emptied."""
    scene = _golden_scenes().build()
    mesh = scene.objects["GoldenPlane"].data
    _add_uv_map(mesh, FIRST_UV, FIRST_UV_CORNERS)
    _add_uv_map(mesh, RENDER_UV, RENDER_UV_CORNERS)
    mesh.uv_layers.active = mesh.uv_layers[FIRST_UV]
    mesh.uv_layers[RENDER_UV].active_render = True
    tree = mesh.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return scene, tree


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _through_mapping(tree: bpy.types.NodeTree, socket: bpy.types.NodeSocket) -> None:
    """``socket`` → Mapping → Emission (Strength EMISSION_STRENGTH) → Material Output."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    mapping = _node(tree, "ShaderNodeMapping", "mapping")
    mapping.inputs["Location"].default_value = MAPPING_LOCATION
    mapping.inputs["Rotation"].default_value = MAPPING_ROTATION
    mapping.inputs["Scale"].default_value = MAPPING_SCALE
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = EMISSION_STRENGTH
    tree.links.new(socket, mapping.inputs["Vector"])
    tree.links.new(mapping.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def uv_map_scene() -> bpy.types.Scene:
    """A UV Map node with no map named (the active render map, ATTR_STD_UV) drives the Mapping."""
    scene, tree = _plane_tree()
    uv_map = _node(tree, "ShaderNodeUVMap", "uv_map")
    _through_mapping(tree, uv_map.outputs["UV"])
    return scene


def _attribute(tree: bpy.types.NodeTree, name: str) -> bpy.types.Node:
    """A GEOMETRY Attribute node of ``name``."""
    attribute = _node(tree, "ShaderNodeAttribute", "attribute")
    attribute.attribute_type = "GEOMETRY"
    attribute.attribute_name = name
    return attribute


def attribute_uv_scene() -> bpy.types.Scene:
    """An Attribute node of ``"uv"`` (ATTR_STD_UV by its standard name): its Vector drives the
    Mapping."""
    scene, tree = _plane_tree()
    _through_mapping(tree, _attribute(tree, "uv").outputs["Vector"])
    return scene


def attribute_generated_scene() -> bpy.types.Scene:
    """An Attribute node of ``"generated"`` (ATTR_STD_GENERATED): its Color drives the Mapping."""
    scene, tree = _plane_tree()
    _through_mapping(tree, _attribute(tree, "generated").outputs["Color"])
    return scene


def attribute_fac_scene() -> bpy.types.Scene:
    """An Attribute node of ``"uv"``: its Fac (the float2's x, kernel/svm/attribute.h:101-118)
    drives the Mapping, whose output is a float3 that varies in all three channels."""
    scene, tree = _plane_tree()
    _through_mapping(tree, _attribute(tree, "uv").outputs["Fac"])
    return scene


# V1X-ATTRS (card step 5): the named maps, the named colour layers and a point float. A colour
# corner is one dyadic rational per channel (exact in float32), and the Emission's Strength is 1.0
# (the default), so the plane seen directly has radiance equal to the interpolated colour, below
# 0.875.
# Those scenes need no Mapping: the colours' own variation in every channel is the non-degeneracy.
#
# The corners of golden_scenes.PLANE, in order, for each colour layer and for the point float.
BASE_COLOURS = (
    (0.25, 0.5, 0.75, 1.0),
    (0.75, 0.25, 0.5, 1.0),
    (0.5, 0.75, 0.25, 1.0),
    (0.125, 0.375, 0.625, 1.0),
)
PAINT_COLOURS = (
    (0.875, 0.0, 0.125, 1.0),
    (0.0, 0.625, 0.25, 1.0),
    (0.5, 0.125, 0.875, 1.0),
    (0.375, 0.75, 0.0, 1.0),
)
BASE_LAYER = "Base"
PAINT_LAYER = "Paint"
POINT_FLOAT = "weight"
POINT_FLOAT_VALUES = (0.125, 0.375, 0.625, 0.875)


def _emission_to_output(tree: bpy.types.NodeTree, socket: bpy.types.NodeSocket) -> None:
    """``socket`` → Emission (Strength 1.0, the default) → Material Output, seen directly."""
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(socket, emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])


def _colour_layer(mesh: bpy.types.Mesh, name: str, colours: tuple) -> bpy.types.Attribute:
    """A float colour layer on ``mesh``'s corners, whose every loop takes its vertex's colour."""
    layer = mesh.color_attributes.new(name=name, type="FLOAT_COLOR", domain="CORNER")
    for loop in mesh.loops:
        layer.data[loop.index].color = colours[loop.vertex_index]
    return layer


def _vertex_color(tree: bpy.types.NodeTree, layer_name: str) -> bpy.types.Node:
    """A Color Attribute node reading the colour layer ``layer_name`` ("" is the default)."""
    node = _node(tree, "ShaderNodeVertexColor", "vertex_color")
    node.layer_name = layer_name
    return node


def uv_map_named_scene() -> bpy.types.Scene:
    """A UV Map node naming the first map (not the active render map) drives the Mapping."""
    scene, tree = _plane_tree()
    uv_map = _node(tree, "ShaderNodeUVMap", "uv_map")
    uv_map.uv_map = FIRST_UV
    _through_mapping(tree, uv_map.outputs["UV"])
    return scene


# A GEOMETRY Attribute naming a UV map reads that map (V1X-ATTRS: Cycles exports a UV map for any
# attribute request of its name, mesh.cpp attr_create_uv_map), as a UV Map node does.
def attribute_named_uv_scene() -> bpy.types.Scene:
    """An Attribute node of the first map's name (GEOMETRY): its Vector drives the Mapping."""
    scene, tree = _plane_tree()
    _through_mapping(tree, _attribute(tree, FIRST_UV).outputs["Vector"])
    return scene


# A request that names the render map (RENDER_UV, the second map) is exported as a named entry too:
# Cycles stores the render map under its own name (mesh.cpp, attr_create_uv_map:
# attributes.add(uv_std, uv_name) when active_render). The corner_uvs entry stays as it is, so the
# render map reads the same values through either path.
def uv_map_render_named_scene() -> bpy.types.Scene:
    """A UV Map node naming the render map (the second map, active_render) drives the Mapping."""
    scene, tree = _plane_tree()
    uv_map = _node(tree, "ShaderNodeUVMap", "uv_map")
    uv_map.uv_map = RENDER_UV
    _through_mapping(tree, uv_map.outputs["UV"])
    return scene


def attribute_render_named_scene() -> bpy.types.Scene:
    """A GEOMETRY Attribute node naming the render map: its Vector drives the Mapping."""
    scene, tree = _plane_tree()
    _through_mapping(tree, _attribute(tree, RENDER_UV).outputs["Vector"])
    return scene


def vertex_color_scene() -> bpy.types.Scene:
    """A Color Attribute node of the default layer ("", the std vertex_color) into Emission."""
    scene, tree = _plane_tree()
    mesh = scene.objects["GoldenPlane"].data
    _colour_layer(mesh, BASE_LAYER, BASE_COLOURS)
    mesh.color_attributes.active_color_index = mesh.color_attributes.find(BASE_LAYER)
    _emission_to_output(tree, _vertex_color(tree, "").outputs["Color"])
    return scene


def vertex_color_named_scene() -> bpy.types.Scene:
    """A Color Attribute node naming the second layer: the default layer is the other one, so the
    node reads the named layer and not the active default."""
    scene, tree = _plane_tree()
    mesh = scene.objects["GoldenPlane"].data
    _colour_layer(mesh, BASE_LAYER, BASE_COLOURS)
    _colour_layer(mesh, PAINT_LAYER, PAINT_COLOURS)
    mesh.color_attributes.active_color_index = mesh.color_attributes.find(BASE_LAYER)
    _emission_to_output(tree, _vertex_color(tree, PAINT_LAYER).outputs["Color"])
    return scene


def attribute_point_float_scene() -> bpy.types.Scene:
    """A point-domain float attribute, read by an Attribute node's Fac into Emission (grey)."""
    scene, tree = _plane_tree()
    mesh = scene.objects["GoldenPlane"].data
    attribute = mesh.attributes.new(name=POINT_FLOAT, type="FLOAT", domain="POINT")
    for vertex, value in zip(mesh.vertices, POINT_FLOAT_VALUES, strict=True):
        attribute.data[vertex.index].value = value
    _emission_to_output(tree, _attribute(tree, POINT_FLOAT).outputs["Fac"])
    return scene
