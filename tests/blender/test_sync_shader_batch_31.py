# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 31 (V1X-NODES batch 31): the Raycast row, its attribute-output warning and the golden
scenes' exports, on bpy 5.2.2.

The row is checked against its vendored node definition (read from ``third_party/`` and never
written) and against Blender's own sockets, the getter against a node with a non-default setting,
a node with a sample attribute item against its export and its warning, and each golden scene of
``tests/blender_it/golden_batch_31_scenes.py`` against its exported lists. Every expected value
is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
import pytest
from painterly.sync import image as sync_image
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import (
    NODE_TABLE,
    RAMP_SAMPLES,
    _raycast_parameters,
    socket_name,
)

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_31_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_PARAMETER = re.compile(r"SOCKET_BOOLEAN\(\s*(\w+)\s*,")
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')

IDNAME = "ShaderNodeRaycast"
# RaycastNode.inc (scene/shader_nodes.cpp:8206-8223): the three inputs and five outputs, in order.
INPUTS = ["Position", "Direction", "Length"]
OUTPUTS = ["Is Hit", "Self Hit", "Hit Distance", "Hit Position", "Hit Normal"]
# bpy 5.2.2 ends the node's inputs and outputs with a virtual socket (the batch's bpy probe), on
# which the editor adds a sample attribute item.
EXTEND = "__extend__"


@pytest.fixture(autouse=True)
def no_sync_cache():
    """Each test starts and ends with no colour-space cache (ADDON-3)."""
    sync_image.end_sync()
    yield
    sync_image.end_sync()


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records what the material sync adds."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.calls.append(("add_shader", nodes, links))
        return 0

    def add_node_material(self, shader: int) -> int:
        self.calls.append(("add_node_material", shader))
        return 0

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.calls.append(("add_material", list(lobes), emission))
        return 0


def _new() -> bpy.types.Node:
    """A fresh Raycast node in a new material's tree."""
    return bpy.data.materials.new("batch 31 raycast").node_tree.nodes.new(IDNAME)


def _raycast_material(name: str, attribute_items: int) -> bpy.types.Material:
    """Output <- Emission, whose Strength is a Raycast's Is Hit.

    With attribute items, the first item's output (bpy 5.2.2's identifier ``Attribute_0``) feeds
    the Emission's Color.
    """
    material = bpy.data.materials.new(name)
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    output.name = "output"
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.name = "emit"
    raycast = tree.nodes.new(IDNAME)
    raycast.name = "raycast"
    for index in range(attribute_items):
        raycast.sample_attribute_items.new("FLOAT", f"attribute {index}")
    tree.links.new(raycast.outputs["Is Hit"], emission.inputs["Strength"])
    if attribute_items:
        tree.links.new(raycast.outputs["Attribute_0"], emission.inputs["Color"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return material


def test_the_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type, sockets and parameter of RaycastNode.inc, exactly."""
    text = (NODE_DEFINE / "RaycastNode.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == "raycast"
    assert SOCKET_IN.findall(text) == INPUTS
    assert SOCKET_OUT.findall(text) == OUTPUTS
    assert SOCKET_PARAMETER.findall(text) == ["only_local"]
    row = NODE_TABLE[IDNAME]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == ("raycast", INPUTS, OUTPUTS)
    assert (row.hidden_inputs, row.cycles_class) == (None, None)


def test_the_blender_sockets_reach_the_row() -> None:
    """Blender's sockets are the row's names in order, then the virtual socket, which has none."""
    node = _new()
    assert [socket.identifier for socket in node.inputs] == [*INPUTS, EXTEND]
    assert [socket.identifier for socket in node.outputs] == [*OUTPUTS, EXTEND]
    assert [socket_name(IDNAME, name, "in") for name in INPUTS] == INPUTS
    assert [socket_name(IDNAME, name, "out") for name in OUTPUTS] == OUTPUTS
    assert socket_name(IDNAME, EXTEND, "in") is None
    assert socket_name(IDNAME, EXTEND, "out") is None


def test_the_only_local_parameter() -> None:
    """Only Local exports as Cycles' ``only_local`` (blender/shader.cpp:1188, ``custom1``)."""
    node = _new()
    assert _raycast_parameters(node) == {"only_local": False}
    node.only_local = True
    assert _raycast_parameters(node) == {"only_local": True}


def test_an_attribute_item_exports_neither_its_name_nor_its_link() -> None:
    """A sample attribute item's string input and its output have no row name.

    bpy 5.2.2 names them ``Value_0`` and ``Attribute_0``. The export drops the input's default and
    the output's link; the fixed sockets export as usual, the unlinked Direction with its default.
    """
    tree = _raycast_material("batch 31 attribute export", attribute_items=1).node_tree
    raycast = tree.nodes["raycast"]
    assert [socket.identifier for socket in raycast.inputs] == [*INPUTS, "Value_0", EXTEND]
    assert [socket.identifier for socket in raycast.outputs] == [*OUTPUTS, "Attribute_0", EXTEND]
    assert export_graph(flatten_tree(tree)) == (
        [
            ("emission", {}, {}),
            (
                "raycast",
                {"only_local": False},
                {"Position": (0.0, 0.0, 0.0), "Direction": (0.0, 0.0, 0.0), "Length": 1.0},
            ),
        ],
        [(1, "Is Hit", 0, "Strength"), (0, "Emission", -1, "Surface")],
    )


def test_a_raycast_with_an_attribute_item_warns_once() -> None:
    """The sync warns once per material, naming the node (export.RAYCAST_ATTRIBUTE_MESSAGE)."""
    material = _raycast_material("raycast attribute material", attribute_items=1)
    scene = RecordingScene()
    stats = SyncStats()
    table = MaterialTable(scene, stats=stats)
    assert table.material_index_of(material) == 0
    assert table.material_index_of(material) == 0
    assert [call[0] for call in scene.calls] == ["add_shader", "add_node_material"]
    assert stats.warnings == [
        "Painterly: the node 'raycast': Raycast attribute outputs are not synced; their links are"
        " dropped; material 'raycast attribute material'"
    ]


def test_a_raycast_without_an_attribute_item_warns_nothing() -> None:
    """The five fixed outputs are synced, so a Raycast with no attribute item warns nothing."""
    material = _raycast_material("raycast plain material", attribute_items=0)
    stats = SyncStats()
    MaterialTable(RecordingScene(), stats=stats).material_index_of(material)
    assert stats.warnings == []


def _load_batch_module():
    """``golden_batch_31_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_31_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _export(tmp_path: Path, name: str) -> tuple[list, list]:
    """The exported (nodes, links) of the golden scene ``name``, after a .blend round trip."""
    scene = getattr(_load_batch_module(), name)()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return export_graph(flatten_tree(target.materials[0].node_tree))


def _without_ramp(nodes: list) -> list:
    """The nodes with the Color Ramp's parameters checked and replaced by its two end stops.

    The ramp's 257 samples are N5's (``test_sync_shader_batch_05.py``); here only its stops matter.
    """
    out = []
    for node_type, parameters, inputs in nodes:
        if node_type == "rgb_ramp":
            assert parameters["interpolate"] is True
            assert len(parameters["ramp"]) == RAMP_SAMPLES
            assert parameters["ramp_alpha"] == (1.0,) * RAMP_SAMPLES
            parameters = {"ends": (parameters["ramp"][0], parameters["ramp"][-1])}
        out.append((node_type, parameters, inputs))
    return out


# The Raycast and the Combine XYZ that points it down, the first two nodes of both scenes: Position
# unlinked (the shading point), Length 5, Direction linked from (0, 0, -1).
_RAYCAST_DOWN = [
    ("raycast", {"only_local": False}, {"Position": (0.0, 0.0, 0.0), "Length": 5.0}),
    ("combine_xyz", {}, {"X": 0.0, "Y": 0.0, "Z": -1.0}),
]


def test_the_raycast_hit_distance_scene_exports_these_lists(tmp_path: Path) -> None:
    """raycast_hit_distance_scene: 0.5 * Hit Distance into the ramp, Is Hit into the Mix's Fac."""
    nodes, links = _export(tmp_path, "raycast_hit_distance_scene")
    assert (_without_ramp(nodes), links) == (
        [
            *_RAYCAST_DOWN,
            ("math", {"math_type": "multiply", "use_clamp": False}, {"Value2": 0.5}),
            ("rgb_ramp", {"ends": ((0.125, 0.75, 0.875), (0.875, 0.25, 0.125))}, {}),
            ("mix", {"mix_type": "mix", "use_clamp": False}, {"Color1": (0.25, 0.5, 0.75)}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (1, "Vector", 0, "Direction"),
            (0, "Hit Distance", 2, "Value1"),
            (2, "Value", 3, "Fac"),
            (0, "Is Hit", 4, "Fac"),
            (3, "Color", 4, "Color2"),
            (5, "Emission", -1, "Surface"),
            (4, "Color", 5, "Color"),
        ],
    )


def test_the_raycast_is_hit_scene_exports_these_lists(tmp_path: Path) -> None:
    """raycast_is_hit_scene: Is Hit as the Mix's Fac between the two constant colours."""
    nodes, links = _export(tmp_path, "raycast_is_hit_scene")
    assert (nodes, links) == (
        [
            *_RAYCAST_DOWN,
            (
                "mix",
                {"mix_type": "mix", "use_clamp": False},
                {"Color1": (0.25, 0.5, 0.75), "Color2": (0.75, 0.25, 0.5)},
            ),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (1, "Vector", 0, "Direction"),
            (0, "Is Hit", 2, "Fac"),
            (3, "Emission", -1, "Surface"),
            (2, "Color", 3, "Color"),
        ],
    )
