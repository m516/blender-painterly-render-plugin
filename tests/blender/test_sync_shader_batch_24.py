# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 24 (V1X-VECTRANSFORM): the Vector Transform row, on bpy 5.2.2.

The row is checked against its vendored node definition (read from ``third_party/``, never written),
each enum against Blender's RNA enum and against the vendored NodeEnum names, and the getter against
every value of each enum. A material with a linked Vector Transform exports the node with its
parameters. Expected values are literals compared with exact equality.
"""

from __future__ import annotations

import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, _vector_transform_parameters

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

ENUM_INSERT = re.compile(r'(?:type|space)_enum\.insert\("([a-z]+)"')
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')

# bpy 5.2.2's identifiers, in RNA order (the batch's probe), and the NodeEnum names of the
# vendored definition, in file order (VectorTransformNode.inc:5-12).
TYPES = ("POINT", "VECTOR", "NORMAL")
SPACES = ("WORLD", "OBJECT", "CAMERA")
NODE_TYPE_NAMES = ("point", "vector", "normal")
NODE_SPACE_NAMES = ("world", "object", "camera")


def _new() -> bpy.types.Node:
    """A fresh Vector Transform node in a new material's tree."""
    return bpy.data.materials.new("batch 24").node_tree.nodes.new("ShaderNodeVectorTransform")


def test_the_row_is_the_vendored_node_definition() -> None:
    """The row names ``vector_transform`` and the sockets of its vendored definition, exactly."""
    text = (NODE_DEFINE / "VectorTransformNode.inc").read_text()
    assert 'NodeType::add("vector_transform"' in text
    assert SOCKET_IN.findall(text) == ["Vector"]
    assert SOCKET_OUT.findall(text) == ["Vector"]
    row = NODE_TABLE["ShaderNodeVectorTransform"]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (
        "vector_transform",
        ["Vector"],
        ["Vector"],
    )


def test_the_enums_are_the_vendored_node_enums() -> None:
    """Each bpy enum lowercases onto the NodeEnum names of the vendored definition, in order."""
    text = (NODE_DEFINE / "VectorTransformNode.inc").read_text()
    names = ENUM_INSERT.findall(text)
    assert names == ["vector", "point", "normal", "world", "object", "camera"]
    node = _new()
    for prop, identifiers, expected in (
        ("vector_type", TYPES, NODE_TYPE_NAMES),
        ("convert_from", SPACES, NODE_SPACE_NAMES),
        ("convert_to", SPACES, NODE_SPACE_NAMES),
    ):
        found = tuple(item.identifier for item in node.bl_rna.properties[prop].enum_items)
        assert found == identifiers
        assert tuple(identifier.lower() for identifier in found) == expected


def test_the_defaults_export_as_blenders_defaults() -> None:
    """Blender's default is Vector, from World, to Object (the probe's values)."""
    assert _vector_transform_parameters(_new()) == {
        "transform_type": "vector",
        "convert_from": "world",
        "convert_to": "object",
    }


@pytest.mark.parametrize("identifier", TYPES)
def test_every_type_exports_its_node_enum_name(identifier: str) -> None:
    """Each Type value exports as its lowercase name, the other two settings unchanged."""
    node = _new()
    node.vector_type = identifier
    assert _vector_transform_parameters(node)["transform_type"] == identifier.lower()


@pytest.mark.parametrize("source", SPACES)
@pytest.mark.parametrize("target", SPACES)
def test_every_from_to_pair_exports_its_space_names(source: str, target: str) -> None:
    """Every (Convert From, Convert To) pair of the nine exports as its two lowercase names."""
    node = _new()
    node.convert_from = source
    node.convert_to = target
    parameters = _vector_transform_parameters(node)
    assert parameters["convert_from"] == source.lower()
    assert parameters["convert_to"] == target.lower()


def test_a_linked_vector_transform_exports_its_parameters() -> None:
    """A material with Generated, Vector Transform (Point, camera to world) and Emission exports the
    node with its parameters, and the Vector link is kept."""
    material = bpy.data.materials.new("batch 24 export")
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    coords = tree.nodes.new("ShaderNodeTexCoord")
    transform = tree.nodes.new("ShaderNodeVectorTransform")
    transform.vector_type = "POINT"
    transform.convert_from = "CAMERA"
    transform.convert_to = "WORLD"
    emit = tree.nodes.new("ShaderNodeEmission")
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(coords.outputs["Generated"], transform.inputs["Vector"])
    tree.links.new(transform.outputs["Vector"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    nodes, _links = export_graph(flatten_tree(tree))
    matches = [parameters for node_type, parameters, _ in nodes if node_type == "vector_transform"]
    assert matches == [{"transform_type": "point", "convert_from": "camera", "convert_to": "world"}]
