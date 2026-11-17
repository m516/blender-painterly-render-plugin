# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A volume-only material is a transparent boundary (V1X-VOLUMEPASS, SPEC §6, D6).

A material whose Cycles output has its Volume input linked and its Surface input unlinked passes
rays through, as Cycles does (``SD_HAS_ONLY_VOLUME``, ``intern/cycles/scene/shader.cpp:656-658``).
Both paths of the sync agree: the node path adds the graph and the core's collector makes the
transparent lobe; the constant path (forced here with ``_disabled``) gives one transparent lobe of
weight 1. A material with neither input linked stays black, and a material with a linked Surface is
unchanged, with one warning that the volume is not rendered.

The core is a recording stand-in, as in ``test_sync_node_materials.py``. No tolerance is used.
"""

from __future__ import annotations

import re

import bpy
import pytest
from painterly.sync import material as material_sync
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable, material_lobes
from painterly.sync.shader.node_table import PainterlyUnknownNode

# A material whose volume is passed through: one transparent lobe of weight (1, 1, 1), no emission.
TRANSPARENT_CONSTANT = ("add_material", [("transparent", (1.0, 1.0, 1.0), 0.0)], (0.0, 0.0, 0.0))
# A material with nothing linked: one black diffuse lobe, not emitting.
BLACK_LOBES = ([("diffuse", (0.0, 0.0, 0.0), 0.0)], (0.0, 0.0, 0.0))


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that logs every call with its arguments."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.shaders = 0
        self.materials = 0

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.calls.append(("add_shader", nodes, links))
        self.shaders += 1
        return self.shaders - 1

    def add_node_material(self, shader) -> int:
        self.calls.append(("add_node_material", shader))
        self.materials += 1
        return self.materials - 1

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.calls.append(("add_material", list(lobes), tuple(emission)))
        self.materials += 1
        return self.materials - 1


def _disabled(*_args, **_kwargs):
    """Stands in for the export with the node path disabled: every graph falls back."""
    raise PainterlyUnknownNode("disabled", "the node path")


def _material(name: str) -> bpy.types.Material:
    """A material with its nodes emptied, replacing any earlier one of the same name."""
    for datablock in list(bpy.data.materials):
        if re.fullmatch(rf"{re.escape(name)}(\.\d+)?", datablock.name):
            bpy.data.materials.remove(datablock)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes.clear()
    return material


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _volume_only(name: str) -> bpy.types.Material:
    """An Emission shader linked to the Volume input, and the Surface unlinked (D6's case)."""
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emission = _node(tree, "ShaderNodeEmission", "emission")
    tree.links.new(emission.outputs["Emission"], output.inputs["Volume"])
    return material


def _volume_and_surface(name: str) -> bpy.types.Material:
    """A Principled BSDF on the Surface and an Emission on the Volume, both linked."""
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    emission = _node(tree, "ShaderNodeEmission", "emission")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    tree.links.new(emission.outputs["Emission"], output.inputs["Volume"])
    return material


def _neither(name: str) -> bpy.types.Material:
    """An output with nothing linked to Surface or Volume."""
    material = _material(name)
    _node(material.node_tree, "ShaderNodeOutputMaterial", "output")
    return material


def _volume_messages(messages: list[str]) -> list[str]:
    return [message for message in messages if "the volume of material" in message]


def test_a_volume_only_material_is_one_transparent_lobe_on_the_constant_path() -> None:
    """D6: the constant mapping of a volume-only material is one transparent lobe of weight 1."""
    messages: list[str] = []
    material = _volume_only("volume only constant")
    lobes, emission = material_lobes(material, messages.append)
    assert (lobes, emission) == ([("transparent", (1.0, 1.0, 1.0), 0.0)], (0.0, 0.0, 0.0))
    assert len(_volume_messages(messages)) == 1


def test_a_volume_only_material_on_the_node_path_warns_once_and_adds_the_graph() -> None:
    """D6, node path: the graph has the Volume link and no Surface link; the core's collector makes
    the transparent lobe (``collect.h``). The sync warns once, into the stats."""
    material = _volume_only("volume only node")
    scene = RecordingScene()
    stats = SyncStats()
    table = MaterialTable(scene, stats=stats)
    table.material_index_of(material)
    table.material_index_of(material)
    assert [call[0] for call in scene.calls] == ["add_shader", "add_node_material"]
    assert scene.calls[0][2] == [(0, "Emission", -1, "Volume")]
    assert len(_volume_messages(stats.warnings)) == 1
    assert "transparent boundary" in stats.warnings[0]
    assert "volume only node" in stats.warnings[0]


def test_a_volume_only_material_with_a_fallback_gives_the_transparent_constant_lobe(
    monkeypatch,
) -> None:
    """D6 on the fallback: with the node path disabled, the constant mapping gives the transparent
    lobe and one volume warning, through the table's warn channel."""
    monkeypatch.setattr(material_sync, "export_material", _disabled)
    material = _volume_only("volume only fallback")
    scene = RecordingScene()
    messages: list[str] = []
    table = MaterialTable(scene, warn=messages.append)
    table.material_index_of(material)
    table.material_index_of(material)
    assert scene.calls == [TRANSPARENT_CONSTANT]
    assert len(_volume_messages(messages)) == 1


def test_a_material_with_neither_input_linked_stays_black_and_silent() -> None:
    """D6's second case: nothing linked is black, as before, with no volume warning."""
    material = _neither("neither linked")
    messages: list[str] = []
    assert material_lobes(material, messages.append) == BLACK_LOBES
    assert messages == []
    scene = RecordingScene()
    stats = SyncStats()
    MaterialTable(scene, stats=stats).material_index_of(material)
    assert [call[0] for call in scene.calls] == ["add_shader", "add_node_material"]
    assert scene.calls[0][2] == []
    assert stats.warnings == []
    assert material_lobes(material, lambda message: None) == BLACK_LOBES


def test_a_surface_with_a_volume_is_unchanged_and_warns_once() -> None:
    """D6's guard: with a Surface linked, the Volume is ignored (as Cycles ignores volume closures
    on a surface). The node path still adds both links, and the one warning says the volume is
    ignored beside its surface."""
    material = _volume_and_surface("surface and volume")
    scene = RecordingScene()
    stats = SyncStats()
    MaterialTable(scene, stats=stats).material_index_of(material)
    assert [call[0] for call in scene.calls] == ["add_shader", "add_node_material"]
    assert {link[3] for link in scene.calls[0][2]} == {"Surface", "Volume"}
    assert len(_volume_messages(stats.warnings)) == 1
    assert "ignored beside its surface" in stats.warnings[0]
    messages: list[str] = []
    lobes, _ = material_lobes(material, messages.append)
    assert lobes[0][0] == "diffuse"
    assert all(kind != "transparent" for kind, _, _ in lobes)
    assert len(_volume_messages(messages)) == 1


def test_the_volume_warning_is_once_per_material_on_the_constant_path() -> None:
    """The warning goes through the table's warn channel, which holds each distinct message once."""
    material = _volume_only("volume warned once")
    messages: list[str] = []
    table = MaterialTable(RecordingScene(), warn=messages.append)
    table.material_index_of(material)
    table.material_index_of(material)
    assert len(_volume_messages(messages)) == 1


@pytest.mark.parametrize("linked", ["Surface", "Volume"])
def test_a_single_linked_input_is_not_a_volume_boundary_unless_it_is_the_volume(
    linked: str,
) -> None:
    """Only a Volume link with no Surface is a boundary: a Surface alone is not, and a Volume with a
    Surface is not either."""
    material = _material(f"only {linked}")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emission = _node(tree, "ShaderNodeEmission", "emission")
    tree.links.new(emission.outputs["Emission"], output.inputs[linked])
    lobes, _ = material_lobes(material, lambda message: None)
    if linked == "Volume":
        assert lobes == [("transparent", (1.0, 1.0, 1.0), 0.0)]
    else:
        assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
