# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""V1X-SHEENTOON's three BSDF rows (Sheen, Toon, Translucent) on bpy 5.2.2.

The rows are checked against their vendored node definitions (read from ``third_party/`` and never
written), the two enum properties against the NodeEnum names of the definitions, the socket names
against Blender's own sockets, and the export of one node of each kind against literals. Every
expected value is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, enum_name, socket_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

# One declaration per match, with one level of nested calls (make_float3(...), zero_float3()).
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'(\w+)_enum\.insert\("([a-z0-9_]+)"')

# The three rows: Blender idname, vendored definition, Cycles type name, and the enum property (if
# any) with the definition's enum member.
ROWS = (
    ("ShaderNodeBsdfSheen", "SheenBsdfNode", "sheen_bsdf", ("distribution", "distribution")),
    ("ShaderNodeBsdfToon", "ToonBsdfNode", "toon_bsdf", ("component", "component")),
    ("ShaderNodeBsdfTranslucent", "TranslucentBsdfNode", "translucent_bsdf", None),
)


def _definition(name: str) -> tuple[str, list[str], list[str]]:
    """A vendored node definition: (Cycles type, linkable inputs, outputs).

    The linkable inputs drop the ``SVM_INTERNAL`` sockets (``SocketType::SVM_INTERNAL``).
    """
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    inputs = [socket for socket, rest in SOCKET_IN.findall(text) if "SVM_INTERNAL" not in rest]
    return NODE_TYPE.search(text).group(1), inputs, SOCKET_OUT.findall(text)


def _enum_names(definition: str, member: str) -> list[str]:
    """The NodeEnum names that a definition inserts for one enum member."""
    text = (NODE_DEFINE / f"{definition}.inc").read_text()
    return [name for prefix, name in ENUM_INSERT.findall(text) if prefix == member]


def _node(idname: str) -> bpy.types.Node:
    """A node of ``idname`` in a new material's node tree, as export.py receives it."""
    return bpy.data.materials.new(f"v1x sheentoon {idname}").node_tree.nodes.new(idname)


def test_the_three_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type, the linkable inputs and the output of its definition."""
    expected_inputs = {
        "ShaderNodeBsdfSheen": ["Color", "Normal", "Roughness"],
        "ShaderNodeBsdfToon": ["Color", "Normal", "Size", "Smooth"],
        "ShaderNodeBsdfTranslucent": ["Color", "Normal"],
    }
    for idname, definition, cycles, _ in ROWS:
        kind, inputs, outputs = _definition(definition)
        row = NODE_TABLE[idname]
        assert kind == cycles
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)
        assert list(row.inputs) == expected_inputs[idname]
        assert list(row.outputs) == ["BSDF"]


def test_the_enum_identifiers_are_cycles_node_enum_names() -> None:
    """Each identifier of the two enums maps, through the row's getter, onto the definition.

    Sheen's distribution has two entries (ashikhmin, microfiber) and Toon's component two (diffuse,
    glossy). Each identifier is set on the node and read back through the row's ``parameters``.
    """
    total = 0
    for idname, _, _, enum in ROWS:
        if enum is None:
            assert NODE_TABLE[idname].parameters is None
            continue
        prop, member = enum
        definition = next(d for i, d, _, _ in ROWS if i == idname)
        names = sorted(_enum_names(definition, member))
        node = _node(idname)
        getter = NODE_TABLE[idname].parameters
        assert getter is not None
        mapped = []
        for item in node.bl_rna.properties[prop].enum_items:
            setattr(node, prop, item.identifier)
            mapped.append(getter(node)[prop])
            assert enum_name(item.identifier) == getter(node)[prop]
        assert sorted(mapped) == names
        total += len(mapped)
    assert total == 4


def test_the_sockets_are_blenders_and_weight_is_unnamed() -> None:
    """Every row input is a Blender socket of its node; Blender's ``Weight`` has no row name."""
    for idname, _, _, _ in ROWS:
        node = _node(idname)
        for socket in NODE_TABLE[idname].inputs:
            assert socket_name(idname, socket, "in") == socket
            assert socket in node.inputs
        assert socket_name(idname, "BSDF", "out") == "BSDF"
        weight = next(s for s in node.inputs if s.identifier == "Weight")
        assert weight.is_unavailable
        assert socket_name(idname, "Weight", "in") is None


def _surface_export(name: str, idname: str, setup) -> tuple[list, list]:
    """Export a material whose one node of ``idname`` feeds the Surface, after ``setup(node)``."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    node = tree.nodes.new(idname)
    setup(node)
    tree.links.new(node.outputs["BSDF"], output.inputs["Surface"])
    return export_graph(flatten_tree(tree))


def test_the_three_nodes_export_their_parameters_and_inputs() -> None:
    """One node of each kind, linked to the Surface, exports its enum and its input values.

    Toon is glossy with Size 0.25 and Smooth 0.5; Sheen is Ashikhmin with Roughness 0.25;
    Translucent
    has its Color set. The exported lists are literals.
    """

    def toon(node) -> None:
        node.component = "GLOSSY"
        node.inputs["Size"].default_value = 0.25
        node.inputs["Smooth"].default_value = 0.5

    def sheen(node) -> None:
        node.distribution = "ASHIKHMIN"
        node.inputs["Roughness"].default_value = 0.25

    def translucent(node) -> None:
        node.inputs["Color"].default_value = (0.5, 0.25, 0.125, 1.0)

    nodes, links = _surface_export("v1x toon export", "ShaderNodeBsdfToon", toon)
    assert nodes[0][0] == "toon_bsdf"
    assert nodes[0][1] == {"component": "glossy"}
    assert nodes[0][2]["Size"] == 0.25
    assert nodes[0][2]["Smooth"] == 0.5
    assert links[-1] == (0, "BSDF", -1, "Surface")

    nodes, links = _surface_export("v1x sheen export", "ShaderNodeBsdfSheen", sheen)
    assert nodes[0][0] == "sheen_bsdf"
    assert nodes[0][1] == {"distribution": "ashikhmin"}
    assert nodes[0][2]["Roughness"] == 0.25
    assert links[-1] == (0, "BSDF", -1, "Surface")

    nodes, links = _surface_export(
        "v1x translucent export", "ShaderNodeBsdfTranslucent", translucent
    )
    assert nodes[0][0] == "translucent_bsdf"
    assert nodes[0][1] == {}
    assert nodes[0][2]["Color"] == (0.5, 0.25, 0.125)
    assert links[-1] == (0, "BSDF", -1, "Surface")
