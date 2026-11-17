# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 25 (V1X-N25): the rows of Wireframe and Particle Info, and the golden scene's export,
on bpy 5.2.2.

Each row is checked against its vendored node definition (read from ``third_party/`` and never
written), the Wireframe's Pixel Size getter against a node with each setting, the Wireframe's Size
default against Cycles' 0.01f, and each Particle Info output as an export into Emission's Strength.
The golden scene of ``tests/blender_it/golden_batch_25_scenes.py`` is checked against its exported
lists. Every expected value is a literal compared with exact equality.
"""

from __future__ import annotations

import importlib.util
import re
import struct
from pathlib import Path

import bpy
import pytest
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, RAMP_SAMPLES, _wireframe_parameters

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_25_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
# ParticleInfoNode's Rotation output is under `#if 0` (scene/shader_nodes.cpp:4740-4742).
UNSUPPORTED_BLOCK = re.compile(r"#if 0\b.*?#endif", re.DOTALL)

ROWS = [
    ("ShaderNodeWireframe", "WireframeNode", "wireframe", ["Size"], ["Fac"]),
    (
        "ShaderNodeParticleInfo",
        "ParticleInfoNode",
        "particle_info",
        [],
        [
            "Index",
            "Random",
            "Age",
            "Lifetime",
            "Location",
            "Size",
            "Velocity",
            "Angular Velocity",
        ],
    ),
]

# The golden scene's colour stops (golden_batch_25_scenes.py: RAMP_LOW at 0, RAMP_HIGH at 1).
RAMP_LOW = (0.125, 0.75, 0.875)
RAMP_HIGH = (0.875, 0.25, 0.125)
LINKS = [(0, "Fac", 1, "Fac"), (1, "Color", 2, "Color"), (2, "Emission", -1, "Surface")]

PARTICLE_OUTPUTS = [row[4] for row in ROWS if row[0] == "ShaderNodeParticleInfo"][0]


def _new(idname: str) -> bpy.types.Node:
    """A fresh node of ``idname`` in a new material's tree."""
    return bpy.data.materials.new(f"batch 25 {idname}").node_tree.nodes.new(idname)


def _float32(value: float) -> float:
    """``value`` as Blender's float32 storage holds it."""
    return struct.unpack("f", struct.pack("f", value))[0]


@pytest.mark.parametrize(("idname", "definition", "cycles", "inputs", "outputs"), ROWS)
def test_the_row_is_the_vendored_node_definition(
    idname: str, definition: str, cycles: str, inputs: list[str], outputs: list[str]
) -> None:
    """The row names the Cycles type and the sockets of its vendored definition, exactly."""
    text = UNSUPPORTED_BLOCK.sub("", (NODE_DEFINE / f"{definition}.inc").read_text())
    assert NODE_TYPE.search(text).group(1) == cycles
    assert SOCKET_IN.findall(text) == inputs
    assert SOCKET_OUT.findall(text) == outputs
    row = NODE_TABLE[idname]
    assert (row.cycles_type, list(row.inputs), list(row.outputs)) == (cycles, inputs, outputs)


@pytest.mark.parametrize(("idname", "definition", "cycles", "inputs", "outputs"), ROWS)
def test_the_blender_sockets_reach_the_row(
    idname: str, definition: str, cycles: str, inputs: list[str], outputs: list[str]
) -> None:
    """Every Blender socket identifier of the node is one of the row's names, in the same order."""
    node = _new(idname)
    assert [socket.identifier for socket in node.inputs] == inputs
    assert [socket.identifier for socket in node.outputs] == outputs


def test_the_wireframe_size_default_is_cycles_default() -> None:
    """Size's default is Cycles' 0.01f (WireframeNode, scene/shader_nodes.cpp:6446)."""
    node = _new("ShaderNodeWireframe")
    assert node.inputs["Size"].default_value == _float32(0.01)


@pytest.mark.parametrize("use_pixel_size", [False, True])
def test_the_wireframe_pixel_size_parameter(use_pixel_size: bool) -> None:
    """use_pixel_size exports as Cycles' use_pixel_size (blender/shader.cpp:835-839)."""
    node = _new("ShaderNodeWireframe")
    node.use_pixel_size = use_pixel_size
    assert _wireframe_parameters(node) == {"use_pixel_size": use_pixel_size}
    assert NODE_TABLE["ShaderNodeWireframe"].parameters is _wireframe_parameters


def test_the_particle_info_node_has_no_getter() -> None:
    """Particle Info has no parameter (its NODE_DEFINE has sockets only)."""
    assert NODE_TABLE["ShaderNodeParticleInfo"].parameters is None


def _export_info(idname: str, output: str) -> tuple[list, list]:
    """The exported (nodes, links) of ``idname``'s ``output`` into an Emission's Strength."""
    material = bpy.data.materials.new(f"info {idname} {output}")
    tree = material.node_tree
    tree.nodes.clear()
    info = tree.nodes.new(idname)
    emit = tree.nodes.new("ShaderNodeEmission")
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(info.outputs[output], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return export_graph(flatten_tree(tree))


@pytest.mark.parametrize("output", PARTICLE_OUTPUTS)
def test_a_particle_info_output_exports_with_no_parameter(output: str) -> None:
    """Each output of Particle Info exports as the row, with no parameter, and its link."""
    nodes, links = _export_info("ShaderNodeParticleInfo", output)
    assert nodes[0] == ("particle_info", {}, {})
    assert (0, output, 1, "Strength") in links


@pytest.mark.parametrize("use_pixel_size", [False, True])
def test_a_wireframe_exports_its_pixel_size_setting(use_pixel_size: bool) -> None:
    """A Wireframe into Emission's Strength exports use_pixel_size and its Size default."""
    material = bpy.data.materials.new(f"wireframe {use_pixel_size}")
    tree = material.node_tree
    tree.nodes.clear()
    wire = tree.nodes.new("ShaderNodeWireframe")
    wire.use_pixel_size = use_pixel_size
    emit = tree.nodes.new("ShaderNodeEmission")
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(wire.outputs["Fac"], emit.inputs["Strength"])
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    nodes, links = export_graph(flatten_tree(tree))
    assert nodes[0] == (
        "wireframe",
        {"use_pixel_size": use_pixel_size},
        {"Size": _float32(0.01)},
    )
    assert (0, "Fac", 1, "Strength") in links


def _load_batch_module():
    """``golden_batch_25_scenes.py`` loaded by path, as the golden test loads its scenes."""
    spec = importlib.util.spec_from_file_location("golden_batch_25_scenes", BATCH_MODULE)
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


def test_the_wireframe_size_scene_exports_these_lists(tmp_path: Path) -> None:
    """wireframe_size_scene: Wireframe (Size 0.05, Pixel Size off) into a Color Ramp's Fac.

    The ramp's 257 samples are N5's (test_sync_shader_batch_05.py); here only its stops matter.
    """
    nodes, links = _export(tmp_path, "wireframe_size_scene")
    ramp_type, ramp_parameters, ramp_defaults = nodes[1]
    assert ramp_type == "rgb_ramp"
    assert ramp_parameters["interpolate"] is True
    assert len(ramp_parameters["ramp"]) == RAMP_SAMPLES
    assert ramp_parameters["ramp"][0] == RAMP_LOW
    assert ramp_parameters["ramp"][-1] == RAMP_HIGH
    assert ramp_defaults == {}
    assert nodes[0] == ("wireframe", {"use_pixel_size": False}, {"Size": _float32(0.05)})
    assert nodes[2] == ("emission", {}, {"Strength": 1.0})
    assert links == LINKS
