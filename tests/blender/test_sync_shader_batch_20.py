# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 20 (V1X-N20): the Attribute and UV Map rows, their warnings and golden exports.

The rows are checked against their vendored node definitions (read from ``third_party/`` and
never written), the Attribute node's ``attribute_type`` against bpy's own enum, each golden scene of
``tests/blender_it/golden_batch_20_scenes.py`` against its exported lists, and each lookup the
geometry sync does not provide against its warning (``docs/tasks/V1X/NODES-batch-20.md``). The
probe quoted in the commit message measured bpy 5.2.2: ``attribute_type`` items ``['GEOMETRY',
'OBJECT', 'INSTANCER', 'VIEW_LAYER']``, default ``GEOMETRY`` and name ``''``; Attribute has no
inputs and the outputs ``['Color', 'Vector', 'Fac', 'Alpha']``; UV Map has ``uv_map`` ``''``,
``from_instancer`` False, no inputs and the output ``['UV']``. Every expected value is a literal
compared with exact equality.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import _painterly
import bpy
import pytest
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable
from painterly.sync.shader.export import export_graph, unsynced_attribute_messages
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import ATTRIBUTE_TYPE_PREFIXES, NODE_TABLE

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_20_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_STRING = re.compile(r"SOCKET_STRING\(\s*(\w+)\s*,")
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')

# The Mapping node every golden scene feeds (golden_batch_20_scenes.py's constants, as exported).
MAPPING = (
    "mapping",
    {"mapping_type": "point"},
    {"Location": (0.25, 0.25, 0.5), "Rotation": (0.0, 0.5, 0.0), "Scale": (0.5, 0.5, 0.5)},
)
EMISSION = ("emission", {}, {"Strength": 0.5})


def _load_batch_module():
    """``golden_batch_20_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_20_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reloaded_tree(tmp_path: Path, builder) -> bpy.types.NodeTree:
    """Build a golden scene, write its material to ``tmp_path``, load it back, return its tree."""
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0].node_tree


def _material(name: str) -> bpy.types.Material:
    """An empty node material."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    for node in list(material.node_tree.nodes):
        material.node_tree.nodes.remove(node)
    return material


def _emitting(material: bpy.types.Material, idname: str, output: str) -> bpy.types.Node:
    """A node of ``idname`` named ``"reader"`` whose ``output`` is the Emission's Color."""
    tree = material.node_tree
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    reader = tree.nodes.new(idname)
    reader.name = "reader"
    tree.links.new(reader.outputs[output], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return reader


def test_the_attribute_row_is_the_vendored_node_definition() -> None:
    """AttributeNode.inc: type ``attribute``, string ``attribute``, no input, four outputs."""
    text = (NODE_DEFINE / "AttributeNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "attribute"
    assert SOCKET_IN.findall(text) == []
    assert SOCKET_STRING.findall(text) == ["attribute"]
    assert SOCKET_OUT.findall(text) == ["Color", "Vector", "Fac", "Alpha"]
    row = NODE_TABLE["ShaderNodeAttribute"]
    assert (row.cycles_type, row.inputs, row.outputs, row.hidden_inputs) == (
        "attribute",
        (),
        ("Color", "Vector", "Fac", "Alpha"),
        None,
    )


def test_the_uv_map_row_is_the_vendored_node_definition() -> None:
    """UVMapNode.inc: type ``uvmap``, the string member ``attribute``, the input ``from dupli``."""
    text = (NODE_DEFINE / "UVMapNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "uvmap"
    assert SOCKET_IN.findall(text) == ["from dupli"]
    assert SOCKET_STRING.findall(text) == ["attribute"]
    assert SOCKET_OUT.findall(text) == ["UV"]
    row = NODE_TABLE["ShaderNodeUVMap"]
    assert (row.cycles_type, row.inputs, row.outputs) == ("uvmap", ("from dupli",), ("UV",))


def test_every_attribute_type_has_cycles_prefix() -> None:
    """The four RNA items map to shader.cpp:127-143's prefixes, and nothing else is in the map."""
    material = _material("attribute types")
    node = material.node_tree.nodes.new("ShaderNodeAttribute")
    items = [item.identifier for item in node.bl_rna.properties["attribute_type"].enum_items]
    assert items == ["GEOMETRY", "OBJECT", "INSTANCER", "VIEW_LAYER"]
    assert set(ATTRIBUTE_TYPE_PREFIXES) == set(items)
    node.attribute_name = "Col"
    expected = {
        "GEOMETRY": "Col",
        "OBJECT": "\x01object:Col",
        "INSTANCER": "\x01instancer:Col",
        "VIEW_LAYER": "\x01layer:Col",
    }
    for item, name in expected.items():
        node.attribute_type = item
        assert NODE_TABLE["ShaderNodeAttribute"].parameters(node) == {"attribute": name}


@pytest.mark.parametrize(
    ("uv_map", "from_instancer", "expected"),
    [
        ("", False, ({"attribute": ""}, {"from dupli": False})),
        ("First", False, ({"attribute": "First"}, {"from dupli": False})),
        ("", True, ({"attribute": ""}, {"from dupli": True})),
    ],
)
def test_the_uv_map_exports_its_name_and_from_instancer(
    uv_map: str, from_instancer: bool, expected: tuple
) -> None:
    """``uv_map`` is the parameter ``attribute``; ``from_instancer`` the default ``from dupli``."""
    material = _material(f"uv map {uv_map} {from_instancer}")
    reader = _emitting(material, "ShaderNodeUVMap", "UV")
    reader.uv_map = uv_map
    reader.from_instancer = from_instancer
    assert export_graph(flatten_tree(material.node_tree)) == (
        [("emission", {}, {"Strength": 1.0}), ("uvmap", *expected)],
        [(1, "UV", 0, "Color"), (0, "Emission", -1, "Surface")],
    )


def test_the_uv_map_scene_exports_these_lists(tmp_path: Path) -> None:
    """uv_map_scene: an unnamed UV Map through the Mapping into the Emission's Color."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().uv_map_scene)
    assert export_graph(flatten_tree(tree)) == (
        [("uvmap", {"attribute": ""}, {"from dupli": False}), MAPPING, EMISSION],
        [(0, "UV", 1, "Vector"), (1, "Vector", 2, "Color"), (2, "Emission", -1, "Surface")],
    )


@pytest.mark.parametrize(
    ("builder", "name", "output"),
    [
        ("attribute_uv_scene", "uv", "Vector"),
        ("attribute_generated_scene", "generated", "Color"),
        ("attribute_fac_scene", "uv", "Fac"),
    ],
)
def test_the_attribute_scenes_export_these_lists(
    tmp_path: Path, builder: str, name: str, output: str
) -> None:
    """Each Attribute scene: the named GEOMETRY attribute's output through the Mapping."""
    tree = _reloaded_tree(tmp_path, getattr(_load_batch_module(), builder))
    assert export_graph(flatten_tree(tree)) == (
        [("attribute", {"attribute": name}, {}), MAPPING, EMISSION],
        [(0, output, 1, "Vector"), (1, "Vector", 2, "Color"), (2, "Emission", -1, "Surface")],
    )


def test_the_golden_plane_has_the_render_uv_map_second() -> None:
    """The scenes' fixture: two UV maps, the first active, the second the active render map."""
    scene = _load_batch_module().uv_map_scene()
    layers = scene.objects["GoldenPlane"].data.uv_layers
    assert [layer.name for layer in layers] == ["First", "Render"]
    assert layers.active.name == "First"
    assert [layer.active_render for layer in layers] == [False, True]


@pytest.mark.parametrize(
    ("attribute_type", "name"),
    [("GEOMETRY", "generated"), ("GEOMETRY", "uv")],
)
def test_a_synced_attribute_does_not_warn(attribute_type: str, name: str) -> None:
    """The two standard names whose data the geometry sync passes give no warning."""
    material = _material(f"synced {name}")
    reader = _emitting(material, "ShaderNodeAttribute", "Color")
    reader.attribute_type = attribute_type
    reader.attribute_name = name
    assert unsynced_attribute_messages(flatten_tree(material.node_tree)) == []


def test_an_unnamed_uv_map_does_not_warn() -> None:
    """The UV Map node with no name reads the active render map, which the sync passes."""
    material = _material("unnamed uv map")
    _emitting(material, "ShaderNodeUVMap", "UV")
    assert unsynced_attribute_messages(flatten_tree(material.node_tree)) == []


@pytest.mark.parametrize(
    ("attribute_type", "name", "cycles_name"),
    [
        ("OBJECT", "color", "\x01object:color"),
        ("INSTANCER", "color", "\x01instancer:color"),
        ("VIEW_LAYER", "color", "\x01layer:color"),
    ],
)
def test_an_unprovided_attribute_warns_with_its_cycles_name(
    attribute_type: str, name: str, cycles_name: str
) -> None:
    """Object, instancer and view-layer lookups are not synced: each warns once, with its name."""
    material = _material(f"unsynced {attribute_type} {name}")
    reader = _emitting(material, "ShaderNodeAttribute", "Fac")
    reader.attribute_type = attribute_type
    reader.attribute_name = name
    assert unsynced_attribute_messages(flatten_tree(material.node_tree)) == [
        f"Painterly: the node 'reader' reads the attribute {cycles_name!r}, which the geometry "
        "sync does not pass (only GEOMETRY attributes and UV maps are synced); it reads zero"
    ]


@pytest.mark.parametrize("name", ["Col", "UVMap", "generated", "uv"])
def test_a_geometry_attribute_is_provided_and_does_not_warn(name: str) -> None:
    """A GEOMETRY attribute is exported by name (V1X-MESHATTR), so its lookup is provided."""
    material = _material(f"geometry attribute {name}")
    reader = _emitting(material, "ShaderNodeAttribute", "Fac")
    reader.attribute_type = "GEOMETRY"
    reader.attribute_name = name
    assert unsynced_attribute_messages(flatten_tree(material.node_tree)) == []


def test_a_named_uv_map_does_not_warn() -> None:
    """A named UV map is exported by name (V1X-MESHATTR, A20-1): no warning."""
    material = _material("named uv map")
    _emitting(material, "ShaderNodeUVMap", "UV").uv_map = "Render"
    assert unsynced_attribute_messages(flatten_tree(material.node_tree)) == []


def test_an_unlinked_attribute_does_not_warn() -> None:
    """An Attribute node with no linked output is not compiled by Cycles, so it does not warn."""
    material = _material("unlinked attribute")
    material.node_tree.nodes.new("ShaderNodeOutputMaterial")
    material.node_tree.nodes.new("ShaderNodeAttribute").attribute_name = "Col"
    assert unsynced_attribute_messages(flatten_tree(material.node_tree)) == []


def test_the_material_sync_records_the_unsynced_warning_and_compiles() -> None:
    """The material table adds the shader to a real core scene and records the warning once."""
    material = _material("material sync attribute")
    reader = _emitting(material, "ShaderNodeAttribute", "Color")
    reader.attribute_type = "OBJECT"
    reader.attribute_name = "Col"
    _emitting(material, "ShaderNodeUVMap", "UV").name = "uv reader"
    stats = SyncStats()
    table = MaterialTable(_painterly.Scene(), stats=stats)
    table.material_index_of(material)
    table.material_index_of(material)
    assert stats.warnings == [
        "Painterly: the node 'reader' reads the attribute '\\x01object:Col', which the geometry "
        "sync does not pass (only GEOMETRY attributes and UV maps are synced); it reads zero; "
        "material 'material sync attribute'"
    ]


def test_the_vertex_color_row_is_the_vendored_node_definition() -> None:
    """VertexColorNode.inc (V1X-ATTRS): type ``vertex_color``, the string ``layer_name``, no input,
    the outputs Color and Alpha."""
    text = (NODE_DEFINE / "VertexColorNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "vertex_color"
    assert SOCKET_IN.findall(text) == []
    assert SOCKET_STRING.findall(text) == ["layer_name"]
    assert SOCKET_OUT.findall(text) == ["Color", "Alpha"]
    row = NODE_TABLE["ShaderNodeVertexColor"]
    assert (row.cycles_type, row.inputs, row.outputs, row.hidden_inputs) == (
        "vertex_color",
        (),
        ("Color", "Alpha"),
        None,
    )


@pytest.mark.parametrize("layer_name", ["", "Paint"])
def test_the_vertex_color_exports_its_layer_name(layer_name: str) -> None:
    """``layer_name`` is the parameter ``layer_name``; empty is the default colour attribute."""
    material = _material(f"vertex colour {layer_name!r}")
    reader = _emitting(material, "ShaderNodeVertexColor", "Color")
    reader.layer_name = layer_name
    assert export_graph(flatten_tree(material.node_tree)) == (
        [("emission", {}, {"Strength": 1.0}), ("vertex_color", {"layer_name": layer_name}, {})],
        [(1, "Color", 0, "Color"), (0, "Emission", -1, "Surface")],
    )
