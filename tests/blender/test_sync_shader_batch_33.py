# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 33 (V1X-NODES, Ray Portal BSDF): the row, and the export of a portal, on bpy 5.2.2.

The row is checked against its vendored node definition (``RayPortalBsdfNode``, read from
``third_party/`` and never written), and the export of a portal against literals printed by the
batch's export probe (NODES-batch-33-ray-portal.md, "Results"). Every expected value is a literal
compared with equality; no tolerance appears.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE

REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')


def _material_tree(name: str):
    """A new material with an empty node tree and one Cycles output node."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    return material, tree, output


def test_the_row_is_the_vendored_definition() -> None:
    """RayPortalBsdfNode (scene/shader_nodes.cpp:2957-2970): the linkable inputs Color, Position and
    Direction (SurfaceMixWeight is SVM_INTERNAL), no parameter, and the closure BSDF."""
    row = NODE_TABLE["ShaderNodeBsdfRayPortal"]
    assert (row.cycles_type, row.inputs, row.outputs) == (
        "ray_portal_bsdf",
        ("Color", "Position", "Direction"),
        ("BSDF",),
    )
    assert row.parameters is None
    text = (NODE_DEFINE / "RayPortalBsdfNode.inc").read_text(encoding="utf-8")
    names = SOCKET_IN.findall(text)
    assert names == ["Color", "SurfaceMixWeight", "Position", "Direction"]


def test_a_portal_exports_its_closure_with_colour_and_direction() -> None:
    """Ray Portal -> Surface, Color (0.5, 0.25, 1.0) and Direction (1, 0, 0), Position unlinked: one
    ray_portal_bsdf with those two values and the hit point's default Position, one link."""
    _, tree, output = _material_tree("portal_only")
    portal = tree.nodes.new("ShaderNodeBsdfRayPortal")
    portal.inputs["Color"].default_value = (0.5, 0.25, 1.0, 1.0)
    portal.inputs["Direction"].default_value = (1.0, 0.0, 0.0)
    tree.links.new(portal.outputs["BSDF"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes == [
        (
            "ray_portal_bsdf",
            {},
            {"Color": (0.5, 0.25, 1.0), "Position": (0.0, 0.0, 0.0), "Direction": (1.0, 0.0, 0.0)},
        )
    ]
    assert links == [(0, "BSDF", -1, "Surface")]


def test_a_portal_with_a_zero_direction_exports_zero() -> None:
    """A zero Direction (the default) is exported as zero: the core takes -wi for it (the SVM's
    bsdf_ray_portal_setup), so the export keeps the socket value and nothing else."""
    _, tree, output = _material_tree("portal_zero")
    portal = tree.nodes.new("ShaderNodeBsdfRayPortal")
    tree.links.new(portal.outputs["BSDF"], output.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes[0][0] == "ray_portal_bsdf"
    assert nodes[0][2]["Direction"] == (0.0, 0.0, 0.0)
    assert links == [(0, "BSDF", -1, "Surface")]
