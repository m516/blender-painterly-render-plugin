# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 13 (V1X-N13): the rows of Noise, White Noise and Voronoi on bpy 5.2.2.

The three rows are checked against their vendored node definitions (read from ``third_party/`` and
never written), every enum against Blender's own RNA enum items and against the definition's
``NodeEnum`` names, each parameter getter against every value, and the exports of the thirteen
golden scenes of ``tests/blender_it/golden_batch_13_scenes.py`` against literals. Every expected
value is a literal compared with exact equality; no tolerance appears.

The literals of the scene exports were read from ``export_graph`` on bpy 5.2.2 (the probe of
V1X-N13's step 1, run on this host) and checked against each builder's own description.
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
    NODE_TABLE,
    _noise_texture_parameters,
    _voronoi_texture_parameters,
    _white_noise_texture_parameters,
    enum_name,
)

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_13_scenes.py"

# One declaration per match, as test_sync_shader_batch_12.py: the arguments run to the closing
# parenthesis, with one level of nested calls. ``rest`` holds the trailing arguments (SVM_INTERNAL).
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
# One enum insertion: the enum's variable name and the NodeEnum name it inserts.
ENUM_INSERT = re.compile(r'(\w+)_enum\.insert\("([^"]+)"')

# The three rows of this batch: Blender idname, vendored definition, Cycles type name.
ROWS = (
    ("ShaderNodeTexNoise", "NoiseTextureNode", "noise_texture"),
    ("ShaderNodeTexWhiteNoise", "WhiteNoiseTextureNode", "white_noise_texture"),
    ("ShaderNodeTexVoronoi", "VoronoiTextureNode", "voronoi_texture"),
)

# The linkable inputs and the outputs of each row, as the definitions declare them (no socket of
# the three definitions is SVM_INTERNAL, so the lists are the declarations in file order).
NOISE_INPUTS = [
    "Vector",
    "W",
    "Scale",
    "Detail",
    "Roughness",
    "Lacunarity",
    "Offset",
    "Gain",
    "Distortion",
]
VORONOI_INPUTS = [
    "Vector",
    "W",
    "Scale",
    "Detail",
    "Roughness",
    "Lacunarity",
    "Smoothness",
    "Exponent",
    "Randomness",
]
# The RNA enum identifiers of bpy 5.2.2 (the probe of V1X-N13's step 1), in their item order.
NOISE_DIMENSIONS = ["1D", "2D", "3D", "4D"]
NOISE_TYPES = [
    "MULTIFRACTAL",
    "RIDGED_MULTIFRACTAL",
    "HYBRID_MULTIFRACTAL",
    "FBM",
    "HETERO_TERRAIN",
]
VORONOI_METRICS = ["EUCLIDEAN", "MANHATTAN", "CHEBYCHEV", "MINKOWSKI"]
VORONOI_FEATURES = ["F1", "F2", "SMOOTH_F1", "DISTANCE_TO_EDGE", "N_SPHERE_RADIUS"]


def _definition(name: str) -> tuple[str, list[str], list[str], list[str]]:
    """A vendored node definition: (Cycles type, linkable inputs, outputs, enum insertions).

    The enum insertions are ``(enum variable, NodeEnum name)`` pairs in file order.
    """
    text = (NODE_DEFINE / f"{name}.inc").read_text()
    inputs = [socket for socket, rest in SOCKET_IN.findall(text) if "SVM_INTERNAL" not in rest]
    return (
        NODE_TYPE.search(text).group(1),
        inputs,
        SOCKET_OUT.findall(text),
        ENUM_INSERT.findall(text),
    )


def _names_of(insertions: list[tuple[str, str]], variable: str) -> list[str]:
    """The NodeEnum names one enum variable of a definition inserts, in order."""
    return [name for var, name in insertions if var == variable]


def _load_batch_module():
    """``golden_batch_13_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_13_scenes", BATCH_MODULE)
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


def _node(idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` in a scratch material, for the parameter getters."""
    material = bpy.data.materials.new(f"batch 13 {name}")
    return material.node_tree.nodes.new(idname)


def _rna_identifiers(node: bpy.types.Node, prop: str) -> list[str]:
    """The identifiers of an enum property's items, in their order."""
    return [item.identifier for item in node.bl_rna.properties[prop].enum_items]


def test_the_three_rows_are_the_vendored_node_definitions() -> None:
    """Each row names the Cycles type and the linkable inputs and outputs of its definition."""
    expected = {
        "ShaderNodeTexNoise": (
            "noise_texture",
            NOISE_INPUTS,
            ["Fac", "Color"],
        ),
        "ShaderNodeTexWhiteNoise": (
            "white_noise_texture",
            ["Vector", "W"],
            ["Value", "Color"],
        ),
        "ShaderNodeTexVoronoi": (
            "voronoi_texture",
            VORONOI_INPUTS,
            ["Distance", "Color", "Position", "W", "Radius"],
        ),
    }
    for idname, definition, cycles in ROWS:
        kind, inputs, outputs, _ = _definition(definition)
        row = NODE_TABLE[idname]
        assert kind == cycles
        assert (row.cycles_type, list(row.inputs), list(row.outputs)) == expected[idname]
        assert (kind, inputs, outputs) == expected[idname]
        assert row.parameters is not None


def test_the_dimensions_are_the_cycles_node_enum_of_all_three_nodes() -> None:
    """Every ``dimensions`` of the three definitions is 1D to 4D, and bpy's identifiers match.

    Each identifier's getter returns the same name, so a getter that maps a value wrongly dies here.
    The default is 3D in Blender and in Cycles (``SOCKET_ENUM(dimensions, ..., 3)``).
    """
    for definition in ("NoiseTextureNode", "WhiteNoiseTextureNode", "VoronoiTextureNode"):
        insertions = _definition(definition)[3]
        assert _names_of(insertions, "dimensions") == NOISE_DIMENSIONS
    assert _rna_identifiers(_node("ShaderNodeTexNoise", "dims"), "noise_dimensions") == (
        NOISE_DIMENSIONS
    )
    white = _node("ShaderNodeTexWhiteNoise", "dims")
    assert _rna_identifiers(white, "noise_dimensions") == NOISE_DIMENSIONS
    voronoi = _node("ShaderNodeTexVoronoi", "dims")
    assert _rna_identifiers(voronoi, "voronoi_dimensions") == NOISE_DIMENSIONS
    for value in NOISE_DIMENSIONS:
        noise = _node("ShaderNodeTexNoise", "noise dims")
        noise.noise_dimensions = value
        assert _noise_texture_parameters(noise)["dimensions"] == value
        white = _node("ShaderNodeTexWhiteNoise", "white dims")
        white.noise_dimensions = value
        assert _white_noise_texture_parameters(white) == {"dimensions": value}
        voronoi = _node("ShaderNodeTexVoronoi", "voronoi dims")
        voronoi.voronoi_dimensions = value
        assert _voronoi_texture_parameters(voronoi)["dimensions"] == value
    assert _noise_texture_parameters(_node("ShaderNodeTexNoise", "default"))["dimensions"] == "3D"


def test_the_noise_type_maps_to_the_cycles_node_enum() -> None:
    """Noise's five RNA types map onto NoiseTextureNode.inc's five NodeEnum names (step 1's probe).

    ``FBM`` is the one identifier whose Cycles name is not its lowercase (``fBM``,
    NoiseTextureNode.inc:16); the other four lowercase onto their names with no alias.
    """
    insertions = _definition("NoiseTextureNode")[3]
    cycles = _names_of(insertions, "type")
    assert cycles == [
        "multifractal",
        "fBM",
        "hybrid_multifractal",
        "ridged_multifractal",
        "hetero_terrain",
    ]
    node = _node("ShaderNodeTexNoise", "types")
    assert _rna_identifiers(node, "noise_type") == NOISE_TYPES
    expected = {
        "MULTIFRACTAL": "multifractal",
        "RIDGED_MULTIFRACTAL": "ridged_multifractal",
        "HYBRID_MULTIFRACTAL": "hybrid_multifractal",
        "FBM": "fBM",
        "HETERO_TERRAIN": "hetero_terrain",
    }
    assert set(expected.values()) == set(cycles)
    for identifier, name in expected.items():
        node.noise_type = identifier
        assert _noise_texture_parameters(node)["type"] == name
    # bpy's identifiers lowercase onto the other four names; FBM does not (the reason for
    # node_table's _NOISE_TYPE_NAMES).
    assert enum_name("FBM") == "fbm" != "fBM"
    assert sorted(enum_name(i) for i in NOISE_TYPES if i != "FBM") == sorted(
        n for n in cycles if n != "fBM"
    )


def test_the_normalize_flags_are_the_cycles_booleans() -> None:
    """Noise's and Voronoi's ``normalize`` are Cycles' ``use_normalize`` (Noise's default true,
    Voronoi's false, NoiseTextureNode.inc:22 and VoronoiTextureNode.inc:29)."""
    noise = _node("ShaderNodeTexNoise", "normalize")
    assert _noise_texture_parameters(noise)["use_normalize"] is True
    noise.normalize = False
    assert _noise_texture_parameters(noise)["use_normalize"] is False
    voronoi = _node("ShaderNodeTexVoronoi", "normalize")
    assert _voronoi_texture_parameters(voronoi)["use_normalize"] is False
    voronoi.normalize = True
    assert _voronoi_texture_parameters(voronoi)["use_normalize"] is True


def test_the_voronoi_metric_and_feature_are_the_cycles_node_enums() -> None:
    """Voronoi's ``distance`` and ``feature`` map onto VoronoiTextureNode.inc's NodeEnum names.

    Every RNA identifier lowercases onto its Cycles name (no alias), and each getter returns that
    name for its value (step 1's probe; the defaults are EUCLIDEAN and F1).
    """
    insertions = _definition("VoronoiTextureNode")[3]
    metrics = _names_of(insertions, "metric")
    features = _names_of(insertions, "feature")
    assert metrics == ["euclidean", "manhattan", "chebychev", "minkowski"]
    assert features == ["f1", "f2", "smooth_f1", "distance_to_edge", "n_sphere_radius"]
    node = _node("ShaderNodeTexVoronoi", "metric and feature")
    assert _rna_identifiers(node, "distance") == VORONOI_METRICS
    assert _rna_identifiers(node, "feature") == VORONOI_FEATURES
    for identifier, name in zip(VORONOI_METRICS, metrics, strict=True):
        node.distance = identifier
        assert _voronoi_texture_parameters(node)["metric"] == name
    for identifier, name in zip(VORONOI_FEATURES, features, strict=True):
        node.feature = identifier
        assert _voronoi_texture_parameters(node)["feature"] == name
    assert [enum_name(identifier) for identifier in VORONOI_METRICS] == metrics
    assert [enum_name(identifier) for identifier in VORONOI_FEATURES] == features


# The exports of the thirteen golden scenes: (builder, expected nodes, expected links). Each literal
# is export_graph's output for the scene's tree on bpy 5.2.2 (the probe of V1X-N13's step 1). An
# unlinked input is exported with its default when Blender shows it: Offset and Gain are hidden
# under the fBM type, W under 3D, and Smoothness and Exponent unless their feature shows them, so
# those are absent where Blender does not show them.
TEXCOORD = ("texture_coordinate", {"from_dupli": False}, {})
EMISSION = ("emission", {}, {"Strength": 0.5})
NOISE_DEFAULTS = {
    "Scale": 5.0,
    "Detail": 2.0,
    "Roughness": 0.5,
    "Lacunarity": 2.0,
    "Distortion": 0.0,
}
VORONOI_DEFAULTS = {
    "Scale": 5.0,
    "Detail": 0.0,
    "Roughness": 0.5,
    "Lacunarity": 2.0,
    "Randomness": 1.0,
}
X_OF_GENERATED = ("vector_math", {"math_type": "dot_product"}, {"Vector2": (1.0, 0.0, 0.0)})
CLAMP_ADD = ("math", {"math_type": "add", "use_clamp": True}, {"Value2": 0.0})
CLAMP_SCALE = ("math", {"math_type": "multiply", "use_clamp": True}, {"Value2": 0.5})
# The quantization of the hash-driven scenes (golden_batch_13_scenes._quantized, ruling 1): Scale by
# SIZE = 64, Add QUANTUM_OFFSET = 0.25, Floor. The three nodes follow Texture Coordinate in order.
QUANTIZE = [
    ("vector_math", {"math_type": "scale"}, {"Scale": 64.0}),
    ("vector_math", {"math_type": "add"}, {"Vector2": (0.25, 0.25, 0.25)}),
    ("vector_math", {"math_type": "floor"}, {}),
]
# The links of the quantized chain from Generated (node 0) to the texture (node 4) in a 3D scene.
QUANTIZE_LINKS = [
    (0, "Generated", 1, "Vector1"),
    (1, "Vector", 2, "Vector1"),
    (2, "Vector", 3, "Vector1"),
    (3, "Vector", 4, "Vector"),
]
EXPORTS = {
    "noise_scene": (
        [
            TEXCOORD,
            (
                "noise_texture",
                {"dimensions": "3D", "type": "fBM", "use_normalize": True},
                NOISE_DEFAULTS,
            ),
            EMISSION,
        ],
        [(0, "Generated", 1, "Vector"), (1, "Color", 2, "Color"), (2, "Emission", -1, "Surface")],
    ),
    "noise_1d_scene": (
        [
            TEXCOORD,
            (
                "noise_texture",
                {"dimensions": "1D", "type": "fBM", "use_normalize": True},
                NOISE_DEFAULTS,
            ),
            EMISSION,
            X_OF_GENERATED,
        ],
        [
            (0, "Generated", 3, "Vector1"),
            (3, "Value", 1, "W"),
            (1, "Color", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    ),
    "noise_ridged_multifractal_scene": (
        [
            TEXCOORD,
            (
                "noise_texture",
                {"dimensions": "3D", "type": "ridged_multifractal", "use_normalize": True},
                {**NOISE_DEFAULTS, "Offset": 0.0, "Gain": 1.0},
            ),
            EMISSION,
        ],
        [(0, "Generated", 1, "Vector"), (1, "Color", 2, "Color"), (2, "Emission", -1, "Surface")],
    ),
    "noise_unnormalized_scene": (
        [
            TEXCOORD,
            (
                "noise_texture",
                {"dimensions": "3D", "type": "fBM", "use_normalize": False},
                NOISE_DEFAULTS,
            ),
            EMISSION,
            CLAMP_ADD,
        ],
        [
            (0, "Generated", 1, "Vector"),
            (1, "Fac", 3, "Value1"),
            (3, "Value", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    ),
    "noise_small_scale_scene": (
        [
            TEXCOORD,
            (
                "noise_texture",
                {"dimensions": "3D", "type": "fBM", "use_normalize": True},
                {**NOISE_DEFAULTS, "Scale": 0.0009765625},
            ),
            EMISSION,
        ],
        [(0, "Generated", 1, "Vector"), (1, "Color", 2, "Color"), (2, "Emission", -1, "Surface")],
    ),
    "white_noise_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            ("white_noise_texture", {"dimensions": "3D"}, {}),
            EMISSION,
        ],
        [*QUANTIZE_LINKS, (4, "Color", 5, "Color"), (5, "Emission", -1, "Surface")],
    ),
    "white_noise_4d_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            ("white_noise_texture", {"dimensions": "4D"}, {"W": 0.0}),
            EMISSION,
        ],
        [*QUANTIZE_LINKS, (4, "Color", 5, "Color"), (5, "Emission", -1, "Surface")],
    ),
    "voronoi_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            (
                "voronoi_texture",
                {
                    "dimensions": "3D",
                    "metric": "euclidean",
                    "feature": "f1",
                    "use_normalize": False,
                },
                VORONOI_DEFAULTS,
            ),
            EMISSION,
        ],
        [*QUANTIZE_LINKS, (4, "Color", 5, "Color"), (5, "Emission", -1, "Surface")],
    ),
    "voronoi_distance_scaled_scene": (
        [
            TEXCOORD,
            (
                "voronoi_texture",
                {
                    "dimensions": "3D",
                    "metric": "euclidean",
                    "feature": "f1",
                    "use_normalize": False,
                },
                VORONOI_DEFAULTS,
            ),
            EMISSION,
            CLAMP_SCALE,
        ],
        [
            (0, "Generated", 1, "Vector"),
            (1, "Distance", 3, "Value1"),
            (3, "Value", 2, "Color"),
            (2, "Emission", -1, "Surface"),
        ],
    ),
    "voronoi_manhattan_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            (
                "voronoi_texture",
                {
                    "dimensions": "3D",
                    "metric": "manhattan",
                    "feature": "f1",
                    "use_normalize": False,
                },
                VORONOI_DEFAULTS,
            ),
            EMISSION,
        ],
        [*QUANTIZE_LINKS, (4, "Color", 5, "Color"), (5, "Emission", -1, "Surface")],
    ),
    "voronoi_smooth_f1_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            (
                "voronoi_texture",
                {
                    "dimensions": "3D",
                    "metric": "euclidean",
                    "feature": "smooth_f1",
                    "use_normalize": False,
                },
                {**VORONOI_DEFAULTS, "Smoothness": 1.0},
            ),
            EMISSION,
        ],
        [*QUANTIZE_LINKS, (4, "Color", 5, "Color"), (5, "Emission", -1, "Surface")],
    ),
    "voronoi_1d_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            (
                "voronoi_texture",
                {
                    "dimensions": "1D",
                    "metric": "euclidean",
                    "feature": "f1",
                    "use_normalize": False,
                },
                VORONOI_DEFAULTS,
            ),
            EMISSION,
            X_OF_GENERATED,
        ],
        [
            *QUANTIZE_LINKS[:3],
            (3, "Vector", 6, "Vector1"),
            (6, "Value", 4, "W"),
            (4, "Color", 5, "Color"),
            (5, "Emission", -1, "Surface"),
        ],
    ),
    "voronoi_normalized_scene": (
        [
            TEXCOORD,
            *QUANTIZE,
            (
                "voronoi_texture",
                {"dimensions": "3D", "metric": "euclidean", "feature": "f1", "use_normalize": True},
                VORONOI_DEFAULTS,
            ),
            EMISSION,
        ],
        [*QUANTIZE_LINKS, (4, "Color", 5, "Color"), (5, "Emission", -1, "Surface")],
    ),
}


@pytest.mark.parametrize("builder", sorted(EXPORTS))
def test_the_golden_scene_exports_these_lists(tmp_path: Path, builder: str) -> None:
    """Each golden scene's material exports to exactly its literal node and link lists."""
    tree = _reloaded_tree(tmp_path, getattr(_load_batch_module(), builder))
    assert export_graph(flatten_tree(tree)) == EXPORTS[builder]


# Every enum value of the three rows, exported: the golden tree's texture node is set to each
# identifier in turn and export_graph's parameters of that node are compared with the Cycles name.
# Each row is (builder, node name, RNA property, RNA identifier, Cycles parameter, Cycles name).
ENUM_VALUE_EXPORTS = [
    *(("noise_scene", "noise", "noise_dimensions", d, "dimensions", d) for d in NOISE_DIMENSIONS),
    *(
        ("noise_scene", "noise", "noise_type", identifier, "type", name)
        for identifier, name in (
            ("MULTIFRACTAL", "multifractal"),
            ("RIDGED_MULTIFRACTAL", "ridged_multifractal"),
            ("HYBRID_MULTIFRACTAL", "hybrid_multifractal"),
            ("FBM", "fBM"),
            ("HETERO_TERRAIN", "hetero_terrain"),
        )
    ),
    *(
        ("white_noise_scene", "white_noise", "noise_dimensions", d, "dimensions", d)
        for d in NOISE_DIMENSIONS
    ),
    *(
        ("voronoi_scene", "voronoi", "voronoi_dimensions", d, "dimensions", d)
        for d in NOISE_DIMENSIONS
    ),
    *(
        ("voronoi_scene", "voronoi", "distance", identifier, "metric", identifier.lower())
        for identifier in VORONOI_METRICS
    ),
    *(
        ("voronoi_scene", "voronoi", "feature", identifier, "feature", name)
        for identifier, name in (
            ("F1", "f1"),
            ("F2", "f2"),
            ("SMOOTH_F1", "smooth_f1"),
            ("DISTANCE_TO_EDGE", "distance_to_edge"),
            ("N_SPHERE_RADIUS", "n_sphere_radius"),
        )
    ),
]


@pytest.mark.parametrize(
    ("builder", "name", "prop", "identifier", "parameter", "value"),
    ENUM_VALUE_EXPORTS,
    ids=[f"{row[2]}={row[3]}" for row in ENUM_VALUE_EXPORTS],
)
def test_every_enum_value_exports_its_cycles_name(
    tmp_path: Path, builder: str, name: str, prop: str, identifier: str, parameter: str, value: str
) -> None:
    """Each enum value of the three nodes exports as its Cycles NodeEnum name."""
    tree = _reloaded_tree(tmp_path, getattr(_load_batch_module(), builder))
    node = tree.nodes[name]
    setattr(node, prop, identifier)
    # The output must reach the texture, or Cycles' clean removes it. A feature can make the scene's
    # output socket unavailable (DISTANCE_TO_EDGE, N_SPHERE_RADIUS have no Color), so the texture's
    # first available output feeds the output's Displacement, which the export keeps by name.
    output = next(item for item in tree.nodes if item.bl_idname == "ShaderNodeOutputMaterial")
    tree.links.new(
        next(s for s in node.outputs if not s.is_unavailable), output.inputs["Displacement"]
    )
    nodes, _ = export_graph(flatten_tree(tree))
    texture = next(
        node
        for node in nodes
        if node[0] in ("noise_texture", "white_noise_texture", "voronoi_texture")
    )
    assert texture[1][parameter] == value
