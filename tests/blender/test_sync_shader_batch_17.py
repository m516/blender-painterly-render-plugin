# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 17 (V1X-N17): the rows of Blackbody, Wavelength, RGB to BW and Vector Rotate, and the
golden scenes' exports, on bpy 5.2.2.

Each row is checked against its vendored node definition (read from ``third_party/`` and never
written), Vector Rotate's ``rotate_type`` against Blender's own ``rotation_type`` enum, and each
golden scene of ``tests/blender_it/golden_batch_17_scenes.py`` against its exported lists. Every
expected value is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, _vector_rotate_parameters

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_17_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
TYPE_ENUM = re.compile(r'type_enum\.insert\("([a-z0-9_]+)"')

# The bpy 5.2.2 rotation_type identifiers and Cycles' NodeEnum names (VectorRotateNode.inc:5-10),
# pairwise: the batch's step-1 probe printed the identifiers in this order.
ROTATE_TYPES = (
    ("AXIS_ANGLE", "axis"),
    ("X_AXIS", "x_axis"),
    ("Y_AXIS", "y_axis"),
    ("Z_AXIS", "z_axis"),
    ("EULER_XYZ", "euler_xyz"),
)


def _load_batch_module():
    """``golden_batch_17_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_17_scenes", BATCH_MODULE)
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


@pytest.mark.parametrize(
    ("idname", "definition", "cycles", "inputs", "outputs"),
    [
        ("ShaderNodeBlackbody", "BlackbodyNode", "blackbody", ["Temperature"], ["Color"]),
        ("ShaderNodeWavelength", "WavelengthNode", "wavelength", ["Wavelength"], ["Color"]),
        ("ShaderNodeRGBToBW", "RGBToBWNode", "rgb_to_bw", ["Color"], ["Val"]),
        (
            "ShaderNodeVectorRotate",
            "VectorRotateNode",
            "vector_rotate",
            ["Vector", "Rotation", "Center", "Axis", "Angle"],
            ["Vector"],
        ),
    ],
)
def test_the_row_is_the_vendored_node_definition(
    idname: str, definition: str, cycles: str, inputs: list[str], outputs: list[str]
) -> None:
    """The row names the Cycles type and the sockets of its vendored definition, exactly."""
    text = (NODE_DEFINE / f"{definition}.inc").read_text()
    assert NODE_TYPE.search(text).group(1) == cycles
    assert SOCKET_IN.findall(text) == inputs
    assert SOCKET_OUT.findall(text) == outputs
    row = NODE_TABLE[idname]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)


def test_only_vector_rotate_has_parameters() -> None:
    """Blackbody, Wavelength and RGB to BW have no SOCKET_ENUM or plain SOCKET_ member to set."""
    assert NODE_TABLE["ShaderNodeBlackbody"].parameters is None
    assert NODE_TABLE["ShaderNodeWavelength"].parameters is None
    assert NODE_TABLE["ShaderNodeRGBToBW"].parameters is None
    assert NODE_TABLE["ShaderNodeVectorRotate"].parameters is _vector_rotate_parameters


def test_every_rotation_type_maps_to_its_node_enum_name() -> None:
    """Blender's five rotation_type identifiers map onto VectorRotateNode.inc's five names.

    Every identifier of the RNA enum must map into the definition's names, so a Blender that adds
    one fails here.
    """
    text = (NODE_DEFINE / "VectorRotateNode.inc").read_text()
    assert TYPE_ENUM.findall(text) == [name for _, name in ROTATE_TYPES]
    node = bpy.data.materials.new("enum guard rotate").node_tree.nodes.new("ShaderNodeVectorRotate")
    identifiers = [item.identifier for item in node.bl_rna.properties["rotation_type"].enum_items]
    assert identifiers == [identifier for identifier, _ in ROTATE_TYPES]


@pytest.mark.parametrize(("identifier", "name"), ROTATE_TYPES)
def test_the_rotate_type_parameter(identifier: str, name: str) -> None:
    """Each rotation_type exports as its NodeEnum name, with ``invert`` at Blender's default."""
    node = bpy.data.materials.new(f"rotate {identifier}").node_tree.nodes.new(
        "ShaderNodeVectorRotate"
    )
    node.rotation_type = identifier
    assert _vector_rotate_parameters(node) == {"rotate_type": name, "invert": False}


def test_the_invert_parameter() -> None:
    """Invert exports as Cycles' ``invert`` boolean (shader.cpp:552, custom2)."""
    node = bpy.data.materials.new("rotate invert").node_tree.nodes.new("ShaderNodeVectorRotate")
    node.invert = True
    assert _vector_rotate_parameters(node) == {"rotate_type": "axis", "invert": True}


# The two Generated-ramp scenes share their Texture Coordinate and Math nodes and their first link.
_TEXCOORD = ("texture_coordinate", {"from_dupli": False}, {})
_MULTIPLY_ADD = {"math_type": "multiply_add", "use_clamp": False}
# The Mapping of both Vector Rotate scenes: ROTATE_MAPPING_LOCATION and ROTATE_MAPPING_SCALE, with
# Blender's zero Rotation.
_ROTATE_MAPPING = (
    "mapping",
    {"mapping_type": "point"},
    {"Location": (0.25, 0.25, 0.25), "Rotation": (0.0, 0.0, 0.0), "Scale": (0.5, 0.5, 0.5)},
)
_ROTATE_LINKS = [
    (3, "Emission", -1, "Surface"),
    (0, "Generated", 1, "Vector"),
    (1, "Vector", 2, "Vector"),
    (2, "Vector", 3, "Color"),
]


def _export(tmp_path: Path, name: str) -> tuple[list, list]:
    """The exported (nodes, links) of the golden scene ``name``, after a .blend round trip."""
    tree = _reloaded_tree(tmp_path, getattr(_load_batch_module(), name))
    return export_graph(flatten_tree(tree))


def test_the_blackbody_scene_exports_these_lists(tmp_path: Path) -> None:
    """blackbody_scene: 6000 g + 1000 K into Temperature; Strength is 0.2 rounded to float32.

    0.20000000298023224 is float32(0.2): Blender stores the socket's default as a float32.
    """
    assert _export(tmp_path, "blackbody_scene") == (
        [
            _TEXCOORD,
            ("math", _MULTIPLY_ADD, {"Value2": 6000.0, "Value3": 1000.0}),
            ("blackbody", {}, {}),
            ("emission", {}, {"Strength": 0.20000000298023224}),
        ],
        [
            (0, "Generated", 1, "Value1"),
            (3, "Emission", -1, "Surface"),
            (1, "Value", 2, "Temperature"),
            (2, "Color", 3, "Color"),
        ],
    )


def test_the_wavelength_scene_exports_these_lists(tmp_path: Path) -> None:
    """wavelength_scene: 300 g + 400 nm into Wavelength, at Strength 0.5."""
    assert _export(tmp_path, "wavelength_scene") == (
        [
            _TEXCOORD,
            ("math", _MULTIPLY_ADD, {"Value2": 300.0, "Value3": 400.0}),
            ("wavelength", {}, {}),
            ("emission", {}, {"Strength": 0.5}),
        ],
        [
            (0, "Generated", 1, "Value1"),
            (3, "Emission", -1, "Surface"),
            (1, "Value", 2, "Wavelength"),
            (2, "Color", 3, "Color"),
        ],
    )


def test_the_rgb_to_bw_scene_exports_these_lists(tmp_path: Path) -> None:
    """rgb_to_bw_scene: Generated into Color; Val is a (0.5, 0.25, 0.75) Emission's Strength."""
    assert _export(tmp_path, "rgb_to_bw_scene") == (
        [
            _TEXCOORD,
            ("rgb_to_bw", {}, {}),
            ("emission", {}, {"Color": (0.5, 0.25, 0.75)}),
        ],
        [
            (2, "Emission", -1, "Surface"),
            (0, "Generated", 1, "Color"),
            (1, "Val", 2, "Strength"),
        ],
    )


def test_the_vector_rotate_axis_scene_exports_these_lists(tmp_path: Path) -> None:
    """vector_rotate_axis_scene: Axis and Angle export; AXIS_ANGLE has no Rotation socket."""
    assert _export(tmp_path, "vector_rotate_axis_scene") == (
        [
            _TEXCOORD,
            (
                "vector_rotate",
                {"rotate_type": "axis", "invert": False},
                {"Center": (0.5, 0.5, 0.5), "Axis": (0.25, 0.5, 1.0), "Angle": 1.0},
            ),
            _ROTATE_MAPPING,
            ("emission", {}, {"Strength": 1.0}),
        ],
        _ROTATE_LINKS,
    )


def test_the_vector_rotate_euler_scene_exports_these_lists(tmp_path: Path) -> None:
    """vector_rotate_euler_scene: Rotation exports; EULER_XYZ has no Axis or Angle socket."""
    assert _export(tmp_path, "vector_rotate_euler_scene") == (
        [
            _TEXCOORD,
            (
                "vector_rotate",
                {"rotate_type": "euler_xyz", "invert": False},
                {"Center": (0.5, 0.5, 0.5), "Rotation": (0.25, 0.5, 0.75)},
            ),
            _ROTATE_MAPPING,
            ("emission", {}, {"Strength": 1.0}),
        ],
        _ROTATE_LINKS,
    )
