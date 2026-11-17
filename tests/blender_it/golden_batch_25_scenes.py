# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scene of node batch 25 (V1X-N25): Wireframe, through a Color Ramp.

The scene starts from B9's ``build()`` (the plane, the orthographic camera and the film of
``golden_scenes``), replaces the plane's mesh with a 4 x 4 grid of quads (eight triangles per row
of cells, so the wireframe has edges across the whole image), and returns the scene. Its one
material is Emission <- Color Ramp <- Wireframe's Fac, with Size WIREFRAME_SIZE and Pixel Size off.
Fac is 0 or 1, so the colour is one of the two ramp stops; both lie in [0.125, 0.875], and the
Emission strength is STRENGTH = 1, so Cycles' radiance is at most 0.875 < DOMAIN_MAX.

Particle Info has no scene: every output is a constant on a mesh, which the golden rule's
non-degeneracy refuses (batches 13-15, ruling 3); it is tested by export and doctest only.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The Color Ramp's two stops at 0 and 1 (linear); each channel is in [0.125, 0.875] and differs
# between the stops, so both colours are distinct in every channel.
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
STRENGTH = 1.0

# The Wireframe's Size. The plane spans [-1, 1]^2 and the image is 64 px across it, so one grid
# line of width 2 * (0.5 * 0.05) = 0.05 spans about 1.6 px.
WIREFRAME_SIZE = 0.05

# Cells per side of the grid that replaces the plane's two triangles. Every grid vertex is a dyadic
# rational (-1 + 2 i / 4), so the vertices are exact in float32.
GRID_CELLS = 4


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _grid_plane(obj: bpy.types.Object) -> None:
    """Replace ``obj``'s mesh with a GRID_CELLS x GRID_CELLS grid over [-1, 1]^2, same material."""
    cells = GRID_CELLS
    verts = [
        (-1.0 + 2.0 * i / cells, -1.0 + 2.0 * j / cells, 0.0)
        for j in range(cells + 1)
        for i in range(cells + 1)
    ]
    faces = []
    for j in range(cells):
        for i in range(cells):
            a = j * (cells + 1) + i
            faces.append((a, a + 1, a + cells + 2))
            faces.append((a, a + cells + 2, a + cells + 1))
    mesh = bpy.data.meshes.new("GoldenGrid")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.materials.append(obj.data.materials[0])
    obj.data = mesh


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def wireframe_size_scene() -> bpy.types.Scene:
    """Wireframe (Size WIREFRAME_SIZE, Pixel Size off) into a Color Ramp's Fac, emitted."""
    scene = _golden_scenes().build()
    obj = scene.objects["GoldenPlane"]
    _grid_plane(obj)
    tree = obj.data.materials[0].node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)

    wire = _node(tree, "ShaderNodeWireframe", "wire")
    wire.inputs["Size"].default_value = WIREFRAME_SIZE
    ramp = _node(tree, "ShaderNodeValToRGB", "ramp")
    elements = ramp.color_ramp.elements
    elements[0].position = 0.0
    elements[0].color = (*RAMP_LOW, 1.0)
    elements[1].position = 1.0
    elements[1].color = (*RAMP_HIGH, 1.0)
    tree.links.new(wire.outputs["Fac"], ramp.inputs["Fac"])

    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = STRENGTH
    tree.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene
