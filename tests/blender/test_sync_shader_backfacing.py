# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Geometry node's Backfacing output is provided (V1X-BACKFACE, SPEC section 6, "Back faces").

Backfacing compiles to NODE_LIGHT_PATH (GeometryNode.compile-SVMCompiler.inc), whose path type reads
SD_BACKFACING, which shader_data.h sets on a triangle back face. The output therefore has no
UNPROVIDED_OUTPUTS entry: its link exports, and no warning is recorded. The shape of the exported
graph (the Geometry node, then the Emission, then the output) follows test_sync_shader_batch_15.py.
"""

from __future__ import annotations

import bpy
from painterly.sync.shader.export import export_graph, unprovided_output_messages
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import UNPROVIDED_OUTPUTS


def _material(name: str) -> bpy.types.Material:
    """A fresh material with its nodes emptied, removing an earlier one of the same name."""
    for datablock in list(bpy.data.materials):
        if datablock.name == name:
            bpy.data.materials.remove(datablock)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes.clear()
    return material


def test_backfacing_has_no_unprovided_entry() -> None:
    """The output is provided: UNPROVIDED_OUTPUTS names no Geometry Backfacing."""
    assert ("ShaderNodeNewGeometry", "Backfacing") not in UNPROVIDED_OUTPUTS


def test_a_backfacing_link_exports_and_records_no_warning() -> None:
    """Backfacing linked to an Emission's Color exports one link and no unprovided warning."""
    material = _material("backfacing-export")
    try:
        tree = material.node_tree
        geometry = tree.nodes.new("ShaderNodeNewGeometry")
        output = tree.nodes.new("ShaderNodeOutputMaterial")
        emit = tree.nodes.new("ShaderNodeEmission")
        tree.links.new(geometry.outputs["Backfacing"], emit.inputs["Color"])
        tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
        flat = flatten_tree(tree)
        nodes, links = export_graph(flat)
        messages = unprovided_output_messages(flat)
    finally:
        bpy.data.materials.remove(material)
    assert nodes == [("geometry", {}, {}), ("emission", {}, {"Strength": 1.0})]
    assert links == [(0, "Backfacing", 1, "Color"), (1, "Emission", -1, "Surface")]
    assert messages == []
