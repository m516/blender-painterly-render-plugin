# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 26 (V1X-NODES 26): Geometry's True Normal, Pointiness and
Random Per Island.

The scene is B9's ``build(constant=...)`` (the opaque grey plane, so every pixel has alpha 1) with a
smooth UV sphere above it. The sphere's material is Output <- Emission <- Color Ramp, the ramp's
Fac being Map Range of Separate XYZ's Z of Geometry's True Normal (from [-1, 1] to [0, 1]). True
Normal is the geometric normal of each triangle, so the sphere shows its facets, while its Normal
output would be smooth: the scene separates the two (a Normal scene would not).

The ramp's colours are RAMP_LOW and RAMP_HIGH, both in [0.125, 0.875] (batch 21's rule), so each
radiance is at most 0.875 < DOMAIN_MAX, and the plane's constant grey is 0.5.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers the builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from types import ModuleType

import bmesh
import bpy

# The plane's grey, a constant Emission Color: 0.5 in every channel.
PLANE_GREY = 0.5
# The ramp colours (batch 21's ramp): each channel lies in [0.125, 0.875].
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
# The sphere: its radius and its centre above the plane (LOCATION's z is 0.5 in golden_scenes).
SPHERE_RADIUS = 0.6
SPHERE_LIFT = 0.6
SPHERE_SEGMENTS = 12
SPHERE_RINGS = 8


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sphere_mesh() -> bpy.types.Mesh:
    """A UV sphere of SPHERE_RADIUS, centred on the origin, with every face smooth."""
    vertices: list[tuple[float, float, float]] = [(0.0, 0.0, SPHERE_RADIUS)]
    for ring in range(1, SPHERE_RINGS):
        polar = math.pi * ring / SPHERE_RINGS
        for segment in range(SPHERE_SEGMENTS):
            azimuth = 2.0 * math.pi * segment / SPHERE_SEGMENTS
            vertices.append(
                (
                    SPHERE_RADIUS * math.sin(polar) * math.cos(azimuth),
                    SPHERE_RADIUS * math.sin(polar) * math.sin(azimuth),
                    SPHERE_RADIUS * math.cos(polar),
                )
            )
    vertices.append((0.0, 0.0, -SPHERE_RADIUS))
    south = len(vertices) - 1
    triangles: list[tuple[int, int, int]] = []
    for segment in range(SPHERE_SEGMENTS):
        nxt = (segment + 1) % SPHERE_SEGMENTS
        triangles.append((0, 1 + segment, 1 + nxt))
    for ring in range(SPHERE_RINGS - 2):
        top = 1 + ring * SPHERE_SEGMENTS
        bottom = top + SPHERE_SEGMENTS
        for segment in range(SPHERE_SEGMENTS):
            nxt = (segment + 1) % SPHERE_SEGMENTS
            a, b = top + segment, top + nxt
            c, d = bottom + segment, bottom + nxt
            triangles.append((a, c, d))
            triangles.append((a, d, b))
    last = 1 + (SPHERE_RINGS - 2) * SPHERE_SEGMENTS
    for segment in range(SPHERE_SEGMENTS):
        nxt = (segment + 1) % SPHERE_SEGMENTS
        triangles.append((last + segment, south, last + nxt))
    mesh = bpy.data.meshes.new("GoldenSphere")
    mesh.from_pydata(vertices, [], triangles)
    mesh.update()
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    return mesh


def _ramp_material() -> bpy.types.Material:
    """Output <- Emission <- Color Ramp(Map Range(Separate XYZ.Z of True Normal))."""
    material = bpy.data.materials.new("GoldenSphereMaterial")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)

    def node(idname: str, name: str) -> bpy.types.Node:
        created = tree.nodes.new(idname)
        created.name = name
        return created

    geometry = node("ShaderNodeNewGeometry", "geometry")
    separate = node("ShaderNodeSeparateXYZ", "separate")
    map_range = node("ShaderNodeMapRange", "map_range")
    map_range.inputs["From Min"].default_value = -1.0
    map_range.inputs["From Max"].default_value = 1.0
    map_range.inputs["To Min"].default_value = 0.0
    map_range.inputs["To Max"].default_value = 1.0
    map_range.clamp = True
    ramp = node("ShaderNodeValToRGB", "ramp")
    elements = ramp.color_ramp.elements
    elements[0].position = 0.0
    elements[0].color = (*RAMP_LOW, 1.0)
    elements[1].position = 1.0
    elements[1].color = (*RAMP_HIGH, 1.0)
    emit = node("ShaderNodeEmission", "emit")
    output = node("ShaderNodeOutputMaterial", "output")
    tree.links.new(geometry.outputs["True Normal"], separate.inputs["Vector"])
    tree.links.new(separate.outputs["Z"], map_range.inputs["Value"])
    tree.links.new(map_range.outputs["Result"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return material


def true_normal_sphere_scene() -> bpy.types.Scene:
    """The grey plane of ``build(constant=PLANE_GREY)`` with the True Normal sphere above it."""
    scene = _golden_scenes().build(constant=PLANE_GREY)
    plane = scene.objects["GoldenPlane"]
    location = tuple(plane.location)
    sphere = bpy.data.objects.new("GoldenSphere", _sphere_mesh())
    sphere.location = (location[0], location[1], location[2] + SPHERE_LIFT)
    sphere.data.materials.append(_ramp_material())
    scene.collection.objects.link(sphere)
    return scene


# Pointiness: a low-poly UV sphere, subdivided twice (each pass cuts every edge once), so its
# vertices carry varied pointiness. Its segments and rings are fewer than SPHERE_SEGMENTS/RINGS.
POINTINESS_SEGMENTS = 6
POINTINESS_RINGS = 4
POINTINESS_SUBDIVISIONS = 2


def _pointiness_mesh() -> bpy.types.Mesh:
    """A low-poly UV sphere of SPHERE_RADIUS, subdivided POINTINESS_SUBDIVISIONS times, smooth."""
    vertices: list[tuple[float, float, float]] = [(0.0, 0.0, SPHERE_RADIUS)]
    for ring in range(1, POINTINESS_RINGS):
        polar = math.pi * ring / POINTINESS_RINGS
        for segment in range(POINTINESS_SEGMENTS):
            azimuth = 2.0 * math.pi * segment / POINTINESS_SEGMENTS
            vertices.append(
                (
                    SPHERE_RADIUS * math.sin(polar) * math.cos(azimuth),
                    SPHERE_RADIUS * math.sin(polar) * math.sin(azimuth),
                    SPHERE_RADIUS * math.cos(polar),
                )
            )
    vertices.append((0.0, 0.0, -SPHERE_RADIUS))
    south = len(vertices) - 1
    triangles: list[tuple[int, int, int]] = []
    for segment in range(POINTINESS_SEGMENTS):
        nxt = (segment + 1) % POINTINESS_SEGMENTS
        triangles.append((0, 1 + segment, 1 + nxt))
    for ring in range(POINTINESS_RINGS - 2):
        top = 1 + ring * POINTINESS_SEGMENTS
        bottom = top + POINTINESS_SEGMENTS
        for segment in range(POINTINESS_SEGMENTS):
            nxt = (segment + 1) % POINTINESS_SEGMENTS
            a, b = top + segment, top + nxt
            c, d = bottom + segment, bottom + nxt
            triangles.append((a, c, d))
            triangles.append((a, d, b))
    last = 1 + (POINTINESS_RINGS - 2) * POINTINESS_SEGMENTS
    for segment in range(POINTINESS_SEGMENTS):
        nxt = (segment + 1) % POINTINESS_SEGMENTS
        triangles.append((last + segment, south, last + nxt))
    mesh = bpy.data.meshes.new("GoldenPointinessSphere")
    mesh.from_pydata(vertices, [], triangles)
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    for _ in range(POINTINESS_SUBDIVISIONS):
        bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=1)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    return mesh


def _ramp_from_output(output_name: str, material_name: str, socket: str) -> bpy.types.Material:
    """Output <- Emission <- Color Ramp(Map Range(Geometry's ``socket``)), as _ramp_material does.

    The Geometry output feeds a Map Range from [0, 1] to [0, 1] (clamped), whose result drives the
    ramp's Fac; ``socket`` is the Geometry output's name, ``output_name`` the node name of the
    output in the tree (only for readability in the material).
    """
    material = bpy.data.materials.new(material_name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)

    def node(idname: str, name: str) -> bpy.types.Node:
        created = tree.nodes.new(idname)
        created.name = name
        return created

    geometry = node("ShaderNodeNewGeometry", "geometry")
    map_range = node("ShaderNodeMapRange", "map_range")
    map_range.inputs["From Min"].default_value = 0.0
    map_range.inputs["From Max"].default_value = 1.0
    map_range.inputs["To Min"].default_value = 0.0
    map_range.inputs["To Max"].default_value = 1.0
    map_range.clamp = True
    ramp = node("ShaderNodeValToRGB", "ramp")
    elements = ramp.color_ramp.elements
    elements[0].position = 0.0
    elements[0].color = (*RAMP_LOW, 1.0)
    elements[1].position = 1.0
    elements[1].color = (*RAMP_HIGH, 1.0)
    emit = node("ShaderNodeEmission", "emit")
    output = node("ShaderNodeOutputMaterial", output_name)
    tree.links.new(geometry.outputs[socket], map_range.inputs["Value"])
    tree.links.new(map_range.outputs["Result"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return material


def pointiness_bumpy_scene() -> bpy.types.Scene:
    """The grey plane of ``build(constant=PLANE_GREY)`` with the subdivided sphere above it.

    The sphere's ramp is Pointiness (Geometry's output), so the image shows the per-vertex value
    interpolated across each triangle.
    """
    scene = _golden_scenes().build(constant=PLANE_GREY)
    plane = scene.objects["GoldenPlane"]
    location = tuple(plane.location)
    sphere = bpy.data.objects.new("GoldenPointinessSphere", _pointiness_mesh())
    sphere.location = (location[0], location[1], location[2] + SPHERE_LIFT)
    sphere.data.materials.append(
        _ramp_from_output("output", "GoldenPointinessMaterial", "Pointiness")
    )
    scene.collection.objects.link(sphere)
    return scene


# Random Per Island: three disconnected quads (one island each), side by side above the plane. Each
# quad is one island, so its Random Per Island value is one hash of that island, and the three
# values differ.
QUAD_SIDE = 0.4
QUAD_SPACING = 0.5


def _three_quads_mesh() -> bpy.types.Mesh:
    """Three disconnected flat quads in the plane z = 0, centred on x = -, 0 and + QUAD_SPACING."""
    half = QUAD_SIDE / 2.0
    vertices: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int, int]] = []
    for index in (-1, 0, 1):
        cx = index * QUAD_SPACING
        base = len(vertices)
        vertices.extend(
            [
                (cx - half, -half, 0.0),
                (cx + half, -half, 0.0),
                (cx + half, half, 0.0),
                (cx - half, half, 0.0),
            ]
        )
        faces.append((base, base + 1, base + 2, base + 3))
    mesh = bpy.data.meshes.new("GoldenQuads")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    return mesh


def random_per_island_scene() -> bpy.types.Scene:
    """The grey plane of ``build(constant=PLANE_GREY)`` with three quads above it.

    The quads' ramp is Random Per Island (Geometry's face output), so each quad takes its own
    colour.
    """
    scene = _golden_scenes().build(constant=PLANE_GREY)
    plane = scene.objects["GoldenPlane"]
    location = tuple(plane.location)
    quads = bpy.data.objects.new("GoldenQuads", _three_quads_mesh())
    quads.location = (location[0], location[1], location[2] + SPHERE_LIFT)
    quads.data.materials.append(
        _ramp_from_output("output", "GoldenIslandMaterial", "Random Per Island")
    )
    scene.collection.objects.link(quads)
    return scene
