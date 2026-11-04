# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 11 (N11): the six BSDF rows of the node table on bpy 5.2.2.

The six rows are checked against their vendored node definitions (read from ``third_party/`` and
never written), the Glossy row against Blender's own ``bl_idname``, the four distribution enums
against the NodeEnum names of the definitions, and the ``Weight`` socket that no row names. Every
expected value is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
from painterly.sync.shader.node_table import NODE_TABLE, enum_name, socket_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

# One declaration per match: the arguments run to the closing parenthesis, with one level of
# nested calls (make_float3(...), zero_float3()). A `[^;]*` tail would swallow the next
# declaration, because the Principled's Base Color line has no semicolon of its own.
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
# `distribution_enum.insert("ggx", ...)` and `subsurface_method_enum.insert("burley", ...)`.
ENUM_INSERT = re.compile(r'(\w+)_enum\.insert\("([a-z0-9_]+)"')

# The six rows of this batch: Blender idname, vendored definition, Cycles type name.
ROWS = (
    ("ShaderNodeBsdfPrincipled", "PrincipledBsdfNode", "principled_bsdf"),
    ("ShaderNodeBsdfDiffuse", "DiffuseBsdfNode", "diffuse_bsdf"),
    ("ShaderNodeBsdfAnisotropic", "GlossyBsdfNode", "glossy_bsdf"),
    ("ShaderNodeBsdfGlass", "GlassBsdfNode", "glass_bsdf"),
    ("ShaderNodeBsdfRefraction", "RefractionBsdfNode", "refraction_bsdf"),
    ("ShaderNodeBsdfTransparent", "TransparentBsdfNode", "transparent_bsdf"),
)
# The seven nodes of the batch: the six rows and Emission, B8's row (B8-node-table-export.md:400).
BATCH_IDNAMES = tuple(idname for idname, _, _ in ROWS) + ("ShaderNodeEmission",)
# The enum properties of the four nodes that have one, with the definition's enum they read.
ENUM_PROPERTIES = (
    ("ShaderNodeBsdfPrincipled", "distribution", "distribution"),
    ("ShaderNodeBsdfPrincipled", "subsurface_method", "subsurface_method"),
    ("ShaderNodeBsdfAnisotropic", "distribution", "distribution"),
    ("ShaderNodeBsdfGlass", "distribution", "distribution"),
    ("ShaderNodeBsdfRefraction", "distribution", "distribution"),
)


def _definition(name: str) -> tuple[str, list[str], list[str]]:
    """A vendored node definition: (Cycles type, linkable inputs, outputs).

    The inputs drop the ``SVM_INTERNAL`` sockets, which the compiler sets and no caller does
    (``SocketType::SVM_INTERNAL``), so they are not linkable and not in a row.
    """
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    declared = SOCKET_IN.findall(text)
    inputs = [socket for socket, rest in declared if "SVM_INTERNAL" not in rest]
    return NODE_TYPE.search(text).group(1), inputs, SOCKET_OUT.findall(text)


def _enum_inserts(definition: str) -> dict[str, list[str]]:
    """The NodeEnum names each enum of a definition inserts, keyed by the enum's member name."""
    inserts: dict[str, list[str]] = {}
    for member, name in ENUM_INSERT.findall((NODE_DEFINE / f"{definition}.inc").read_text()):
        inserts.setdefault(member, []).append(name)
    return inserts


def _node(idname: str) -> bpy.types.Node:
    """A node of ``idname`` in a new material's node tree, as export.py receives it."""
    return bpy.data.materials.new(f"batch 11 {idname}").node_tree.nodes.new(idname)


def test_the_six_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type, the linkable inputs and the outputs of its definition."""
    for idname, definition, cycles in ROWS:
        kind, inputs, outputs = _definition(definition)
        row = NODE_TABLE[idname]
        assert kind == cycles
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)
    # The input counts: 31 for Principled, then 6, 6, 4, 3 and 1 for the other five rows.
    assert len(NODE_TABLE["ShaderNodeBsdfPrincipled"].inputs) == 31
    assert len(NODE_TABLE["ShaderNodeBsdfAnisotropic"].inputs) == 6
    assert len(NODE_TABLE["ShaderNodeBsdfGlass"].inputs) == 6
    assert len(NODE_TABLE["ShaderNodeBsdfRefraction"].inputs) == 4
    assert len(NODE_TABLE["ShaderNodeBsdfDiffuse"].inputs) == 3
    assert len(NODE_TABLE["ShaderNodeBsdfTransparent"].inputs) == 1


def test_the_glossy_row_is_keyed_by_the_blender_idname() -> None:
    """Blender's Glossy node is ShaderNodeBsdfAnisotropic (step 1 probe); the row is keyed by it."""
    assert _node("ShaderNodeBsdfGlossy").bl_idname == "ShaderNodeBsdfAnisotropic"
    assert NODE_TABLE["ShaderNodeBsdfAnisotropic"].cycles_type == "glossy_bsdf"
    assert "ShaderNodeBsdfGlossy" not in NODE_TABLE


def test_the_four_distribution_enums_are_cycles_node_enum_names() -> None:
    """Every identifier of each BSDF enum maps, through the row's getter, onto its definition.

    Fifteen entries in all: Principled's distribution (2) and subsurface method (4), Glossy's (4),
    Glass's (3) and Refraction's (2). Each identifier is set on the node and read back through the
    row's ``parameters`` getter, so the wiring is checked as well as the names.
    """
    total = 0
    for idname, prop, member in ENUM_PROPERTIES:
        definition = {
            "ShaderNodeBsdfPrincipled": "PrincipledBsdfNode",
            "ShaderNodeBsdfAnisotropic": "GlossyBsdfNode",
            "ShaderNodeBsdfGlass": "GlassBsdfNode",
            "ShaderNodeBsdfRefraction": "RefractionBsdfNode",
        }[idname]
        names = _enum_inserts(definition)[member]
        node = _node(idname)
        getter = NODE_TABLE[idname].parameters
        assert getter is not None
        mapped = []
        for item in node.bl_rna.properties[prop].enum_items:
            setattr(node, prop, item.identifier)
            mapped.append(getter(node)[prop])
        assert sorted(mapped) == sorted(names)
        assert enum_name(node.bl_rna.properties[prop].enum_items[0].identifier) in names
        total += len(mapped)
    assert total == 15


def test_every_bsdf_row_omits_the_weight_socket() -> None:
    """Each of the seven nodes has an unavailable ``Weight`` input that no row names (B8 rule 4)."""
    for idname in BATCH_IDNAMES:
        node = _node(idname)
        weight = next(socket for socket in node.inputs if socket.identifier == "Weight")
        assert weight.is_unavailable
        assert socket_name(idname, "Weight", "in") is None
        assert "Weight" not in NODE_TABLE[idname].inputs
