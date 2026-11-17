# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 23 (V1X-N23): the Metallic BSDF row of the node table on bpy 5.2.2.

The row is checked against its vendored node definition (read from ``third_party/`` and never
written), each enum against Blender's own RNA enum and against the NodeEnum names of the definition,
and the export of the node into a material's graph: each distribution and each Fresnel type exports
its enum, the sockets of the inactive Fresnel type are not exported, and a non-default Tangent and
Anisotropy export. Every expected value is a literal compared with exact equality; no tolerance
appears.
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
    _metallic_parameters,
    enum_name,
    socket_name,
)
from painterly.sync.world import world_radiance

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"

IDNAME = "ShaderNodeBsdfMetallic"
CYCLES = "metallic_bsdf"

# One declaration per match, as test_sync_shader_batch_11.py reads them.
SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"((?:[^()]|\([^()]*\))*)\)')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
ENUM_INSERT = re.compile(r'(\w+)_enum\.insert\("([a-z0-9_]+)"')

# Blender's identifiers, in RNA order (the batch's bpy 5.2.2 probe).
DISTRIBUTIONS = ("BECKMANN", "GGX", "MULTI_GGX")
FRESNEL_TYPES = ("PHYSICAL_CONDUCTOR", "F82")


def _definition() -> tuple[str, list[str], list[str], dict[str, list[str]]]:
    """The vendored MetallicBsdfNode: (Cycles type, linkable inputs, outputs, enum inserts).

    The inputs drop the SVM_INTERNAL sockets (SurfaceMixWeight), as batch 11's helper does.
    """
    text = (NODE_DEFINE / "MetallicBsdfNode.inc").read_text()
    inputs = [name for name, rest in SOCKET_IN.findall(text) if "SVM_INTERNAL" not in rest]
    inserts: dict[str, list[str]] = {}
    for member, name in ENUM_INSERT.findall(text):
        inserts.setdefault(member, []).append(name)
    return NODE_TYPE.search(text).group(1), inputs, SOCKET_OUT.findall(text), inserts


def _node(tree_name: str = "batch 23") -> bpy.types.Node:
    """A Metallic BSDF node in a new material's node tree."""
    return bpy.data.materials.new(tree_name).node_tree.nodes.new(IDNAME)


def test_the_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type, the eleven linkable inputs and the BSDF output, exactly."""
    cycles, inputs, outputs, _ = _definition()
    assert cycles == CYCLES
    assert inputs == [
        "Base Color",
        "Normal",
        "Edge Tint",
        "IOR",
        "Extinction",
        "Tangent",
        "Roughness",
        "Anisotropy",
        "Rotation",
        "Thin Film Thickness",
        "Thin Film IOR",
    ]
    assert outputs == ["BSDF"]
    row = NODE_TABLE[IDNAME]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (CYCLES, inputs, outputs)
    assert row.parameters is _metallic_parameters
    assert row.hidden_inputs is None
    assert row.cycles_class is None


def test_the_blender_sockets_reach_the_row() -> None:
    """Every Blender socket but Weight is one of the row's names, and the names are Cycles' own."""
    node = _node()
    identifiers = [socket.identifier for socket in node.inputs]
    assert identifiers == [
        "Base Color",
        "Edge Tint",
        "IOR",
        "Extinction",
        "Roughness",
        "Anisotropy",
        "Rotation",
        "Normal",
        "Tangent",
        "Weight",
        "Thin Film Thickness",
        "Thin Film IOR",
    ]
    row_names = list(NODE_TABLE[IDNAME].inputs)
    for identifier in identifiers:
        name = socket_name(IDNAME, identifier, "in")
        if identifier == "Weight":
            assert name is None
        else:
            assert name == identifier
            assert identifier in row_names
    assert "Weight" not in row_names
    assert [socket.identifier for socket in node.outputs] == ["BSDF"]


def test_the_distribution_and_fresnel_enums_are_cycles_node_enum_names() -> None:
    """Each identifier of each enum lowercases onto the definition's NodeEnum names, one to one."""
    _, _, _, inserts = _definition()
    assert sorted(inserts["distribution"]) == ["beckmann", "ggx", "multi_ggx"]
    assert sorted(inserts["fresnel_type"]) == ["f82", "physical_conductor"]
    node = _node()
    for prop, member in (("distribution", "distribution"), ("fresnel_type", "fresnel_type")):
        identifiers = [item.identifier for item in node.bl_rna.properties[prop].enum_items]
        assert sorted(enum_name(identifier) for identifier in identifiers) == sorted(
            inserts[member]
        )


@pytest.mark.parametrize("identifier", DISTRIBUTIONS)
def test_every_distribution_exports_its_enum(identifier: str) -> None:
    """Each distribution is exported as its NodeEnum name (shader.cpp:626-632)."""
    node = _node()
    node.distribution = identifier
    assert _metallic_parameters(node)["distribution"] == identifier.lower()


@pytest.mark.parametrize("identifier", FRESNEL_TYPES)
def test_every_fresnel_type_exports_its_enum(identifier: str) -> None:
    """Each Fresnel type is exported as its NodeEnum name (shader.cpp:635-640)."""
    node = _node()
    node.fresnel_type = identifier
    assert _metallic_parameters(node)["fresnel_type"] == identifier.lower()


def _export(
    distribution: str, fresnel_type: str, settings: dict[str, object] | None = None
) -> tuple[object, dict, dict]:
    """The Metallic node's exported (type, parameters, defaults) in a material's graph.

    The material is new, with the node linked to a Material Output's Surface. ``settings`` maps an
    input name to a default value, set before the export.
    """
    material = bpy.data.materials.new(f"batch 23 {distribution} {fresnel_type}")
    tree = material.node_tree
    tree.nodes.clear()
    metallic = tree.nodes.new(IDNAME)
    metallic.distribution = distribution
    metallic.fresnel_type = fresnel_type
    for name, value in (settings or {}).items():
        metallic.inputs[name].default_value = value
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(metallic.outputs["BSDF"], output.inputs["Surface"])
    nodes, _ = export_graph(flatten_tree(tree))
    found = [entry for entry in nodes if entry[0] == CYCLES]
    assert len(found) == 1
    return found[0]


@pytest.mark.parametrize("distribution", DISTRIBUTIONS)
@pytest.mark.parametrize("fresnel_type", FRESNEL_TYPES)
def test_the_exported_graph_carries_both_enums(distribution: str, fresnel_type: str) -> None:
    """Every distribution with every Fresnel type exports both enums on the one node."""
    kind, parameters, _ = _export(distribution, fresnel_type)
    assert kind == CYCLES
    assert parameters == {
        "distribution": distribution.lower(),
        "fresnel_type": fresnel_type.lower(),
    }


def test_the_f82_export_skips_the_physical_sockets() -> None:
    """Under F82, IOR and Extinction are unavailable and not exported; the F82 pair is."""
    _, _, defaults = _export(
        "GGX",
        "F82",
        {"Base Color": (0.5, 0.25, 0.125, 1.0), "Edge Tint": (0.25, 0.5, 0.75, 1.0)},
    )
    assert "IOR" not in defaults
    assert "Extinction" not in defaults
    assert defaults["Base Color"] == (0.5, 0.25, 0.125)
    assert defaults["Edge Tint"] == (0.25, 0.5, 0.75)


def test_the_physical_export_skips_the_f82_sockets() -> None:
    """Under PHYSICAL_CONDUCTOR, IOR and Extinction are exported; the F82 pair is not."""
    _, _, defaults = _export(
        "BECKMANN",
        "PHYSICAL_CONDUCTOR",
        {"IOR": (0.5, 0.25, 0.125), "Extinction": (4.0, 2.0, 1.0)},
    )
    assert "Base Color" not in defaults
    assert "Edge Tint" not in defaults
    assert defaults["IOR"] == (0.5, 0.25, 0.125)
    assert defaults["Extinction"] == (4.0, 2.0, 1.0)


def test_a_non_default_tangent_and_anisotropy_export() -> None:
    """Tangent exports as its vector, and Anisotropy and Rotation as their floats.

    0.5, 0.25 and 0.125 are dyadic, so Blender's float32 sockets hold them exactly.
    """
    _, _, defaults = _export(
        "GGX",
        "F82",
        {"Tangent": (0.5, -0.25, 0.75), "Anisotropy": 0.5, "Rotation": 0.125},
    )
    assert defaults["Tangent"] == (0.5, -0.25, 0.75)
    assert defaults["Anisotropy"] == 0.5
    assert defaults["Rotation"] == 0.125


# The four golden scenes of tests/blender_it/golden_batch_23_scenes.py: each material exports one
# metallic_bsdf node with its enums, and its world is the Background of WORLD_GREY (0.75).
GOLDEN_METALLIC = {
    "metallic_f82_ggx": ("GGX", "F82"),
    "metallic_f82_beckmann": ("BECKMANN", "F82"),
    "metallic_f82_multi_ggx": ("MULTI_GGX", "F82"),
    "metallic_physical_gold": ("GGX", "PHYSICAL_CONDUCTOR"),
}
GOLDEN_SCENES_PATH = REPO / "tests/blender_it/golden_scenes.py"


@pytest.mark.parametrize("scene", sorted(GOLDEN_METALLIC))
def test_the_metallic_golden_scene_exports_its_node_and_world(scene: str) -> None:
    """Each golden scene exports one metallic_bsdf with its enums, under a WORLD_GREY world."""
    spec = importlib.util.spec_from_file_location("golden_scenes", GOLDEN_SCENES_PATH)
    assert spec is not None and spec.loader is not None
    registry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(registry)
    built = registry.GOLDEN_SCENES[scene]()
    material = built.objects["GoldenPlane"].data.materials[0]
    nodes, _ = export_graph(flatten_tree(material.node_tree))
    distribution, fresnel_type = GOLDEN_METALLIC[scene]
    metallic = [entry for entry in nodes if entry[0] == CYCLES]
    assert len(metallic) == 1
    assert metallic[0][1] == {
        "distribution": distribution.lower(),
        "fresnel_type": fresnel_type.lower(),
    }
    assert world_radiance(built.world, lambda message: None) == (0.75, 0.75, 0.75)
