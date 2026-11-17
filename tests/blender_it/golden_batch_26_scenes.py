# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 26 (V1X-NODES 26): Geometry's True Normal.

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
