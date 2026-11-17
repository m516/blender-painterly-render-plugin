# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 18 (V1X-N18): Fresnel, Layer Weight, Object Info and Camera Data on bpy 5.2.2.

Each row is checked against its vendored node definition (read from ``third_party/`` and never
written), with the outputs the row leaves out named; each golden scene of
``tests/blender_it/golden_batch_18_scenes.py`` against its exported lists; and each output that
Painterly cannot give against its dropped link and its one warning. Every expected value is a
literal compared with exact equality, re-derived by the "N18 probe" quoted in the commit message.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable
from painterly.sync.shader.export import export_graph, unprovided_output_messages
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, UNPROVIDED_OUTPUTS

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_18_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')

# The reasons of node_table.UNPROVIDED_OUTPUTS' N18 keys, written out
# (docs/tasks/V1X/NODES-batch-18.md). Object Info (V1X-OBJINFO, R10) and Camera Data
# (M8-FIX-CAMZ) provide every output, so no N18 key is left.
N18_IDNAMES = ("ShaderNodeObjectInfo", "ShaderNodeCameraData")
N18_UNPROVIDED: dict[tuple[str, str], str] = {}


def _message(output: str, idname: str, reason: str) -> str:
    """The warning of V1X-N15's unprovided_output_messages for a node named "info" (export.py)."""
    return (
        f"Painterly: the output {output!r} of the node 'info' ({idname}) is not provided, so its "
        f"link is dropped: {reason}"
    )


def _load_batch_module():
    """``golden_batch_18_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_18_scenes", BATCH_MODULE)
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


def _definition(name: str) -> tuple[str, list[str], list[str]]:
    """A vendored node definition: (Cycles type, inputs, outputs), in file order."""
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    return NODE_TYPE.search(text).group(1), SOCKET_IN.findall(text), SOCKET_OUT.findall(text)


def _row(idname: str) -> tuple[str, list[str], list[str]]:
    row = NODE_TABLE[idname]
    return row.cycles_type, list(row.inputs), list(row.outputs)


def test_the_rows_are_the_vendored_node_definitions() -> None:
    """Fresnel and Layer Weight are their definitions whole; no row has a parameter getter."""
    assert _definition("FresnelNode") == ("fresnel", ["Normal", "IOR"], ["Fac"])
    assert _row("ShaderNodeFresnel") == ("fresnel", ["Normal", "IOR"], ["Fac"])
    assert _definition("LayerWeightNode") == (
        "layer_weight",
        ["Normal", "Blend"],
        ["Fresnel", "Facing"],
    )
    assert _row("ShaderNodeLayerWeight") == (
        "layer_weight",
        ["Normal", "Blend"],
        ["Fresnel", "Facing"],
    )
    for idname in (
        "ShaderNodeFresnel",
        "ShaderNodeLayerWeight",
        "ShaderNodeObjectInfo",
        "ShaderNodeCameraData",
    ):
        assert NODE_TABLE[idname].parameters is None


def test_object_info_names_all_six_outputs_and_leaves_none_unprovided() -> None:
    """Object Info (R10, V1X-OBJINFO): the row names the definition's six outputs, in order."""
    assert _definition("ObjectInfoNode") == (
        "object_info",
        [],
        ["Location", "Color", "Alpha", "Object Index", "Material Index", "Random"],
    )
    assert _row("ShaderNodeObjectInfo") == (
        "object_info",
        [],
        ["Location", "Color", "Alpha", "Object Index", "Material Index", "Random"],
    )
    assert [key for key in UNPROVIDED_OUTPUTS if key[0] == "ShaderNodeObjectInfo"] == []


def test_the_partial_rows_leave_out_exactly_the_unprovided_outputs() -> None:
    """Camera Data names the outputs Painterly gives; the rest are listed, with why.

    The row's outputs and the unprovided outputs together are the definition's outputs, in order.
    """
    assert _definition("CameraNode") == (
        "camera_info",
        [],
        ["View Vector", "View Z Depth", "View Distance"],
    )
    # Camera Data's row is the whole definition, so no output of it is unprovided.
    assert _row("ShaderNodeCameraData") == (
        "camera_info",
        [],
        ["View Vector", "View Z Depth", "View Distance"],
    )
    assert {key for key in UNPROVIDED_OUTPUTS if key[0] == N18_IDNAMES[1]} == set()
    assert {key for key in UNPROVIDED_OUTPUTS if key[0] in N18_IDNAMES} == set(N18_UNPROVIDED)


def test_the_fresnel_scene_exports_these_lists(tmp_path: Path) -> None:
    """fresnel_scene: Fac into the Emission's Color; IOR 1.45 as float32, Normal's zero default."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().fresnel_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            ("fresnel", {}, {"IOR": 1.4500000476837158, "Normal": (0.0, 0.0, 0.0)}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [(0, "Fac", 1, "Color"), (1, "Emission", -1, "Surface")],
    )


def test_the_layer_weight_scenes_export_these_lists(tmp_path: Path) -> None:
    """Both Layer Weight scenes: Blend 0.3 as float32; the linked output is the one exported."""
    module = _load_batch_module()
    for builder, output in (
        (module.layer_weight_fresnel_scene, "Fresnel"),
        (module.layer_weight_facing_scene, "Facing"),
    ):
        tree = _reloaded_tree(tmp_path, builder)
        assert export_graph(flatten_tree(tree)) == (
            [
                ("layer_weight", {}, {"Blend": 0.30000001192092896, "Normal": (0.0, 0.0, 0.0)}),
                ("emission", {}, {"Strength": 1.0}),
            ],
            [(0, output, 1, "Color"), (1, "Emission", -1, "Surface")],
        )


def test_the_object_info_scene_exports_these_lists(tmp_path: Path) -> None:
    """object_info_location_scene: Location into the Mapping's Location, then ADD, Strength 0.5."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().object_info_location_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("object_info", {}, {}),
            (
                "mapping",
                {"mapping_type": "point"},
                {"Rotation": (0.0, 0.5, 0.0), "Scale": (0.5, 0.5, 0.5)},
            ),
            ("vector_math", {"math_type": "add"}, {"Vector2": (0.25, 1.25, 0.0)}),
            ("emission", {}, {"Strength": 0.5}),
        ],
        [
            (0, "Object", 2, "Vector"),
            (1, "Location", 2, "Location"),
            (2, "Vector", 3, "Vector1"),
            (3, "Vector", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    )


def test_the_camera_data_scene_exports_these_lists(tmp_path: Path) -> None:
    """camera_view_distance_scene: View Distance times 0.125 into the Emission's Color."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().camera_view_distance_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            ("camera_info", {}, {}),
            ("math", {"math_type": "multiply", "use_clamp": False}, {"Value2": 0.125}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (0, "View Distance", 1, "Value1"),
            (1, "Value", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    )


def test_the_view_vector_scene_exports_these_lists(tmp_path: Path) -> None:
    """view_vector_scene: View Vector through a POINT Mapping into the Emission's Color."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().view_vector_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            ("camera_info", {}, {}),
            (
                "mapping",
                {"mapping_type": "point"},
                {
                    "Rotation": (0.0, 0.0, 0.0),
                    "Scale": (0.5, 0.5, 0.25),
                    "Location": (0.5, 0.5, 0.5),
                },
            ),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (0, "View Vector", 1, "Vector"),
            (1, "Vector", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    )


def test_the_view_z_depth_scene_exports_these_lists(tmp_path: Path) -> None:
    """view_z_depth_scene: View Z Depth times 1/16, plus 1/4, into the Emission's Color."""
    tree = _reloaded_tree(tmp_path, _load_batch_module().view_z_depth_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            ("camera_info", {}, {}),
            ("math", {"math_type": "multiply", "use_clamp": False}, {"Value2": 0.0625}),
            ("math", {"math_type": "add", "use_clamp": False}, {"Value2": 0.25}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (0, "View Z Depth", 1, "Value1"),
            (1, "Value", 2, "Value1"),
            (2, "Value", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    )


def _tree_with(idname: str, outputs: list[str]) -> bpy.types.NodeTree:
    """A material tree: one ``idname`` node named "info"; each output in ``outputs`` is linked into
    its own Emission's Strength, and the Emissions are added into the surface (a chain of Add
    Shader nodes), so the output reaches every one of them (Cycles' clean keeps only those)."""
    material = bpy.data.materials.new(f"batch 18 {idname}")
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    source = tree.nodes.new(idname)
    source.name = "info"
    surface = None
    for socket in outputs:
        emit = tree.nodes.new("ShaderNodeEmission")
        tree.links.new(source.outputs[socket], emit.inputs["Strength"])
        if surface is None:
            surface = emit.outputs["Emission"]
        else:
            add = tree.nodes.new("ShaderNodeAddShader")
            tree.links.new(surface, add.inputs[0])
            tree.links.new(emit.outputs["Emission"], add.inputs[1])
            surface = add.outputs["Shader"]
    tree.links.new(surface, output.inputs["Surface"])
    return tree


def test_an_unprovided_output_drops_its_link_and_warns_once() -> None:
    """Each unprovided output: no link leaves it, and one message names the node, output, reason.

    Two links from one output give one message (once per material); a provided output gives none.
    """
    # Pointiness is one of node_table.UNPROVIDED_OUTPUTS' keys (the N18 keys are none).
    idname, socket = "ShaderNodeNewGeometry", "Pointiness"
    reason = UNPROVIDED_OUTPUTS[(idname, socket)]
    flat = flatten_tree(_tree_with(idname, [socket, socket]))
    _, links = export_graph(flat)
    assert [link for link in links if link[0] == 0] == []
    assert unprovided_output_messages(flat) == [_message(socket, idname, reason)]
    flat = flatten_tree(_tree_with("ShaderNodeObjectInfo", ["Location"]))
    assert unprovided_output_messages(flat) == []


def test_the_camera_data_outputs_are_all_provided_and_warn_nothing() -> None:
    """Camera Data's three outputs keep their links, in any order, and no message is given."""
    outputs = ["View Z Depth", "View Vector", "View Distance"]
    flat = flatten_tree(_tree_with("ShaderNodeCameraData", outputs))
    _, links = export_graph(flat)
    assert sorted(link[1] for link in links if link[0] == 0) == sorted(outputs)
    assert unprovided_output_messages(flat) == []


class _ShaderScene:
    """The two ``_painterly.Scene`` calls a node material makes, recorded (no core needed)."""

    def __init__(self) -> None:
        self.shaders: list[tuple[list, list]] = []
        self.pass_indices: list[int] = []

    def add_shader(self, nodes, links, pass_index: int = 0) -> int:
        self.shaders.append((nodes, links))
        self.pass_indices.append(pass_index)
        return len(self.shaders) - 1

    def add_node_material(self, shader: int) -> int:
        return shader


def test_the_material_table_records_the_message_once_per_material() -> None:
    """Two lookups of one material with an unprovided output: one shader, one warning."""
    tree = _tree_with("ShaderNodeNewGeometry", ["Pointiness"])
    material = next(m for m in bpy.data.materials if m.node_tree == tree)
    scene = _ShaderScene()
    stats = SyncStats()
    table = MaterialTable(scene, stats=stats)
    assert table.material_index_of(material) == table.material_index_of(material) == 0
    assert len(scene.shaders) == 1
    # The sync appends the material's name to each message (material.py, V1X-N20's messages too).
    reason = UNPROVIDED_OUTPUTS[("ShaderNodeNewGeometry", "Pointiness")]
    assert stats.warnings == [
        f"{_message('Pointiness', 'ShaderNodeNewGeometry', reason)}; material {material.name!r}"
    ]


OBJECT_INFO_OUTPUTS = ("Location", "Color", "Alpha", "Object Index", "Material Index", "Random")


def test_every_object_info_output_keeps_its_link_and_warns_nothing() -> None:
    """R10 (V1X-OBJINFO): each of Object Info's six outputs is provided, so its link survives."""
    for socket in OBJECT_INFO_OUTPUTS:
        flat = flatten_tree(_tree_with("ShaderNodeObjectInfo", [socket]))
        assert unprovided_output_messages(flat) == []
        _, links = export_graph(flat)
        assert [link for link in links if link[0] == 0] == [(0, socket, 1, "Strength")]


def test_the_material_pass_index_is_the_shader_pass_index() -> None:
    """R10: a material's pass_index is the pass index of its shader (blender/shader.cpp:1690)."""
    tree = _tree_with("ShaderNodeObjectInfo", ["Material Index"])
    material = next(m for m in bpy.data.materials if m.node_tree == tree)
    material.pass_index = 7
    scene = _ShaderScene()
    table = MaterialTable(scene)
    table.material_index_of(material)
    assert scene.pass_indices == [7]
