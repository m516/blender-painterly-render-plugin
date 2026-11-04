# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The node path of the material and world sync (B8, ``sync/material.py`` and ``sync/world.py``).

The core is a recording stand-in (``_painterly.Scene`` has no getters), so each test reads what the
sync asked the core for. A material or world whose graph the node table can export becomes a node
graph; one that it cannot falls back to T5.3's constant mapping with one warning naming the node,
and each fallback is compared with the constant path it must equal. No tolerance is used.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import bpy
import pytest
from painterly.sync import material as material_sync
from painterly.sync import world as world_sync
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable
from painterly.sync.shader.node_table import PainterlyUnknownNode
from painterly.sync.world import sync_world

# E1's two lists (test_sync_shader_export.py): a texture coordinate feeds an emission.
E1_NODES_LINKS = (
    [
        ("texture_coordinate", {"from_dupli": False}, {}),
        ("emission", {}, {"Strength": 1.0}),
    ],
    [(0, "Generated", 1, "Color"), (1, "Emission", -1, "Surface")],
)


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that logs every call with its arguments."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.shaders = 0
        self.materials = 0

    def add_shader(self, nodes, links) -> int:
        self.calls.append(("add_shader", nodes, links))
        self.shaders += 1
        return self.shaders - 1

    def add_node_material(self, shader: int) -> int:
        self.calls.append(("add_node_material", shader))
        self.materials += 1
        return self.materials - 1

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.calls.append(("add_material", list(lobes), emission))
        self.materials += 1
        return self.materials - 1

    def set_background_shader(self, shader: int) -> None:
        self.calls.append(("set_background_shader", shader))

    def set_background(self, radiance) -> None:
        self.calls.append(("set_background", tuple(radiance)))


def _disabled(*_args, **_kwargs):
    """Stands in for the export with the node path disabled: every graph falls back."""
    raise PainterlyUnknownNode("disabled", "the node path")


def _fresh(collection, name: str) -> None:
    """Remove every datablock of the session named ``name`` or ``name.NNN`` (earlier test runs)."""
    for datablock in list(collection):
        if re.fullmatch(rf"{re.escape(name)}(\.\d+)?", datablock.name):
            collection.remove(datablock)


def _material(name: str) -> bpy.types.Material:
    """A material with its nodes emptied, so the test adds exactly the nodes it needs."""
    _fresh(bpy.data.materials, name)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes.clear()
    return material


def _world(name: str) -> bpy.types.World:
    """A world with its nodes emptied."""
    _fresh(bpy.data.worlds, name)
    world = bpy.data.worlds.new(name)
    world.use_nodes = True
    world.node_tree.nodes.clear()
    return world


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _unknown_node_material(name: str) -> bpy.types.Material:
    """E5's material: a Principled surface and one unlinked Light Path, which no batch gives a row.

    Batch 11 gives Principled a row, so the no-row node is an extra one. The Light Path is not
    linked, and the export still walks it (the flattener visits every node of the tree), so the
    material falls back. The Principled surface has no unlinked-input warning of its own.
    """
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    _node(tree, "ShaderNodeLightPath", "lightpath")
    return material


def test_a_material_with_a_supported_graph_becomes_a_node_material() -> None:
    """E11: E1's graph is added as one shader, then the material is made from it."""
    material = _material("e11 plane")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    tree.links.new(coords.outputs["Generated"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    scene = RecordingScene()
    stats = SyncStats()
    assert MaterialTable(scene, stats=stats).material_index_of(material) == 0
    nodes, links = E1_NODES_LINKS
    assert scene.calls == [("add_shader", nodes, links), ("add_node_material", 0)]
    assert stats.warnings == []


def test_an_unsupported_material_falls_back_to_the_constant_mapping_with_one_warning(
    monkeypatch,
) -> None:
    """E12: a material with a no-row node is the constant mapping, its node named in one warning."""
    material = _unknown_node_material("principled material")
    scene = RecordingScene()
    stats = SyncStats()
    index = MaterialTable(scene, stats=stats).material_index_of(material)
    assert index == 0
    assert [call[0] for call in scene.calls] == ["add_material"]
    monkeypatch.setattr(material_sync, "export_material", _disabled)
    constant = RecordingScene()
    MaterialTable(constant).material_index_of(material)
    assert scene.calls == constant.calls
    assert stats.warnings == [
        "lightpath: the node type ShaderNodeLightPath is not in the node table; "
        "principled material uses the constant mapping"
    ]


def test_the_warning_is_emitted_once_per_material() -> None:
    """E13: two lookups of one fallback material give one index, one warning, one add_material."""
    material = _unknown_node_material("principled material")
    scene = RecordingScene()
    stats = SyncStats()
    table = MaterialTable(scene, stats=stats)
    first = table.material_index_of(material)
    second = table.material_index_of(material)
    assert first == second == 0
    assert [call[0] for call in scene.calls] == ["add_material"]
    assert len(stats.warnings) == 1


def test_a_zone_in_a_material_tree_falls_back_with_the_zones_message(monkeypatch) -> None:
    """E14: a closure zone in a material tree takes the constant mapping with B7's message."""
    material = _material("zone material")
    tree = material.node_tree
    _node(tree, "ShaderNodeOutputMaterial", "output")
    _node(tree, "NodeClosureInput", "zone")
    scene = RecordingScene()
    stats = SyncStats()
    MaterialTable(scene, stats=stats).material_index_of(material)
    assert [call[0] for call in scene.calls] == ["add_material"]
    monkeypatch.setattr(material_sync, "export_material", _disabled)
    constant = RecordingScene()
    MaterialTable(constant).material_index_of(material)
    assert scene.calls == constant.calls
    assert stats.warnings == [
        "zone: the closure zone is not supported; zone material uses the constant mapping"
    ]


def _emission_world() -> bpy.types.World:
    """E4's world: an emission of (0.25, 0.5, 0.75) at strength 2.0, linked to the output."""
    world = _world("emission world")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Color"].default_value = (0.25, 0.5, 0.75, 1.0)
    emit.inputs["Strength"].default_value = 2.0
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return world


def test_a_world_with_a_supported_graph_sets_the_background_shader() -> None:
    """E15: E4's world is added as a shader and set as the background shader, with no warning."""
    world = _emission_world()
    scene = RecordingScene()
    stats = SyncStats()
    sync_world(scene, SimpleNamespace(world=world), stats=stats)
    assert scene.calls == [
        (
            "add_shader",
            [("emission", {}, {"Color": (0.25, 0.5, 0.75), "Strength": 2.0})],
            [(0, "Emission", -1, "Surface")],
        ),
        ("set_background_shader", 0),
    ]
    assert stats.warnings == []


def test_a_world_with_an_unsupported_graph_falls_back_with_one_warning(monkeypatch) -> None:
    """E16: a world with an unsupported node takes T5.3's constant world, one warning naming it.

    The unsupported node is a Sky Texture linked into a Background (N12 step 8: the Background has a
    row now, the Sky Texture has none).
    """
    _fresh(bpy.data.worlds, "evening")
    world = bpy.data.worlds.new("evening")
    world.use_nodes = True
    tree = world.node_tree
    tree.nodes.clear()
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    sky = _node(tree, "ShaderNodeTexSky", "sky")
    tree.links.new(sky.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    scene = RecordingScene()
    stats = SyncStats()
    sync_world(scene, SimpleNamespace(world=world), stats=stats)
    assert not [call for call in scene.calls if call[0] == "set_background_shader"]
    monkeypatch.setattr(world_sync, "export_world", _disabled)
    constant = RecordingScene()
    sync_world(constant, SimpleNamespace(world=world))
    assert scene.calls == constant.calls
    assert stats.warnings == [
        "sky: the node type ShaderNodeTexSky is not in the node table; evening uses world.color"
    ]


def test_a_material_fallback_reaches_a_recording_warn_once() -> None:
    """E12/E13 through the warning channel: a recording ``warn`` gets the E12 message exactly once.

    The table warns once per material, so two lookups of the fallback material give one entry.
    """
    material = _unknown_node_material("principled material")
    messages: list[str] = []
    table = MaterialTable(RecordingScene(), warn=messages.append)
    table.material_index_of(material)
    table.material_index_of(material)
    assert messages == [
        "lightpath: the node type ShaderNodeLightPath is not in the node table; "
        "principled material uses the constant mapping"
    ]


def test_a_world_fallback_is_warned_once_without_stats() -> None:
    """E16 through the warning channel: with no stats, the world's message is still warned once."""
    world = _world("evening warned")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    _node(tree, "ShaderNodeLightPath", "lightpath")
    expected = (
        "lightpath: the node type ShaderNodeLightPath is not in the node table; "
        "evening warned uses world.color"
    )
    scene = RecordingScene()
    with pytest.warns(UserWarning) as record:
        sync_world(scene, SimpleNamespace(world=world))
    messages = [str(item.message) for item in record if str(item.message) == expected]
    assert messages == [expected]
    assert [call[0] for call in scene.calls] == ["set_background"]


def test_a_world_fallback_reaches_a_recording_warn_once(monkeypatch) -> None:
    """E16 through the warning channel: the world's WarnOnce gets the E16 message, once.

    ``sync_world`` makes its own :class:`WarnOnce`, so the test replaces that class with a recorder
    that appends to a list, and checks the one entry the fallback sends.
    """
    world = _world("evening recorded")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    _node(tree, "ShaderNodeLightPath", "lightpath")
    messages: list[str] = []
    monkeypatch.setattr(world_sync, "WarnOnce", lambda: messages.append)
    scene = RecordingScene()
    sync_world(scene, SimpleNamespace(world=world), stats=SyncStats())
    assert messages == [
        "lightpath: the node type ShaderNodeLightPath is not in the node table; "
        "evening recorded uses world.color"
    ]
