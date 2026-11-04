# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 6 (N6): the row of Mapping and the two golden scenes' exports on bpy 5.2.2.

The Mapping row is checked against its vendored node definition (read from ``third_party/`` and
never written), the mapping type against Blender's own ``vector_type`` enum, and each of the two
golden scenes of ``tests/blender_it/golden_batch_06_scenes.py`` against its exported lists. Every
expected value is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, _mapping_parameters, enum_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_06_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
TYPE_ENUM = re.compile(r'type_enum\.insert\("([a-z0-9_]+)"')


def _load_batch_module():
    """``golden_batch_06_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_06_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reloaded_tree(tmp_path: Path, builder) -> bpy.types.NodeTree:
    """Build a golden scene, write its material to ``tmp_path``, load it back and return its tree.

    The round trip makes the expected values a ``.blend``'s (BRIEF.md:233), as B8's export tests do.
    """
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0].node_tree


def test_the_mapping_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type and the sockets of MappingNode.inc (step 2's table).

    The file's ``SOCKET_ENUM(mapping_type, "Type", ...)`` is the parameter, which the regexes of the
    input and output sockets do not match; the getter covers it in the enum test.
    """
    text = (NODE_DEFINE / "MappingNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "mapping"
    assert SOCKET_IN.findall(text) == ["Vector", "Location", "Rotation", "Scale"]
    assert SOCKET_OUT.findall(text) == ["Vector"]
    assert TYPE_ENUM.findall(text) == ["point", "texture", "vector", "normal"]
    row = NODE_TABLE["ShaderNodeMapping"]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (
        "mapping",
        ["Vector", "Location", "Rotation", "Scale"],
        ["Vector"],
    )


def test_the_mapping_type_is_a_cycles_node_enum_name() -> None:
    """Blender's vector_type maps to MappingNode.inc's four NodeEnum names (step 1's probe).

    The four identifiers lowercase onto the four names with no alias; every identifier of the RNA
    enum must map into the definition's names, so a Blender that adds one fails here.
    """
    assert [(value, enum_name(value)) for value in ("POINT", "TEXTURE", "VECTOR", "NORMAL")] == [
        ("POINT", "point"),
        ("TEXTURE", "texture"),
        ("VECTOR", "vector"),
        ("NORMAL", "normal"),
    ]
    text = (NODE_DEFINE / "MappingNode.inc").read_text()
    node = bpy.data.materials.new("enum guard mapping").node_tree.nodes.new("ShaderNodeMapping")
    identifiers = [item.identifier for item in node.bl_rna.properties["vector_type"].enum_items]
    assert identifiers == ["POINT", "TEXTURE", "VECTOR", "NORMAL"]
    assert {enum_name(identifier) for identifier in identifiers} <= set(TYPE_ENUM.findall(text))
    for value in ("POINT", "TEXTURE", "VECTOR", "NORMAL"):
        node.vector_type = value
        assert _mapping_parameters(node) == {"mapping_type": value.lower()}


def test_the_texture_coordinate_scene_exports_these_lists(tmp_path: Path) -> None:
    """texcoord_scene: Generated drives the Emission's Color, at Strength EMISSION_STRENGTH."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().texcoord_scene)
    nodes, links = export_graph(flatten_tree(tree))
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("emission", {}, {"Strength": 0.5}),
        ],
        [(0, "Generated", 1, "Color"), (1, "Emission", -1, "Surface")],
    )


def test_the_mapping_scene_exports_these_lists(tmp_path: Path) -> None:
    """mapping_scene: Object into a POINT Mapping, whose Vector is the Emission's Color.

    Vector is linked, so only Location, Rotation and Scale are exported; each is the scene's value
    (Rotation is at Blender's zero default only in the Cycles default, here (0, 0.5, 0)).
    """
    tree = _reloaded_tree(tmp_path, _load_batch_module().mapping_scene)
    nodes, links = export_graph(flatten_tree(tree))
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            (
                "mapping",
                {"mapping_type": "point"},
                {
                    "Location": (0.5, 0.5, 0.5),
                    "Rotation": (0.0, 0.5, 0.0),
                    "Scale": (0.5, 0.5, 0.5),
                },
            ),
            ("emission", {}, {"Strength": 0.5}),
        ],
        [
            (0, "Object", 1, "Vector"),
            (1, "Vector", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    )
