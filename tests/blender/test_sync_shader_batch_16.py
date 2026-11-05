# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 16 (N16): the rows of the nine converters on bpy 5.2.2.

The nine rows are checked against their vendored node definitions (read from ``third_party/`` and
never written), their enums against Blender's RNA enums, their socket names against Blender's
identifiers, and the exports of the batch's golden scenes against literals. Every expected value is
a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, enum_name, socket_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_16_scenes.py"

# One declaration per match, with one level of nested calls; `rest` holds the trailing arguments,
# which carry SVM_INTERNAL when the socket is internal.
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'type_enum\.insert\("([a-z0-9_]+)"')

# The nine rows: Blender idname, vendored definition, Cycles type name.
ROWS = (
    ("ShaderNodeClamp", "ClampNode", "clamp"),
    ("ShaderNodeInvert", "InvertNode", "invert"),
    ("ShaderNodeGamma", "GammaNode", "gamma"),
    ("ShaderNodeBrightContrast", "BrightContrastNode", "brightness_contrast"),
    ("ShaderNodeHueSaturation", "HSVNode", "hsv"),
    ("ShaderNodeSeparateColor", "SeparateColorNode", "separate_color"),
    ("ShaderNodeCombineColor", "CombineColorNode", "combine_color"),
    ("ShaderNodeSeparateXYZ", "SeparateXYZNode", "separate_xyz"),
    ("ShaderNodeCombineXYZ", "CombineXYZNode", "combine_xyz"),
)


def _definition(name: str) -> tuple[str, list[str], list[str], list[str], list[str]]:
    """A vendored node definition: (Cycles type, linkable inputs, all inputs, outputs, enum names).

    The linkable inputs drop the ``SVM_INTERNAL`` sockets, which the compiler sets and no caller
    does, so they are not in a row. The enum names are the ``type_enum.insert`` keys, in file order.
    """
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    declared = SOCKET_IN.findall(text)
    everything = [socket for socket, _ in declared]
    inputs = [socket for socket, rest in declared if "SVM_INTERNAL" not in rest]
    enums = ENUM_INSERT.findall(text)
    return NODE_TYPE.search(text).group(1), inputs, everything, SOCKET_OUT.findall(text), enums


def _load_batch_module():
    """``golden_batch_16_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_16_scenes", BATCH_MODULE)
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


def _node(idname: str, **settings):
    """A fresh node of ``idname`` in a throwaway material, with ``settings`` set on it."""
    tree = bpy.data.materials.new(f"batch 16 {idname}").node_tree
    node = tree.nodes.new(idname)
    for key, value in settings.items():
        setattr(node, key, value)
    return node


def test_the_nine_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type, the linkable inputs and the outputs of its definition."""
    expected = {
        "ShaderNodeClamp": ("clamp", ["Value", "Min", "Max"], ["Result"]),
        "ShaderNodeInvert": ("invert", ["Fac", "Color"], ["Color"]),
        "ShaderNodeGamma": ("gamma", ["Color", "Gamma"], ["Color"]),
        "ShaderNodeBrightContrast": (
            "brightness_contrast",
            ["Color", "Bright", "Contrast"],
            ["Color"],
        ),
        "ShaderNodeHueSaturation": (
            "hsv",
            ["Hue", "Saturation", "Value", "Fac", "Color"],
            ["Color"],
        ),
        "ShaderNodeSeparateColor": ("separate_color", ["Color"], ["Red", "Green", "Blue"]),
        "ShaderNodeCombineColor": ("combine_color", ["Red", "Green", "Blue"], ["Color"]),
        "ShaderNodeSeparateXYZ": ("separate_xyz", ["Vector"], ["X", "Y", "Z"]),
        "ShaderNodeCombineXYZ": ("combine_xyz", ["X", "Y", "Z"], ["Vector"]),
    }
    for idname, definition, cycles in ROWS:
        kind, inputs, everything, outputs, _ = _definition(definition)
        row = NODE_TABLE[idname]
        assert kind == cycles
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == expected[idname]
        assert (inputs, outputs) == (expected[idname][1], expected[idname][2])
        assert row.inputs == tuple(inputs) and row.outputs == tuple(outputs)
    # The definitions with an internal socket keep it out of the row: none of the nine has one.
    for _, definition, _ in ROWS:
        _, inputs, everything, _, _ = _definition(definition)
        assert inputs == everything, definition


def test_the_color_mode_enum_is_the_vendored_node_enum() -> None:
    """Separate and Combine Color's ``mode`` (RGB, HSV, HSL) maps onto the NodeEnum names."""
    for definition in ("SeparateColorNode", "CombineColorNode"):
        assert _definition(definition)[4] == ["rgb", "hsv", "hsl"]
    separate = _node("ShaderNodeSeparateColor")
    rna = [item.identifier for item in separate.bl_rna.properties["mode"].enum_items]
    assert rna == ["RGB", "HSV", "HSL"]
    assert [enum_name(identifier) for identifier in rna] == ["rgb", "hsv", "hsl"]


def test_the_clamp_type_enum_is_the_vendored_node_enum() -> None:
    """Clamp's ``clamp_type`` (MINMAX, RANGE) maps onto the two NodeEnum names of ClampNode.inc."""
    assert _definition("ClampNode")[4] == ["minmax", "range"]
    node = _node("ShaderNodeClamp")
    rna = [item.identifier for item in node.bl_rna.properties["clamp_type"].enum_items]
    assert rna == ["MINMAX", "RANGE"]
    assert [enum_name(identifier) for identifier in rna] == ["minmax", "range"]


def test_each_enum_value_reaches_its_parameter() -> None:
    """One test per enum value: the getter returns that value's NodeEnum name, exactly."""
    clamp = NODE_TABLE["ShaderNodeClamp"].parameters
    assert clamp(_node("ShaderNodeClamp", clamp_type="MINMAX")) == {"clamp_type": "minmax"}
    assert clamp(_node("ShaderNodeClamp", clamp_type="RANGE")) == {"clamp_type": "range"}
    color = {
        "ShaderNodeSeparateColor": NODE_TABLE["ShaderNodeSeparateColor"].parameters,
        "ShaderNodeCombineColor": NODE_TABLE["ShaderNodeCombineColor"].parameters,
    }
    for idname, getter in color.items():
        assert getter(_node(idname, mode="RGB")) == {"color_type": "rgb"}
        assert getter(_node(idname, mode="HSV")) == {"color_type": "hsv"}
        assert getter(_node(idname, mode="HSL")) == {"color_type": "hsl"}


def test_the_nodes_without_a_parameter_have_no_getter() -> None:
    """Invert, Gamma, Bright/Contrast, Hue/Saturation and the XYZ pair set nothing by hand."""
    for idname in (
        "ShaderNodeInvert",
        "ShaderNodeGamma",
        "ShaderNodeBrightContrast",
        "ShaderNodeHueSaturation",
        "ShaderNodeSeparateXYZ",
        "ShaderNodeCombineXYZ",
    ):
        assert NODE_TABLE[idname].parameters is None


def test_the_socket_names_are_the_cycles_names() -> None:
    """Each available Blender socket maps onto its Cycles name, and the unavailable ones have none.

    Blender's identifiers are Cycles' names for every socket of the nine nodes: Hue/Saturation's
    ``Fac`` (UI name Factor) and Bright/Contrast's ``Bright`` (UI name Brightness) keep the
    identifiers the rows name. The table lists each (node, identifier, side) and its Cycles name.
    """
    expected = {
        ("ShaderNodeClamp", "Value", "in"): "Value",
        ("ShaderNodeClamp", "Min", "in"): "Min",
        ("ShaderNodeClamp", "Max", "in"): "Max",
        ("ShaderNodeClamp", "Result", "out"): "Result",
        ("ShaderNodeInvert", "Fac", "in"): "Fac",
        ("ShaderNodeInvert", "Color", "in"): "Color",
        ("ShaderNodeInvert", "Color", "out"): "Color",
        ("ShaderNodeGamma", "Color", "in"): "Color",
        ("ShaderNodeGamma", "Gamma", "in"): "Gamma",
        ("ShaderNodeGamma", "Color", "out"): "Color",
        ("ShaderNodeBrightContrast", "Color", "in"): "Color",
        ("ShaderNodeBrightContrast", "Bright", "in"): "Bright",
        ("ShaderNodeBrightContrast", "Contrast", "in"): "Contrast",
        ("ShaderNodeBrightContrast", "Color", "out"): "Color",
        ("ShaderNodeHueSaturation", "Hue", "in"): "Hue",
        ("ShaderNodeHueSaturation", "Saturation", "in"): "Saturation",
        ("ShaderNodeHueSaturation", "Value", "in"): "Value",
        ("ShaderNodeHueSaturation", "Fac", "in"): "Fac",
        ("ShaderNodeHueSaturation", "Color", "in"): "Color",
        ("ShaderNodeHueSaturation", "Color", "out"): "Color",
        ("ShaderNodeSeparateColor", "Color", "in"): "Color",
        ("ShaderNodeSeparateColor", "Red", "out"): "Red",
        ("ShaderNodeSeparateColor", "Green", "out"): "Green",
        ("ShaderNodeSeparateColor", "Blue", "out"): "Blue",
        ("ShaderNodeCombineColor", "Red", "in"): "Red",
        ("ShaderNodeCombineColor", "Green", "in"): "Green",
        ("ShaderNodeCombineColor", "Blue", "in"): "Blue",
        ("ShaderNodeCombineColor", "Color", "out"): "Color",
        ("ShaderNodeSeparateXYZ", "Vector", "in"): "Vector",
        ("ShaderNodeSeparateXYZ", "X", "out"): "X",
        ("ShaderNodeSeparateXYZ", "Y", "out"): "Y",
        ("ShaderNodeSeparateXYZ", "Z", "out"): "Z",
        ("ShaderNodeCombineXYZ", "X", "in"): "X",
        ("ShaderNodeCombineXYZ", "Y", "in"): "Y",
        ("ShaderNodeCombineXYZ", "Z", "in"): "Z",
        ("ShaderNodeCombineXYZ", "Vector", "out"): "Vector",
    }
    for (idname, identifier, side), cycles in expected.items():
        assert socket_name(idname, identifier, side) == cycles, (idname, identifier, side)
    # A socket the row does not name has no Cycles name: Clamp's Result is the only output, and
    # Separate Color has no output called Color.
    assert socket_name("ShaderNodeSeparateColor", "Color", "out") is None
    assert socket_name("ShaderNodeClamp", "Value", "out") is None


# The exact (nodes, links) of each golden scene, as export_graph gives them. The flattened order is
# the order of the flattened tree; each node's type, parameters and linkless defaults are literals.
# Generated's normalised copy feeds the converter in every scene but Clamp, whose Value is Generated
# itself (a vector converted to a float, so no default for Value is exported).
GENERATED = ("texture_coordinate", {"from_dupli": False}, {})
NORMAL = ("vector_math", {"math_type": "normalize"}, {})
EMISSION = ("emission", {}, {"Strength": 0.5})
EXPECTED_EXPORTS = {
    "clamp_minmax_scene": (
        [GENERATED, ("clamp", {"clamp_type": "minmax"}, {"Min": 0.25, "Max": 0.75}), EMISSION],
        [(0, "Generated", 1, "Value"), (1, "Result", 2, "Color"), (2, "Emission", -1, "Surface")],
    ),
    "clamp_range_scene": (
        [GENERATED, ("clamp", {"clamp_type": "range"}, {"Min": 0.75, "Max": 0.25}), EMISSION],
        [(0, "Generated", 1, "Value"), (1, "Result", 2, "Color"), (2, "Emission", -1, "Surface")],
    ),
    "invert_scene": (
        [("invert", {}, {"Fac": 0.75}), GENERATED, NORMAL, EMISSION],
        [
            (1, "Generated", 2, "Vector1"),
            (2, "Vector", 0, "Color"),
            (0, "Color", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    ),
    "gamma_scene": (
        [("gamma", {}, {"Gamma": 2.0}), GENERATED, NORMAL, EMISSION],
        [
            (1, "Generated", 2, "Vector1"),
            (2, "Vector", 0, "Color"),
            (0, "Color", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    ),
    "brightness_contrast_scene": (
        [
            ("brightness_contrast", {}, {"Bright": 0.25, "Contrast": 0.5}),
            GENERATED,
            NORMAL,
            EMISSION,
        ],
        [
            (1, "Generated", 2, "Vector1"),
            (2, "Vector", 0, "Color"),
            (0, "Color", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    ),
    "hue_saturation_scene": (
        [
            ("hsv", {}, {"Hue": 0.25, "Saturation": 0.5, "Value": 0.75, "Fac": 1.0}),
            GENERATED,
            NORMAL,
            EMISSION,
        ],
        [
            (1, "Generated", 2, "Vector1"),
            (2, "Vector", 0, "Color"),
            (0, "Color", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    ),
    "separate_combine_color_rgb_scene": (
        [
            ("separate_color", {"color_type": "rgb"}, {}),
            ("combine_color", {"color_type": "rgb"}, {}),
            GENERATED,
            NORMAL,
            EMISSION,
        ],
        [
            (2, "Generated", 3, "Vector1"),
            (3, "Vector", 0, "Color"),
            (0, "Blue", 1, "Red"),
            (0, "Red", 1, "Green"),
            (0, "Green", 1, "Blue"),
            (1, "Color", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    ),
    "separate_combine_color_hsv_scene": (
        [
            ("separate_color", {"color_type": "hsv"}, {}),
            ("combine_color", {"color_type": "hsv"}, {}),
            GENERATED,
            NORMAL,
            EMISSION,
        ],
        [
            (2, "Generated", 3, "Vector1"),
            (3, "Vector", 0, "Color"),
            (0, "Blue", 1, "Red"),
            (0, "Red", 1, "Green"),
            (0, "Green", 1, "Blue"),
            (1, "Color", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    ),
    "separate_combine_color_hsl_scene": (
        [
            ("separate_color", {"color_type": "hsl"}, {}),
            ("combine_color", {"color_type": "hsl"}, {}),
            GENERATED,
            NORMAL,
            EMISSION,
        ],
        [
            (2, "Generated", 3, "Vector1"),
            (3, "Vector", 0, "Color"),
            (0, "Blue", 1, "Red"),
            (0, "Red", 1, "Green"),
            (0, "Green", 1, "Blue"),
            (1, "Color", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    ),
    "separate_combine_xyz_scene": (
        [("separate_xyz", {}, {}), ("combine_xyz", {}, {}), GENERATED, NORMAL, EMISSION],
        [
            (2, "Generated", 3, "Vector1"),
            (3, "Vector", 0, "Vector"),
            (0, "Z", 1, "X"),
            (0, "X", 1, "Y"),
            (0, "Y", 1, "Z"),
            (1, "Vector", 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    ),
}


@pytest.mark.parametrize("scene", sorted(EXPECTED_EXPORTS))
def test_each_golden_scene_exports_these_lists(tmp_path: Path, scene: str) -> None:
    """Each golden scene of golden_batch_16_scenes.py exports exactly its literal lists."""
    tree = _reloaded_tree(tmp_path, getattr(_load_batch_module(), scene))
    assert export_graph(flatten_tree(tree)) == EXPECTED_EXPORTS[scene]
