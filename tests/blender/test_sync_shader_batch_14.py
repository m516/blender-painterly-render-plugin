# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 14 (V1X-N14): the rows of Gradient, Checker, Brick, Magic and Wave, and their exports.

Each row is checked against its vendored node definition (read from ``third_party/``, never
written), each Blender socket identifier against the row, each enum against Blender's own RNA enum,
and each golden-scene builder of ``tests/blender_it/golden_batch_14_scenes.py`` against its exported
lists. Every enum value and every non-default parameter has its own export test, so a getter or
mapping mutant dies in one named test. Every expected value is a literal compared with exact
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
from painterly.sync.shader.node_table import (
    _WAVE_PROFILE_NAMES,
    NODE_TABLE,
    _brick_parameters,
    _gradient_parameters,
    _magic_parameters,
    _wave_parameters,
    enum_name,
)

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_14_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'\.insert\("([a-z0-9_]+)"')

# The five rows: idname -> (definition file, Cycles type name).
ROWS = {
    "ShaderNodeTexGradient": ("GradientTextureNode", "gradient_texture"),
    "ShaderNodeTexChecker": ("CheckerTextureNode", "checker_texture"),
    "ShaderNodeTexBrick": ("BrickTextureNode", "brick_texture"),
    "ShaderNodeTexMagic": ("MagicTextureNode", "magic_texture"),
    "ShaderNodeTexWave": ("WaveTextureNode", "wave_texture"),
}

# The RNA identifiers of each enum (bpy 5.2.2), as the tests' literals.
GRADIENT_TYPES = [
    "LINEAR",
    "QUADRATIC",
    "EASING",
    "DIAGONAL",
    "SPHERICAL",
    "QUADRATIC_SPHERE",
    "RADIAL",
]
WAVE_ENUMS = {
    "wave_type": ["BANDS", "RINGS"],
    "bands_direction": ["X", "Y", "Z", "DIAGONAL"],
    "rings_direction": ["X", "Y", "Z", "SPHERICAL"],
    "wave_profile": ["SIN", "SAW", "TRI"],
}

# The Emission and Output wiring every golden scene shares (node indices 0, 1, 2 of the export).
TEXCOORD = ("texture_coordinate", {"from_dupli": False}, {})
EMISSION = ("emission", {}, {"Strength": 0.5})
LINKS = [
    (0, "Generated", 1, "Vector"),
    (1, "Color", 2, "Color"),
    (2, "Emission", -1, "Surface"),
]
# The Blender enum property of each Wave parameter, and its key in the exported parameters.
EXPORT_KEY = {
    "wave_type": "wave_type",
    "bands_direction": "bands_direction",
    "rings_direction": "rings_direction",
    "wave_profile": "profile",
}
# Wave's sockets at the golden scenes' defaults, which the export carries whatever the enums are.
WAVE_DEFAULTS = {
    "Scale": 1.0,
    "Distortion": 0.0,
    "Detail": 2.0,
    "Detail Scale": 1.0,
    "Detail Roughness": 0.5,
    "Phase Offset": 0.0,
}


def _load_batch_module():
    """``golden_batch_14_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_14_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BATCH = _load_batch_module()


def _reloaded_tree(tmp_path: Path, builder) -> bpy.types.NodeTree:
    """Build a golden-scene builder's scene, write its material, load it back and return its tree.

    The round trip makes the expected values a ``.blend``'s (BRIEF.md:233), as B8's export tests do.
    """
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0].node_tree


def _definition(name: str) -> tuple[str, list[str], list[str], list[str]]:
    """A vendored definition: (Cycles type, input names, output names, ``.insert`` enum names)."""
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    return (
        NODE_TYPE.search(text).group(1),
        SOCKET_IN.findall(text),
        SOCKET_OUT.findall(text),
        ENUM_INSERT.findall(text),
    )


def _rna_identifiers(node: bpy.types.Node, prop: str) -> list[str]:
    """The RNA identifiers of one enum property of ``node``, in Blender's order."""
    return [item.identifier for item in node.bl_rna.properties[prop].enum_items]


def test_the_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type, the linkable inputs and the outputs of its definition."""
    for idname, (definition, cycles) in ROWS.items():
        kind, inputs, outputs, _ = _definition(definition)
        assert kind == cycles
        row = NODE_TABLE[idname]
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)


def test_the_blender_sockets_are_the_row_names() -> None:
    """Blender's socket identifiers of the five nodes are the rows' Cycles names, in order.

    The one rename is the output ``Factor`` of Blender, whose identifier ``Fac`` is Cycles' name.
    """
    tree = bpy.data.materials.new("socket guard").node_tree
    for idname in ROWS:
        node = tree.nodes.new(idname)
        row = NODE_TABLE[idname]
        assert [socket.identifier for socket in node.inputs] == list(row.inputs)
        assert [socket.identifier for socket in node.outputs] == list(row.outputs)
        assert [socket.name for socket in node.outputs] == ["Color", "Factor"]
        tree.nodes.remove(node)


def test_the_enum_items_are_the_cycles_node_enums() -> None:
    """Every RNA enum of the batch maps onto a NodeEnum name of its definition (Blender's order).

    Gradient's and Wave's enums are their identifiers lowercased, except Wave's SIN (``sine``).
    """
    node = bpy.data.materials.new("enum guard").node_tree.nodes.new("ShaderNodeTexGradient")
    assert _rna_identifiers(node, "gradient_type") == GRADIENT_TYPES
    _, _, _, gradient_names = _definition("GradientTextureNode")
    assert {enum_name(i) for i in GRADIENT_TYPES} == set(gradient_names)

    wave = bpy.data.materials.new("enum guard wave").node_tree.nodes.new("ShaderNodeTexWave")
    for prop, identifiers in WAVE_ENUMS.items():
        assert _rna_identifiers(wave, prop) == identifiers
    assert _WAVE_PROFILE_NAMES == {"SIN": "sine", "SAW": "saw", "TRI": "tri"}
    _, _, _, wave_names = _definition("WaveTextureNode")
    mapped = {enum_name(i) for i in WAVE_ENUMS["wave_type"] + WAVE_ENUMS["bands_direction"]}
    mapped |= {enum_name(i) for i in WAVE_ENUMS["rings_direction"]} | set(
        _WAVE_PROFILE_NAMES.values()
    )
    assert mapped <= set(wave_names)


# --- The golden-scene exports (one per builder) ---------------------------------------------------


def test_the_gradient_scene_exports_these_lists(tmp_path: Path) -> None:
    """gradient: Generated into an Easing Gradient, whose Color is the Emission's Color."""
    tree = _reloaded_tree(tmp_path, BATCH.gradient_scene)
    assert export_graph(flatten_tree(tree)) == (
        [TEXCOORD, ("gradient_texture", {"gradient_type": "easing"}, {}), EMISSION],
        LINKS,
    )


def test_the_checker_scene_exports_these_lists(tmp_path: Path) -> None:
    """checker: Generated into a Checker of Scale 3 and two colours; Color into the Emission."""
    tree = _reloaded_tree(tmp_path, BATCH.checker_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            TEXCOORD,
            (
                "checker_texture",
                {},
                {"Color1": (0.75, 0.5, 0.25), "Color2": (0.125, 0.25, 0.5), "Scale": 3.0},
            ),
            EMISSION,
        ],
        LINKS,
    )


def test_the_brick_scene_exports_these_lists(tmp_path: Path) -> None:
    """brick: Generated into a Brick with hard mortar, offset and squash; Color into Emission."""
    tree = _reloaded_tree(tmp_path, BATCH.brick_scene)
    assert export_graph(flatten_tree(tree)) == (
        [
            TEXCOORD,
            (
                "brick_texture",
                {"offset": 0.25, "offset_frequency": 3, "squash": 0.5, "squash_frequency": 3},
                {
                    "Color1": (0.75, 0.5, 0.25),
                    "Color2": (0.125, 0.25, 0.5),
                    "Mortar": (0.5, 0.5, 0.5),
                    "Scale": 4.0,
                    "Mortar Size": 0.0625,
                    "Mortar Smooth": 0.0,
                    "Bias": 0.0,
                    "Brick Width": 0.5,
                    "Row Height": 0.25,
                },
            ),
            EMISSION,
        ],
        LINKS,
    )


def test_the_magic_scene_exports_these_lists(tmp_path: Path) -> None:
    """magic: Generated into a Magic of Depth 3 and Scale 4, Distortion at its default 1."""
    tree = _reloaded_tree(tmp_path, BATCH.magic_scene)
    assert export_graph(flatten_tree(tree)) == (
        [TEXCOORD, ("magic_texture", {"depth": 3}, {"Scale": 4.0, "Distortion": 1.0}), EMISSION],
        LINKS,
    )


def test_the_wave_scene_exports_these_lists(tmp_path: Path) -> None:
    """wave: Bands along the Diagonal with the Triangle profile, Scale 1."""
    tree = _reloaded_tree(tmp_path, BATCH.wave_scene)
    parameters = {
        "wave_type": "bands",
        "bands_direction": "diagonal",
        "rings_direction": "x",
        "profile": "tri",
    }
    assert export_graph(flatten_tree(tree)) == (
        [TEXCOORD, ("wave_texture", parameters, WAVE_DEFAULTS), EMISSION],
        LINKS,
    )


def test_the_wave_rings_scene_exports_these_lists(tmp_path: Path) -> None:
    """wave_rings: Rings around the origin with the Spherical direction and the Sawtooth profile."""
    tree = _reloaded_tree(tmp_path, BATCH.wave_rings_scene)
    parameters = {
        "wave_type": "rings",
        "bands_direction": "x",
        "rings_direction": "spherical",
        "profile": "saw",
    }
    assert export_graph(flatten_tree(tree)) == (
        [TEXCOORD, ("wave_texture", parameters, WAVE_DEFAULTS), EMISSION],
        LINKS,
    )


def test_the_checker_row_has_no_parameter() -> None:
    """Every member of Checker is a socket (CheckerTextureNode.inc:7-13), so the row has none."""
    assert NODE_TABLE["ShaderNodeTexChecker"].parameters is None


# --- Per enum value: the export of a golden tree with one enum changed ----------------------------


@pytest.mark.parametrize("identifier", GRADIENT_TYPES)
def test_the_gradient_type_exports_each_enum_value(tmp_path: Path, identifier: str) -> None:
    """Each of Gradient's seven types exports as its Cycles NodeEnum name (lowercase identifier)."""
    tree = _reloaded_tree(tmp_path, BATCH.gradient_scene)
    tree.nodes["gradient"].gradient_type = identifier
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes[1] == ("gradient_texture", {"gradient_type": identifier.lower()}, {})
    assert links == LINKS


@pytest.mark.parametrize(
    ("prop", "identifier", "cycles_name"),
    [
        ("wave_type", "BANDS", "bands"),
        ("wave_type", "RINGS", "rings"),
        ("bands_direction", "X", "x"),
        ("bands_direction", "Y", "y"),
        ("bands_direction", "Z", "z"),
        ("bands_direction", "DIAGONAL", "diagonal"),
        ("rings_direction", "X", "x"),
        ("rings_direction", "Y", "y"),
        ("rings_direction", "Z", "z"),
        ("rings_direction", "SPHERICAL", "spherical"),
        ("wave_profile", "SIN", "sine"),
        ("wave_profile", "SAW", "saw"),
        ("wave_profile", "TRI", "tri"),
    ],
)
def test_the_wave_enums_export_each_value(
    tmp_path: Path, prop: str, identifier: str, cycles_name: str
) -> None:
    """Each Wave enum value exports under its NodeEnum name; the other enums keep the golden's."""
    tree = _reloaded_tree(tmp_path, BATCH.wave_scene)
    setattr(tree.nodes["wave"], prop, identifier)
    nodes, _ = export_graph(flatten_tree(tree))
    expected = {
        "wave_type": "bands",
        "bands_direction": "diagonal",
        "rings_direction": "x",
        "profile": "tri",
    }
    expected[EXPORT_KEY[prop]] = cycles_name
    assert nodes[1] == ("wave_texture", expected, WAVE_DEFAULTS)


def test_the_wave_profile_names_are_the_definition_names() -> None:
    """The profile's three Cycles names are NodeEnum names of WaveTextureNode.inc (SIN: sine)."""
    _, _, _, names = _definition("WaveTextureNode")
    assert {_WAVE_PROFILE_NAMES[p] for p in WAVE_ENUMS["wave_profile"]} <= set(names)


# --- Per non-default parameter --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("prop", "value", "key"),
    [
        ("offset", 0.75, "offset"),
        ("offset_frequency", 5, "offset_frequency"),
        ("squash", 0.25, "squash"),
        ("squash_frequency", 5, "squash_frequency"),
    ],
)
def test_the_brick_parameters_export_each_non_default_value(
    tmp_path: Path, prop: str, value: float | int, key: str
) -> None:
    """Each of Brick's four parameters exports the value set on the node (not the golden's)."""
    tree = _reloaded_tree(tmp_path, BATCH.brick_scene)
    setattr(tree.nodes["brick"], prop, value)
    nodes, _ = export_graph(flatten_tree(tree))
    expected = {"offset": 0.25, "offset_frequency": 3, "squash": 0.5, "squash_frequency": 3}
    expected[key] = value
    assert nodes[1][1] == expected


@pytest.mark.parametrize("depth", [0, 7])
def test_the_magic_depth_exports_each_value(tmp_path: Path, depth: int) -> None:
    """Magic's Depth exports the node's ``turbulence_depth``, not the golden's 3."""
    tree = _reloaded_tree(tmp_path, BATCH.magic_scene)
    tree.nodes["magic"].turbulence_depth = depth
    nodes, _ = export_graph(flatten_tree(tree))
    assert nodes[1] == ("magic_texture", {"depth": depth}, {"Scale": 4.0, "Distortion": 1.0})


def test_the_brick_and_magic_parameters_are_read_from_rna() -> None:
    """Brick's and Magic's getters read their own RNA, at the defaults and after a set."""
    tree = bpy.data.materials.new("param guard brick").node_tree
    brick = tree.nodes.new("ShaderNodeTexBrick")
    assert _brick_parameters(brick) == {
        "offset": 0.5,
        "offset_frequency": 2,
        "squash": 1.0,
        "squash_frequency": 2,
    }
    magic = tree.nodes.new("ShaderNodeTexMagic")
    assert _magic_parameters(magic) == {"depth": 2}
    magic.turbulence_depth = 7
    assert _magic_parameters(magic) == {"depth": 7}


def test_the_gradient_and_wave_getters_read_their_own_enums() -> None:
    """The getters return the node's enum mapped by name, for the node's current value."""
    tree = bpy.data.materials.new("getter guard").node_tree
    gradient = tree.nodes.new("ShaderNodeTexGradient")
    gradient.gradient_type = "RADIAL"
    assert _gradient_parameters(gradient) == {"gradient_type": "radial"}
    wave = tree.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "RINGS"
    wave.bands_direction = "Z"
    wave.rings_direction = "SPHERICAL"
    wave.wave_profile = "SIN"
    assert _wave_parameters(wave) == {
        "wave_type": "rings",
        "bands_direction": "z",
        "rings_direction": "spherical",
        "profile": "sine",
    }
