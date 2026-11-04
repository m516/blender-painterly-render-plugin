# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 1 (N1): the four rows of Value, RGB, Math and Vector Math on bpy 5.2.2.

The rows are checked against the vendored node definitions (read from ``third_party/`` and never
written), the two enums against bpy's ``operation`` enum, and each of the four golden scenes of
``tests/blender_it/golden_batch_01_scenes.py`` against its exported lists. Every expected value is a
literal compared with exact equality.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import bpy
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, enum_name

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_01_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"([^;]*);')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'type_enum\.insert\("([a-z0-9_]+)"')
# The parameters a caller sets: SOCKET_FLOAT/COLOR (not IN/OUT), SOCKET_ENUM and SOCKET_BOOLEAN.
PARAMETER = re.compile(r"SOCKET_(?:FLOAT|COLOR|ENUM|BOOLEAN)\(\s*(\w+)\s*,")

# The four batch-1 rows and their vendored definitions (NODE_TABLE; ValueNode.inc etc.).
DEFINITIONS = {
    "ShaderNodeValue": "ValueNode",
    "ShaderNodeRGB": "ColorNode",
    "ShaderNodeMath": "MathNode",
    "ShaderNodeVectorMath": "VectorMathNode",
}
# The Cycles type, the linkable inputs and the outputs of each row, measured on bpy 5.2.2 (step 1).
EXPECTED_ROWS = {
    "ShaderNodeValue": ("value", [], ["Value"]),
    "ShaderNodeRGB": ("color", [], ["Color"]),
    "ShaderNodeMath": ("math", ["Value1", "Value2", "Value3"], ["Value"]),
    "ShaderNodeVectorMath": (
        "vector_math",
        ["Vector1", "Vector2", "Vector3", "Scale"],
        ["Value", "Vector"],
    ),
}


def _text(name: str) -> str:
    """The text of a vendored node definition."""
    return (NODE_DEFINE / f"{name}.inc").read_text()


def _load_batch_module():
    """``golden_batch_01_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_01_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _export_built(tmp_path, builder) -> tuple[list, list]:
    """Build a golden scene, write its material to ``tmp_path``, load it back and export its tree.

    The round trip makes the expected values a ``.blend``'s (BRIEF.md:233), as B8's export tests do.
    """
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return export_graph(flatten_tree(target.materials[0].node_tree))


def test_the_four_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type and the linkable sockets of its vendored definition.

    The definitions declare more members than the rows name: Math and Vector Math also declare
    their enum and boolean (``math_type``, ``use_clamp``), and Value and RGB their ``value``
    parameter. Those are not ``SOCKET_IN_``/``SOCKET_OUT_`` and so are not linkable; the getters in
    the table cover them, and the parameter names are pinned here so a vendored change shows.
    """
    expected_parameters = {
        "ValueNode": ["value"],
        "ColorNode": ["value"],
        "MathNode": ["math_type", "use_clamp"],
        "VectorMathNode": ["math_type"],
    }
    for idname, (cycles, inputs, outputs) in EXPECTED_ROWS.items():
        definition = DEFINITIONS[idname]
        text = _text(definition)
        assert NODE_TYPE.search(text).group(1) == cycles
        assert [socket for socket, _ in SOCKET_IN.findall(text)] == inputs
        assert SOCKET_OUT.findall(text) == outputs
        assert PARAMETER.findall(text) == expected_parameters[definition]
        row = NODE_TABLE[idname]
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)


def test_the_math_and_vector_math_enums_are_cycles_node_enum_names() -> None:
    """Bpy's 41 Math and 30 Vector Math operations map one-to-one onto their NodeEnum names."""
    counts = {"ShaderNodeMath": 41, "ShaderNodeVectorMath": 30}
    for idname, definition in (
        ("ShaderNodeMath", "MathNode"),
        ("ShaderNodeVectorMath", "VectorMathNode"),
    ):
        names = ENUM_INSERT.findall(_text(definition))
        node = bpy.data.materials.new(f"enum {idname}").node_tree.nodes.new(idname)
        identifiers = [item.identifier for item in node.bl_rna.properties["operation"].enum_items]
        assert len(identifiers) == counts[idname]
        assert len(names) == counts[idname]
        assert sorted(enum_name(identifier) for identifier in identifiers) == sorted(names)
    assert enum_name("FRACT") == "fraction"
    assert enum_name("INVERSE_SQRT") == "inversesqrt"
    assert enum_name("SMOOTH_MIN") == "smoothmin"
    assert enum_name("SMOOTH_MAX") == "smoothmax"
    assert enum_name("ADD") == "add"


def test_the_value_scene_exports_these_lists(tmp_path) -> None:
    """value_scene: Value 0.25 times Generated's x, exported as B6's two lists (step 5)."""
    nodes, links = _export_built(tmp_path, _load_batch_module().value_scene)
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("value", {"value": 0.25}, {}),
            ("math", {"math_type": "multiply", "use_clamp": False}, {}),
            ("emission", {}, {"Color": (1.0, 1.0, 1.0)}),
        ],
        [
            (0, "Generated", 2, "Value2"),
            (1, "Value", 2, "Value1"),
            (2, "Value", 3, "Strength"),
            (3, "Emission", -1, "Surface"),
        ],
    )


def test_the_rgb_scene_exports_these_lists(tmp_path) -> None:
    """rgb_scene: the RGB colour times Generated, the RGBA's first three floats (step 5)."""
    nodes, links = _export_built(tmp_path, _load_batch_module().rgb_scene)
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("color", {"value": (0.25, 0.5, 0.75)}, {}),
            ("vector_math", {"math_type": "multiply"}, {}),
            ("emission", {}, {"Strength": 1.0}),
        ],
        [
            (1, "Color", 2, "Vector1"),
            (0, "Generated", 2, "Vector2"),
            (2, "Vector", 3, "Color"),
            (3, "Emission", -1, "Surface"),
        ],
    )


def test_the_math_scene_exports_these_lists(tmp_path) -> None:
    """math_scene: MULTIPLY_ADD exports the constant 0.25 (Value2) and Blender's 0.5 (Value3)."""
    nodes, links = _export_built(tmp_path, _load_batch_module().math_scene)
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            (
                "math",
                {"math_type": "multiply_add", "use_clamp": False},
                {"Value2": 0.25, "Value3": 0.5},
            ),
            ("emission", {}, {"Color": (1.0, 1.0, 1.0)}),
        ],
        [
            (0, "Generated", 1, "Value1"),
            (1, "Value", 2, "Strength"),
            (2, "Emission", -1, "Surface"),
        ],
    )


def test_the_vector_math_scene_exports_these_lists(tmp_path) -> None:
    """vector_math_scene: DOT_PRODUCT with the constant Vector2 (0.5, 0.25, 0.125) (step 5)."""
    nodes, links = _export_built(tmp_path, _load_batch_module().vector_math_scene)
    assert (nodes, links) == (
        [
            ("texture_coordinate", {"from_dupli": False}, {}),
            ("vector_math", {"math_type": "dot_product"}, {"Vector2": (0.5, 0.25, 0.125)}),
            ("emission", {}, {"Color": (1.0, 1.0, 1.0)}),
        ],
        [
            (0, "Generated", 1, "Vector1"),
            (1, "Value", 2, "Strength"),
            (2, "Emission", -1, "Surface"),
        ],
    )


def test_the_math_getter_reads_a_non_default_operation_and_clamp() -> None:
    """TESTS-2: the Math row's getter reads ``use_clamp`` and ``operation``, not their defaults.

    A fresh Math node is ADD without clamp, so a getter that ignored ``use_clamp`` (returning False)
    would pass the batch's other tests. Here the node is MULTIPLY_ADD with clamp on, and the getter
    must return both.
    """
    material = bpy.data.materials.new("n1 math getter")
    try:
        tree = material.node_tree
        tree.nodes.clear()
        node = tree.nodes.new("ShaderNodeMath")
        node.operation = "MULTIPLY_ADD"
        node.use_clamp = True
        assert NODE_TABLE["ShaderNodeMath"].parameters(node) == {
            "math_type": "multiply_add",
            "use_clamp": True,
        }
    finally:
        bpy.data.materials.remove(material)
