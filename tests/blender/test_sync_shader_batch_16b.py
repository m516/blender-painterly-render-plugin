# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 16b (N16b): Mix, Map Range and the legacy Mix RGB on bpy 5.2.2.

Mix and Map Range pick their Cycles class from their settings (``shader.cpp:467-493``, ``:518-532``)
through the row's ``cycles_class``, which ``export._node_spec`` uses (N16b's one export change).
The rows are checked against the vendored node definitions and enums (read from ``third_party/``
and never written), every setting is exported through ``export_graph`` and compared with a literal,
and so are the batch's golden scenes. Every expected value is a literal compared with exact
equality; no tolerance appears.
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
SVM_TYPES = REPO / "third_party/cycles/kernel/svm/types.h"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_16b_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'type_enum\.insert\("([a-z0-9_]+)",\s*(\w+)\)')

# Every blend_type of bpy 5.2.2's Mix and Mix RGB, in RNA order, with its NodeEnum name.
BLEND_TYPES = {
    "MIX": "mix",
    "DARKEN": "darken",
    "MULTIPLY": "multiply",
    "BURN": "burn",
    "LIGHTEN": "lighten",
    "SCREEN": "screen",
    "DODGE": "dodge",
    "ADD": "add",
    "OVERLAY": "overlay",
    "SOFT_LIGHT": "soft_light",
    "LINEAR_LIGHT": "linear_light",
    "DIFFERENCE": "difference",
    "EXCLUSION": "exclusion",
    "SUBTRACT": "subtract",
    "DIVIDE": "divide",
    "HUE": "hue",
    "SATURATION": "saturation",
    "COLOR": "color",
    "VALUE": "value",
}
INTERPOLATIONS = {
    "LINEAR": "linear",
    "STEPPED": "stepped",
    "SMOOTHSTEP": "smoothstep",
    "SMOOTHERSTEP": "smootherstep",
}


def _definition(name: str) -> tuple[str, list[str], list[str], dict[str, str]]:
    """A vendored node definition: (Cycles type, inputs, outputs, {enum name: C++ constant})."""
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    inputs = [socket for socket, rest in SOCKET_IN.findall(text) if "SVM_INTERNAL" not in rest]
    enums = dict(ENUM_INSERT.findall(text))
    return NODE_TYPE.search(text).group(1), inputs, SOCKET_OUT.findall(text), enums


def _enum_values(enum: str) -> dict[str, int]:
    """The values of a C++ ``enum <enum> : uint`` of kernel/svm/types.h, numbered from 0."""
    body = re.search(rf"enum {enum} : uint \{{(.*?)\}};", SVM_TYPES.read_text(), re.S).group(1)
    names = re.findall(r"^\s*(NODE_\w+)", body, re.M)
    return {name: index for index, name in enumerate(names)}


def _exported(idname: str, **settings) -> tuple[str, dict[str, object], dict[str, object]]:
    """The exported spec of one ``idname`` node with ``settings``, its output on an Emission.

    The node's first available output feeds the Emission's Color, so the flattened tree keeps the
    node; the spec is the one of ``export_graph`` whose type is not ``emission``.
    """
    tree = bpy.data.materials.new(f"batch 16b {idname}").node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    node = tree.nodes.new(idname)
    for key, value in settings.items():
        setattr(node, key, value)
    result = next(socket for socket in node.outputs if not socket.is_unavailable)
    tree.links.new(result, emission.inputs["Color"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    nodes, _ = export_graph(flatten_tree(tree))
    (spec,) = [spec for spec in nodes if spec[0] != "emission"]
    return spec


def test_the_three_rows_are_the_vendored_node_definitions() -> None:
    """Mix's row names every Mix class's sockets, Map Range's the union of its two classes' (less
    MapRangeNode's ``Clamp``, an internal default), and Mix RGB's MixNode's."""
    mix = NODE_TABLE["ShaderNodeMix"]
    assert (mix.cycles_type, mix.inputs, mix.outputs) == (
        "mix_float",
        ("Factor", "A", "B"),
        ("Result",),
    )
    for definition, kind in (
        ("MixFloatNode", "mix_float"),
        ("MixVectorNode", "mix_vector"),
        ("MixVectorNonUniformNode", "mix_vector_non_uniform"),
        ("MixColorNode", "mix_color"),
    ):
        assert _definition(definition)[:3] == (kind, ["Factor", "A", "B"], ["Result"])
    float_kind, float_inputs, float_outputs, _ = _definition("MapRangeNode")
    vector_kind, vector_inputs, vector_outputs, _ = _definition("VectorMapRangeNode")
    assert (float_kind, vector_kind) == ("map_range", "vector_map_range")
    assert float_inputs == ["Value", "From Min", "From Max", "To Min", "To Max", "Steps", "Clamp"]
    assert vector_inputs == [
        "Vector",
        "From_Min_FLOAT3",
        "From_Max_FLOAT3",
        "To_Min_FLOAT3",
        "To_Max_FLOAT3",
        "Steps_FLOAT3",
    ]
    map_range = NODE_TABLE["ShaderNodeMapRange"]
    assert map_range.cycles_type == "map_range"
    assert map_range.inputs == tuple(float_inputs[:-1] + vector_inputs)
    assert map_range.outputs == tuple(float_outputs + vector_outputs) == ("Result", "Vector")
    mix_rgb = NODE_TABLE["ShaderNodeMixRGB"]
    assert _definition("MixNode")[:3] == ("mix", ["Fac", "Color1", "Color2"], ["Color"])
    assert (mix_rgb.cycles_type, mix_rgb.inputs, mix_rgb.outputs, mix_rgb.cycles_class) == (
        "mix",
        ("Fac", "Color1", "Color2"),
        ("Color",),
        None,
    )


def test_only_mix_and_map_range_pick_their_class() -> None:
    """Every other row has no ``cycles_class``, so its export is the row's ``cycles_type``."""
    picking = {idname for idname, row in NODE_TABLE.items() if row.cycles_class is not None}
    assert picking == {"ShaderNodeMix", "ShaderNodeMapRange"}


def test_the_blend_types_are_cycles_node_mix_by_name_and_number() -> None:
    """Each RNA ``blend_type`` lowercases onto a NodeEnum name of MixColorNode and MixNode, and that
    name's ``NodeMix`` value is the RNA value, the number upstream casts (shader.cpp:463, :482)."""
    values = _enum_values("NodeMix")
    for idname, definition in (("ShaderNodeMix", "MixColorNode"), ("ShaderNodeMixRGB", "MixNode")):
        enums = _definition(definition)[3]
        node = bpy.data.materials.new(f"blend {idname}").node_tree.nodes.new(idname)
        items = node.bl_rna.properties["blend_type"].enum_items
        assert {item.identifier: enum_name(item.identifier) for item in items} == BLEND_TYPES
        assert set(enums) == set(BLEND_TYPES.values())
        for item in items:
            assert values[enums[enum_name(item.identifier)]] == item.value, item.identifier


def test_the_interpolations_are_cycles_map_range_types_by_name_and_number() -> None:
    """Each RNA ``interpolation_type`` lowercases onto a NodeEnum name of both Map Range classes,
    with the ``NodeMapRangeType`` value of the RNA value (shader.cpp:523, :529)."""
    values = _enum_values("NodeMapRangeType")
    node = bpy.data.materials.new("interpolation").node_tree.nodes.new("ShaderNodeMapRange")
    items = node.bl_rna.properties["interpolation_type"].enum_items
    assert {item.identifier: enum_name(item.identifier) for item in items} == INTERPOLATIONS
    for definition in ("MapRangeNode", "VectorMapRangeNode"):
        enums = _definition(definition)[3]
        assert set(enums) == set(INTERPOLATIONS.values())
        for item in items:
            assert values[enums[enum_name(item.identifier)]] == item.value, item.identifier


@pytest.mark.parametrize(
    ("data_type", "factor_mode", "expected"),
    [
        (
            "FLOAT",
            "UNIFORM",
            ("mix_float", {"use_clamp": True}, {"Factor": 1.0, "A": 0.0, "B": 0.0}),
        ),
        (
            "FLOAT",
            "NON_UNIFORM",
            ("mix_float", {"use_clamp": True}, {"Factor": 1.0, "A": 0.0, "B": 0.0}),
        ),
        (
            "VECTOR",
            "UNIFORM",
            (
                "mix_vector",
                {"use_clamp": True},
                {"Factor": 1.0, "A": (0.0, 0.0, 0.0), "B": (0.0, 0.0, 0.0)},
            ),
        ),
        (
            "VECTOR",
            "NON_UNIFORM",
            (
                "mix_vector_non_uniform",
                {"use_clamp": True},
                {"Factor": (0.5, 0.5, 0.5), "A": (0.0, 0.0, 0.0), "B": (0.0, 0.0, 0.0)},
            ),
        ),
        (
            "RGBA",
            "UNIFORM",
            (
                "mix_color",
                {"use_clamp": True, "blend_type": "mix", "use_clamp_result": False},
                {"Factor": 1.0, "A": (0.5, 0.5, 0.5), "B": (0.5, 0.5, 0.5)},
            ),
        ),
        (
            "RGBA",
            "NON_UNIFORM",
            (
                "mix_color",
                {"use_clamp": True, "blend_type": "mix", "use_clamp_result": False},
                {"Factor": 1.0, "A": (0.5, 0.5, 0.5), "B": (0.5, 0.5, 0.5)},
            ),
        ),
    ],
)
def test_each_mix_data_type_and_factor_mode_exports_its_class(
    data_type: str, factor_mode: str, expected: tuple
) -> None:
    """``data_type`` and ``factor_mode`` pick the class (shader.cpp:467-493); NON_UNIFORM matters
    for VECTOR only. The defaults are Blender's socket defaults of the available sockets: a fresh
    bpy 5.2.2 Mix stores ``Factor_Float`` = 1.0 and ``Factor_Vector`` = (0.5, 0.5, 0.5) (N16b's
    probe of ``node.inputs``), not Cycles' 0.5 default of ``Factor``."""
    assert _exported("ShaderNodeMix", data_type=data_type, factor_mode=factor_mode) == expected


@pytest.mark.parametrize("data_type", ["FLOAT", "VECTOR", "RGBA"])
def test_clamp_factor_off_reaches_use_clamp(data_type: str) -> None:
    """``clamp_factor`` off is ``use_clamp`` False in every class.

    shader.cpp:471, :476, :484 and :489 set it in the four classes.
    """
    _, parameters, _ = _exported("ShaderNodeMix", data_type=data_type, clamp_factor=False)
    assert parameters["use_clamp"] is False
    vector_non_uniform = _exported(
        "ShaderNodeMix", data_type="VECTOR", factor_mode="NON_UNIFORM", clamp_factor=False
    )
    assert vector_non_uniform[:2] == ("mix_vector_non_uniform", {"use_clamp": False})


def test_clamp_result_reaches_the_colour_class_only() -> None:
    """``clamp_result`` is ``use_clamp_result`` of MixColorNode (shader.cpp:485), and no other class
    has the member."""
    on = _exported("ShaderNodeMix", data_type="RGBA", clamp_result=True)
    assert on[1] == {"use_clamp": True, "blend_type": "mix", "use_clamp_result": True}
    assert _exported("ShaderNodeMix", data_type="FLOAT", clamp_result=True)[1] == {
        "use_clamp": True
    }
    assert _exported("ShaderNodeMix", data_type="VECTOR", clamp_result=True)[1] == {
        "use_clamp": True
    }


@pytest.mark.parametrize(("blend", "name"), sorted(BLEND_TYPES.items()))
def test_each_blend_type_reaches_mix_color_and_mix_rgb(blend: str, name: str) -> None:
    """One test per ``blend_type``: Mix's ``blend_type`` and Mix RGB's ``mix_type`` are its name;
    a FLOAT Mix ignores it (MixFloatNode has no such member)."""
    assert _exported("ShaderNodeMix", data_type="RGBA", blend_type=blend)[1] == {
        "use_clamp": True,
        "blend_type": name,
        "use_clamp_result": False,
    }
    assert _exported("ShaderNodeMix", data_type="FLOAT", blend_type=blend)[1] == {"use_clamp": True}
    assert _exported("ShaderNodeMixRGB", blend_type=blend) == (
        "mix",
        {"mix_type": name, "use_clamp": False},
        {"Fac": 0.5, "Color1": (0.5, 0.5, 0.5), "Color2": (0.5, 0.5, 0.5)},
    )


def test_mix_rgb_use_clamp_reaches_its_parameter() -> None:
    """Mix RGB's ``use_clamp`` is MixNode's ``use_clamp`` (shader.cpp:464)."""
    assert _exported("ShaderNodeMixRGB", use_clamp=True)[1] == {
        "mix_type": "mix",
        "use_clamp": True,
    }


# The defaults of a fresh Map Range in each class: the float sockets of MapRangeNode.inc and the
# vector sockets of VectorMapRangeNode.inc, as Blender stores them; Steps only in STEPPED (the
# socket is unavailable otherwise, so no default is exported).
FLOAT_DEFAULTS = {"Value": 1.0, "From Min": 0.0, "From Max": 1.0, "To Min": 0.0, "To Max": 1.0}
VECTOR_DEFAULTS = {
    "Vector": (0.0, 0.0, 0.0),
    "From_Min_FLOAT3": (0.0, 0.0, 0.0),
    "From_Max_FLOAT3": (1.0, 1.0, 1.0),
    "To_Min_FLOAT3": (0.0, 0.0, 0.0),
    "To_Max_FLOAT3": (1.0, 1.0, 1.0),
}


@pytest.mark.parametrize(("interpolation", "name"), sorted(INTERPOLATIONS.items()))
@pytest.mark.parametrize("clamp", [True, False])
def test_each_map_range_setting_exports_its_class(
    interpolation: str, name: str, clamp: bool
) -> None:
    """Each ``interpolation_type`` and ``clamp`` in both data types (shader.cpp:518-532).

    FLOAT: ``map_range``, with ``range_type`` a parameter and ``Clamp`` the internal default
    appended after the socket defaults. FLOAT_VECTOR: ``vector_map_range``, with ``range_type``
    and ``use_clamp`` parameters. STEPPED makes Steps available, so its default is exported.
    """
    stepped = interpolation == "STEPPED"
    float_defaults = {**FLOAT_DEFAULTS, **({"Steps": 4.0} if stepped else {}), "Clamp": clamp}
    assert _exported(
        "ShaderNodeMapRange", data_type="FLOAT", interpolation_type=interpolation, clamp=clamp
    ) == ("map_range", {"range_type": name}, float_defaults)
    vector_defaults = {**VECTOR_DEFAULTS, **({"Steps_FLOAT3": (4.0, 4.0, 4.0)} if stepped else {})}
    assert _exported(
        "ShaderNodeMapRange",
        data_type="FLOAT_VECTOR",
        interpolation_type=interpolation,
        clamp=clamp,
    ) == ("vector_map_range", {"range_type": name, "use_clamp": clamp}, vector_defaults)


def test_the_socket_names_are_the_cycles_names() -> None:
    """Each Blender identifier of the three nodes maps onto its Cycles name.

    The ladders are shader.cpp:1212-1323's.
    """
    expected = {
        ("ShaderNodeMix", "Factor_Float", "in"): "Factor",
        ("ShaderNodeMix", "Factor_Vector", "in"): "Factor",
        ("ShaderNodeMix", "A_Float", "in"): "A",
        ("ShaderNodeMix", "B_Float", "in"): "B",
        ("ShaderNodeMix", "A_Vector", "in"): "A",
        ("ShaderNodeMix", "B_Vector", "in"): "B",
        ("ShaderNodeMix", "A_Color", "in"): "A",
        ("ShaderNodeMix", "B_Color", "in"): "B",
        ("ShaderNodeMix", "Result_Float", "out"): "Result",
        ("ShaderNodeMix", "Result_Vector", "out"): "Result",
        ("ShaderNodeMix", "Result_Color", "out"): "Result",
        ("ShaderNodeMapRange", "Value", "in"): "Value",
        ("ShaderNodeMapRange", "From Min", "in"): "From Min",
        ("ShaderNodeMapRange", "From Max", "in"): "From Max",
        ("ShaderNodeMapRange", "To Min", "in"): "To Min",
        ("ShaderNodeMapRange", "To Max", "in"): "To Max",
        ("ShaderNodeMapRange", "Steps", "in"): "Steps",
        ("ShaderNodeMapRange", "Vector", "in"): "Vector",
        ("ShaderNodeMapRange", "From_Min_FLOAT3", "in"): "From_Min_FLOAT3",
        ("ShaderNodeMapRange", "From_Max_FLOAT3", "in"): "From_Max_FLOAT3",
        ("ShaderNodeMapRange", "To_Min_FLOAT3", "in"): "To_Min_FLOAT3",
        ("ShaderNodeMapRange", "To_Max_FLOAT3", "in"): "To_Max_FLOAT3",
        ("ShaderNodeMapRange", "Steps_FLOAT3", "in"): "Steps_FLOAT3",
        ("ShaderNodeMapRange", "Result", "out"): "Result",
        ("ShaderNodeMapRange", "Vector", "out"): "Vector",
        ("ShaderNodeMixRGB", "Fac", "in"): "Fac",
        ("ShaderNodeMixRGB", "Color1", "in"): "Color1",
        ("ShaderNodeMixRGB", "Color2", "in"): "Color2",
        ("ShaderNodeMixRGB", "Color", "out"): "Color",
    }
    for (idname, identifier, side), cycles in expected.items():
        assert socket_name(idname, identifier, side) == cycles, (idname, identifier, side)
    # Rotation sockets (geometry nodes only) have no Cycles name, as upstream's ladder gives none.
    assert socket_name("ShaderNodeMix", "A_Rotation", "in") is None
    assert socket_name("ShaderNodeMix", "Result_Rotation", "out") is None


def _load_batch_module():
    """``golden_batch_16b_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_16b_scenes", BATCH_MODULE)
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


# The exact (nodes, links) of each golden scene, in the flattened order.
GENERATED = ("texture_coordinate", {"from_dupli": False}, {})
NORMAL = ("vector_math", {"math_type": "normalize"}, {})
SEPARATE = ("separate_xyz", {}, {})
COMBINE = ("combine_xyz", {}, {})
EMISSION = ("emission", {}, {"Strength": 0.5})


def _on_unit_generated(spec: tuple, to_input: str, output: str) -> tuple[list, list]:
    """A scene whose node ``spec`` reads N (Generated normalised) at ``to_input``."""
    return (
        [spec, GENERATED, NORMAL, EMISSION],
        [
            (1, "Generated", 2, "Vector1"),
            (2, "Vector", 0, to_input),
            (0, output, 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    )


def _on_generated(spec: tuple) -> tuple[list, list]:
    """A scene whose Mix ``spec`` reads Generated at A."""
    return (
        [GENERATED, spec, EMISSION],
        [(0, "Generated", 1, "A"), (1, "Result", 2, "Color"), (2, "Emission", -1, "Surface")],
    )


def _on_xyx(spec: tuple, to_input: str, from_output: tuple[int, str], output: str):
    """A Map Range scene: Generated split into x and (x, y, x), ``spec`` reading one of them."""
    return (
        [GENERATED, SEPARATE, COMBINE, spec, EMISSION],
        [
            (0, "Generated", 1, "Vector"),
            (1, "X", 2, "X"),
            (1, "Y", 2, "Y"),
            (1, "X", 2, "Z"),
            (*from_output, 3, to_input),
            (3, output, 4, "Color"),
            (4, "Emission", -1, "Surface"),
        ],
    )


MAP_FLOAT = {"From Min": 0.25, "From Max": 0.75, "To Min": 0.375, "To Max": 0.625}
MAP_VECTOR = {
    "From_Min_FLOAT3": (0.25, 0.0, 0.5),
    "From_Max_FLOAT3": (0.75, 1.0, 1.0),
    "To_Min_FLOAT3": (0.375, 0.25, 0.25),
    "To_Max_FLOAT3": (0.625, 0.75, 0.5),
}


def _map_float(name: str, clamp: bool = True) -> tuple[list, list]:
    """A float Map Range reading X. The scene's Combine XYZ feeds nothing, so the output does
    not reach it, and Cycles' ShaderGraph::clean removes it (shader_graph.cpp:801-860)."""
    steps = {"Steps": 3.0} if name == "stepped" else {}
    spec = ("map_range", {"range_type": name}, {**MAP_FLOAT, **steps, "Clamp": clamp})
    return (
        [GENERATED, SEPARATE, spec, EMISSION],
        [
            (0, "Generated", 1, "Vector"),
            (1, "X", 2, "Value"),
            (2, "Result", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    )


def _map_vector(name: str, clamp: bool = True) -> tuple[list, list]:
    steps = {"Steps_FLOAT3": (3.0, 3.0, 3.0)} if name == "stepped" else {}
    spec = ("vector_map_range", {"range_type": name, "use_clamp": clamp}, {**MAP_VECTOR, **steps})
    return _on_xyx(spec, "Vector", (2, "Vector"), "Vector")


def _mix_color(name: str) -> tuple[list, list]:
    spec = (
        "mix_color",
        {"use_clamp": True, "blend_type": name, "use_clamp_result": True},
        {"Factor": 0.75, "B": (0.25, 0.5, 0.75)},
    )
    return _on_unit_generated(spec, "A", "Result")


EXPECTED_EXPORTS = {
    "mix_float_scene": _on_generated(
        ("mix_float", {"use_clamp": True}, {"Factor": 0.25, "B": 1.0})
    ),
    "mix_float_unclamped_factor_scene": _on_generated(
        ("mix_float", {"use_clamp": False}, {"Factor": 1.5, "B": 0.75})
    ),
    "mix_vector_scene": _on_unit_generated(
        ("mix_vector", {"use_clamp": True}, {"Factor": 0.25, "B": (1.0, 0.0, 0.5)}), "A", "Result"
    ),
    "mix_vector_non_uniform_scene": _on_unit_generated(
        (
            "mix_vector_non_uniform",
            {"use_clamp": True},
            {"Factor": (0.25, 0.5, 0.75), "B": (0.0, 1.0, 0.5)},
        ),
        "A",
        "Result",
    ),
    **{f"mix_color_{name}_scene": _mix_color(name) for name in BLEND_TYPES.values()},
    "mix_color_unclamped_factor_scene": _on_unit_generated(
        (
            "mix_color",
            {"use_clamp": False, "blend_type": "mix", "use_clamp_result": False},
            {"Factor": 1.5, "B": (0.5, 0.5, 0.5)},
        ),
        "A",
        "Result",
    ),
    "mix_rgb_scene": _on_unit_generated(
        (
            "mix",
            {"mix_type": "mix", "use_clamp": False},
            {"Fac": 0.25, "Color2": (0.25, 0.5, 0.75)},
        ),
        "Color1",
        "Color",
    ),
    "mix_rgb_overlay_clamp_scene": _on_unit_generated(
        (
            "mix",
            {"mix_type": "overlay", "use_clamp": True},
            {"Fac": 0.25, "Color2": (0.25, 0.5, 0.75)},
        ),
        "Color1",
        "Color",
    ),
    "map_range_linear_scene": _map_float("linear"),
    "map_range_linear_unclamped_scene": _map_float("linear", clamp=False),
    "map_range_stepped_scene": _map_float("stepped"),
    "map_range_smoothstep_scene": _map_float("smoothstep"),
    "map_range_smootherstep_scene": _map_float("smootherstep"),
    "vector_map_range_linear_scene": _map_vector("linear"),
    "vector_map_range_linear_unclamped_scene": _map_vector("linear", clamp=False),
    "vector_map_range_stepped_scene": _map_vector("stepped"),
    "vector_map_range_smoothstep_scene": _map_vector("smoothstep"),
    "vector_map_range_smootherstep_scene": _map_vector("smootherstep"),
}


@pytest.mark.parametrize("scene", sorted(EXPECTED_EXPORTS))
def test_each_golden_scene_exports_these_lists(tmp_path: Path, scene: str) -> None:
    """Each builder of golden_batch_16b_scenes.py (the gaps' too) exports exactly its lists."""
    tree = _reloaded_tree(tmp_path, getattr(_load_batch_module(), scene))
    assert export_graph(flatten_tree(tree)) == EXPECTED_EXPORTS[scene]
