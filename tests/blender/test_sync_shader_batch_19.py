# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 19 (V1X-N19): the rows of Bump, Normal Map, Tangent and Displacement on bpy 5.2.2.

The four rows are checked against their vendored node definitions (read from ``third_party/`` and
never written), each getter against every value of each enum and a non-default of every other
parameter, the exports of the batch's golden scenes against literals, and the fallback warnings of
``batch_19_messages`` (docs/tasks/V1X/NODES-batch-19.md). Every expected value is a literal
compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import (
    BUMP_MESSAGE,
    DISPLACEMENT_MESSAGE,
    DISPLACEMENT_METHOD_MESSAGE,
    batch_19_messages,
    export_graph,
)
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, socket_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_19_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'(\w+)_enum\.insert\("([a-z_]+)"')

# The four rows of this batch: Blender idname, vendored definition, Cycles type name.
ROWS = (
    ("ShaderNodeBump", "BumpNode", "bump"),
    ("ShaderNodeNormalMap", "NormalMapNode", "normal_map"),
    ("ShaderNodeTangent", "TangentNode", "tangent"),
    ("ShaderNodeDisplacement", "DisplacementNode", "displacement"),
)


def _definition(name: str) -> tuple[str, list[str], list[str]]:
    """A vendored node definition: (Cycles type, linkable inputs, outputs)."""
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    inputs = [socket for socket, rest in SOCKET_IN.findall(text) if "SVM_INTERNAL" not in rest]
    return NODE_TYPE.search(text).group(1), inputs, SOCKET_OUT.findall(text)


def _enum_names(name: str) -> dict[str, list[str]]:
    """The NodeEnum names of a vendored definition, by enum (``space`` for ``space_enum``)."""
    names: dict[str, list[str]] = {}
    for enum, value in ENUM_INSERT.findall((NODE_DEFINE / f"{name}.inc").read_text()):
        names.setdefault(enum, []).append(value)
    return names


def _load_batch_module():
    """``golden_batch_19_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_19_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reloaded_material(tmp_path: Path, builder) -> bpy.types.Material:
    """Build a golden scene, write its material to ``tmp_path`` and load it back (B8's round
    trip, so the expected values are a ``.blend``'s)."""
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0]


def _new_node(idname: str) -> bpy.types.Node:
    """A fresh node of ``idname`` in a new material's tree."""
    material = bpy.data.materials.new("batch19")
    material.use_nodes = True
    return material.node_tree.nodes.new(idname)


def test_the_four_rows_are_the_vendored_node_definitions() -> None:
    """Each row names its definition's Cycles type and outputs, and its linkable inputs.

    Bump's row leaves out SampleCenter, SampleX and SampleY (BumpNode.inc:12-14): refine_bump_nodes
    fills them, and Blender's node has no such socket (step 1's probe: Strength, Distance, Filter
    Width, Height, Normal).
    """
    expected = {
        "ShaderNodeBump": (
            "bump",
            ["Height", "Normal", "Strength", "Distance", "Filter Width"],
            ["Normal"],
        ),
        "ShaderNodeNormalMap": ("normal_map", ["Strength", "Color"], ["Normal"]),
        "ShaderNodeTangent": ("tangent", [], ["Tangent"]),
        "ShaderNodeDisplacement": (
            "displacement",
            ["Height", "Midlevel", "Scale", "Normal"],
            ["Displacement"],
        ),
    }
    for idname, definition, cycles in ROWS:
        kind, inputs, outputs = _definition(definition)
        row = NODE_TABLE[idname]
        assert kind == cycles
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == expected[idname]
        assert outputs == expected[idname][2]
        if idname == "ShaderNodeBump":
            assert inputs == [
                "Height",
                "SampleCenter",
                "SampleX",
                "SampleY",
                "Normal",
                "Strength",
                "Distance",
                "Filter Width",
            ]
        else:
            assert inputs == expected[idname][1]


def test_every_blender_socket_reaches_its_cycles_name() -> None:
    """Each Blender socket identifier of the four nodes is its Cycles name (no ladder rename)."""
    for idname, _, _ in ROWS:
        node = _new_node(idname)
        for socket in node.inputs:
            assert socket_name(idname, socket.identifier, "in") == socket.identifier
        for socket in node.outputs:
            assert socket_name(idname, socket.identifier, "out") == socket.identifier


@pytest.mark.parametrize("invert", [False, True])
def test_the_bump_getter_reads_invert(invert: bool) -> None:
    """Bump's one parameter is ``invert`` (shader.cpp:873-877)."""
    node = _new_node("ShaderNodeBump")
    node.invert = invert
    assert NODE_TABLE["ShaderNodeBump"].parameters(node) == {"invert": invert}


@pytest.mark.parametrize(
    ("space", "expected"),
    [
        ("TANGENT", "tangent"),
        ("OBJECT", "object"),
        ("WORLD", "world"),
        ("BLENDER_OBJECT", "blender_object"),
        ("BLENDER_WORLD", "blender_world"),
    ],
)
def test_the_normal_map_getter_maps_every_space(space: str, expected: str) -> None:
    """Every Normal Map space reaches its NodeEnum name; the other members keep their values."""
    node = _new_node("ShaderNodeNormalMap")
    node.space = space
    assert NODE_TABLE["ShaderNodeNormalMap"].parameters(node) == {
        "space": expected,
        "convention": "opengl",
        "base": "displaced",
        "attribute": "",
    }
    assert expected in _enum_names("NormalMapNode")["space"]


def test_the_normal_map_getter_maps_convention_base_and_uv_map() -> None:
    """DirectX, Original and a UV map name: each non-default reaches the getter's result."""
    node = _new_node("ShaderNodeNormalMap")
    node.convention = "DIRECTX"
    node.base = "ORIGINAL"
    node.uv_map = "UVMap"
    assert NODE_TABLE["ShaderNodeNormalMap"].parameters(node) == {
        "space": "tangent",
        "convention": "directx",
        "base": "original",
        "attribute": "UVMap",
    }
    names = _enum_names("NormalMapNode")
    assert names["convention"] == ["opengl", "directx"]
    assert names["base"] == ["original", "displaced"]


@pytest.mark.parametrize(
    ("direction_type", "axis", "expected"),
    [
        ("RADIAL", "X", ("radial", "x")),
        ("RADIAL", "Y", ("radial", "y")),
        ("RADIAL", "Z", ("radial", "z")),
        ("UV_MAP", "Z", ("uv_map", "z")),
    ],
)
def test_the_tangent_getter_maps_every_direction_and_axis(
    direction_type: str, axis: str, expected: tuple[str, str]
) -> None:
    """Every Tangent direction type and axis reaches its NodeEnum name."""
    node = _new_node("ShaderNodeTangent")
    node.direction_type = direction_type
    node.axis = axis
    node.uv_map = "UVMap"
    assert NODE_TABLE["ShaderNodeTangent"].parameters(node) == {
        "direction_type": expected[0],
        "axis": expected[1],
        "attribute": "UVMap",
    }
    names = _enum_names("TangentNode")
    assert names["direction_type"] == ["radial", "uv_map"]
    assert names["axis"] == ["x", "y", "z"]


@pytest.mark.parametrize(("space", "expected"), [("OBJECT", "object"), ("WORLD", "world")])
def test_the_displacement_getter_maps_every_space(space: str, expected: str) -> None:
    """Both Displacement spaces reach their NodeEnum names."""
    node = _new_node("ShaderNodeDisplacement")
    node.space = space
    assert NODE_TABLE["ShaderNodeDisplacement"].parameters(node) == {"space": expected}
    assert _enum_names("DisplacementNode")["space"] == ["object", "world"]


def _flat_material(idname: str | None, **settings: object) -> tuple[bpy.types.Material, object]:
    """A material Output <- Emission whose Strength is fed by a node of ``idname`` (or nothing),
    with ``settings`` set on that node; returns the material and its flattened tree."""
    material = bpy.data.materials.new("batch19_messages")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    if idname is not None:
        node = tree.nodes.new(idname)
        node.name = "fallback"
        for key, value in settings.items():
            setattr(node, key, value)
        tree.links.new(node.outputs[0], emit.inputs["Strength"])
    return material, flatten_tree(tree)


def test_a_material_without_batch_19_fallbacks_has_no_message() -> None:
    """Normal Map in World space and Tangent Radial are exact: no message. Normal Map in tangent
    space and Tangent in UV Map mode read the mesh's UV tangents (V1X-NORMALMAP): no message."""
    for idname, settings in (
        (None, {}),
        ("ShaderNodeNormalMap", {"space": "WORLD"}),
        ("ShaderNodeNormalMap", {"space": "TANGENT"}),
        ("ShaderNodeTangent", {"direction_type": "RADIAL"}),
        ("ShaderNodeTangent", {"direction_type": "UV_MAP"}),
        ("ShaderNodeDisplacement", {}),
    ):
        material, flat = _flat_material(idname, **settings)
        assert batch_19_messages(flat, material.name) == []


def test_each_node_fallback_has_its_message() -> None:
    """Bump warns, naming the node."""
    cases = (("ShaderNodeBump", {}, BUMP_MESSAGE),)
    for idname, settings, message in cases:
        material, flat = _flat_material(idname, **settings)
        assert batch_19_messages(flat, material.name) == [
            message.format(material=material.name, node="fallback")
        ]


@pytest.mark.parametrize("method", ["BUMP", "DISPLACEMENT", "BOTH"])
def test_a_linked_displacement_warns_and_names_a_true_displacement_method(
    tmp_path: Path, method: str
) -> None:
    """displacement_bump_scene warns that the bump is dropped, and, for any method but BUMP, that
    painterly has no true displacement."""
    material = _reloaded_material(tmp_path, _load_batch_module().displacement_bump_scene)
    flat = flatten_tree(material.node_tree)
    expected = [DISPLACEMENT_MESSAGE.format(material=material.name)]
    if method != "BUMP":
        expected.append(DISPLACEMENT_METHOD_MESSAGE.format(material=material.name, method=method))
    assert batch_19_messages(flat, material.name, method) == expected


# _emit_vector's three nodes after the scene's own node, as golden_batch_19_scenes builds them:
# Texture Coordinate, the MULTIPLY_ADD Vector Math (Vector2 0.25, Vector3 0.5), the MULTIPLY_ADD
# Math (Value2 0.5, Value3 0.5) and the Emission, whose Color and Strength are both linked.
EMIT_VECTOR_NODES = [
    ("texture_coordinate", {"from_dupli": False}, {}),
    (
        "vector_math",
        {"math_type": "multiply_add"},
        {"Vector2": (0.25, 0.25, 0.25), "Vector3": (0.5, 0.5, 0.5)},
    ),
    ("math", {"math_type": "multiply_add", "use_clamp": False}, {"Value2": 0.5, "Value3": 0.5}),
    ("emission", {}, {}),
]
EMIT_VECTOR_LINKS = [
    (1, "Generated", 3, "Value1"),
    (2, "Vector", 4, "Color"),
    (3, "Value", 4, "Strength"),
    (4, "Emission", -1, "Surface"),
]


def test_the_tangent_radial_scene_exports_these_lists(tmp_path: Path) -> None:
    """tangent_radial_scene: a Tangent (radial about Z, no UV map, no input) into _emit_vector."""
    material = _reloaded_material(tmp_path, _load_batch_module().tangent_radial_scene)
    assert export_graph(flatten_tree(material.node_tree)) == (
        [("tangent", {"direction_type": "radial", "axis": "z", "attribute": ""}, {})]
        + EMIT_VECTOR_NODES,
        [(0, "Tangent", 2, "Vector1")] + EMIT_VECTOR_LINKS,
    )


@pytest.mark.parametrize(
    ("builder", "space", "convention", "strength"),
    [
        ("normal_map_world_scene", "world", "opengl", 1.0),
        ("normal_map_object_scene", "object", "opengl", 1.0),
        ("normal_map_blender_world_scene", "blender_world", "opengl", 1.0),
        ("normal_map_blender_object_scene", "blender_object", "opengl", 1.0),
        ("normal_map_directx_scene", "world", "directx", 1.0),
        ("normal_map_strength_scene", "world", "opengl", 0.5),
    ],
)
def test_the_normal_map_scenes_export_these_lists(
    tmp_path: Path, builder: str, space: str, convention: str, strength: float
) -> None:
    """Each Normal Map scene: Generated into Color, the Strength a default; base stays Blender's
    default ``DISPLACED`` (step 1's probe), which only tangent space reads."""
    material = _reloaded_material(tmp_path, getattr(_load_batch_module(), builder))
    parameters = {"space": space, "convention": convention, "base": "displaced", "attribute": ""}
    assert export_graph(flatten_tree(material.node_tree)) == (
        [("normal_map", parameters, {"Strength": strength})] + EMIT_VECTOR_NODES,
        [(0, "Normal", 2, "Vector1")] + EMIT_VECTOR_LINKS + [(1, "Generated", 0, "Color")],
    )


@pytest.mark.parametrize(
    ("builder", "space"),
    [("displacement_object_scene", "object"), ("displacement_world_scene", "world")],
)
def test_the_displacement_scenes_export_these_lists(
    tmp_path: Path, builder: str, space: str
) -> None:
    """Displacement with Height and Normal linked from Generated, Midlevel 0 and Scale 1."""
    material = _reloaded_material(tmp_path, getattr(_load_batch_module(), builder))
    assert export_graph(flatten_tree(material.node_tree)) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("displacement", {"space": space}, {"Midlevel": 0.0, "Scale": 1.0}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (0, "Generated", 1, "Height"),
            (0, "Generated", 1, "Normal"),
            (1, "Displacement", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    )


def test_the_displacement_bump_scene_links_the_output_displacement(tmp_path: Path) -> None:
    """displacement_bump_scene: the Displacement node keeps Blender's defaults (Midlevel 0.5, Scale
    float32(0.01), Normal zero) and its output reaches the graph output's Displacement (to -1); the
    Emission's Strength is the scene's 0.5."""
    material = _reloaded_material(tmp_path, _load_batch_module().displacement_bump_scene)
    assert material.displacement_method == "BUMP"
    assert export_graph(flatten_tree(material.node_tree)) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            (
                "displacement",
                {"space": "object"},
                {"Midlevel": 0.5, "Scale": 0.009999999776482582, "Normal": (0.0, 0.0, 0.0)},
            ),
            ("emission", {}, {"Strength": 0.5}),
        ],
        [
            (0, "Generated", 2, "Color"),
            (2, "Emission", -1, "Surface"),
            (0, "Generated", 1, "Height"),
            (1, "Displacement", -1, "Displacement"),
        ],
    )


def test_the_bump_scene_exports_these_lists(tmp_path: Path) -> None:
    """bump_scene (the measured gap): Height linked, the other inputs exported as defaults."""
    material = _reloaded_material(tmp_path, _load_batch_module().bump_scene)
    assert export_graph(flatten_tree(material.node_tree)) == (
        [
            (
                "bump",
                {"invert": False},
                {
                    "Strength": 1.0,
                    "Distance": 1.0,
                    "Filter Width": 0.10000000149011612,
                    "Normal": (0.0, 0.0, 0.0),
                },
            )
        ]
        + EMIT_VECTOR_NODES,
        [(0, "Normal", 2, "Vector1")] + EMIT_VECTOR_LINKS + [(1, "Generated", 0, "Height")],
    )


@pytest.mark.parametrize(
    ("builder", "convention", "strength"),
    [
        ("normal_map_tangent_scene", "opengl", 1.0),
        ("normal_map_tangent_dx_scene", "directx", 1.0),
        ("normal_map_tangent_strength_scene", "opengl", 0.5),
    ],
)
def test_the_tangent_space_normal_map_scenes_export_these_lists(
    tmp_path: Path, builder: str, convention: str, strength: float
) -> None:
    """V1X-NORMALMAP: a tangent-space Normal Map of the render map (attribute ``""``, so the sync
    exports ``uv_tangent``), its Color the constant (0.75, 0.25, 1), into _emit_vector. The
    exported tangent and sign are the mesh's; the node itself lists no tangent input."""
    material = _reloaded_material(tmp_path, getattr(_load_batch_module(), builder))
    parameters = {
        "space": "tangent",
        "convention": convention,
        "base": "displaced",
        "attribute": "",
    }
    assert export_graph(flatten_tree(material.node_tree)) == (
        [("normal_map", parameters, {"Strength": strength, "Color": (0.75, 0.25, 1.0)})]
        + EMIT_VECTOR_NODES,
        [(0, "Normal", 2, "Vector1")] + EMIT_VECTOR_LINKS,
    )


def test_the_tangent_uv_map_scene_exports_these_lists(tmp_path: Path) -> None:
    """tangent_uv_map_scene: a Tangent in UV Map mode of the render map (attribute ``""``)."""
    material = _reloaded_material(tmp_path, _load_batch_module().tangent_uv_map_scene)
    assert export_graph(flatten_tree(material.node_tree)) == (
        [("tangent", {"direction_type": "uv_map", "axis": "z", "attribute": ""}, {})]
        + EMIT_VECTOR_NODES,
        [(0, "Tangent", 2, "Vector1")] + EMIT_VECTOR_LINKS,
    )
