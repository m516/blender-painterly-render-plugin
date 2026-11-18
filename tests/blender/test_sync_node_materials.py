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
import struct
import zlib
from types import SimpleNamespace

import bpy
import numpy as np
import pytest
from painterly.sync import image as sync_image
from painterly.sync import material as material_sync
from painterly.sync import world as world_sync
from painterly.sync.geometry import SyncStats
from painterly.sync.image import TILED_SOURCE
from painterly.sync.material import MaterialTable
from painterly.sync.shader.node_table import PainterlyUnknownNode
from painterly.sync.world import sync_world

from painterly import sync as sync_package

# E1's two lists (test_sync_shader_export.py): a texture coordinate feeds an emission.
E1_NODES_LINKS = (
    [
        ("texture_coordinate", {"from_dupli": False}, {}),
        ("emission", {}, {"Strength": 1.0}),
    ],
    [(0, "Generated", 1, "Color"), (1, "Emission", -1, "Surface")],
)


@pytest.fixture(autouse=True)
def no_sync_cache():
    """Each test starts and ends with no colour-space cache, so no test's classes leak (ADDON-3).

    A test that makes a :class:`~sync.material.MaterialTable` without a ``sync_world`` after it
    leaves the cache open; resetting it here keeps one test's cache from answering the next.
    """
    sync_image.end_sync()
    yield
    sync_image.end_sync()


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

    def set_time(self, seconds: float, frame: float) -> None:
        self.calls.append(("set_time", seconds, frame))

    def add_image(
        self, pixels, colorspace="scene_linear", alpha_type="auto", interpolation="linear", **kwargs
    ) -> int:
        self.calls.append(("add_image", pixels, colorspace, alpha_type, interpolation))
        self.images = getattr(self, "images", 0) + 1
        return self.images - 1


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
    world.node_tree.nodes.clear()
    return world


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _unknown_node_material(name: str) -> bpy.types.Material:
    """E5's material: a Principled surface and a Light Path, which no batch gives a row.

    Batch 11 gives Principled a row, so the no-row node is an extra one. Its Is Camera Ray feeds the
    Roughness, so the output reaches it (Cycles' clean keeps it), and the material falls back.
    An unreached no-row node would not fall back (test_sync_shader_export.py).
    """
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    lightpath = _node(tree, "ShaderNodeAmbientOcclusion", "lightpath")
    tree.links.new(lightpath.outputs["AO"], principled.inputs["Roughness"])
    return material


def test_an_unlinked_surface_material_is_black_on_both_paths(monkeypatch) -> None:
    """ADDON-2: a material whose Surface is unlinked is black, as Cycles renders it.

    The node path adds the graph with no link to the output, which is no closure, so it is black.
    The constant path (the fallback, forced here with ``_disabled``) gives one black diffuse lobe.
    """
    material = _material("unlinked surface")
    tree = material.node_tree
    _node(tree, "ShaderNodeOutputMaterial", "output")
    _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    scene = RecordingScene()
    MaterialTable(scene).material_index_of(material)
    assert [call[0] for call in scene.calls] == ["add_shader", "add_node_material"]
    assert scene.calls[0][2] == []
    monkeypatch.setattr(material_sync, "export_material", _disabled)
    constant = RecordingScene()
    MaterialTable(constant).material_index_of(material)
    assert constant.calls == [
        ("add_material", [("diffuse", (0.0, 0.0, 0.0), 0.0)], (0.0, 0.0, 0.0))
    ]


def test_a_material_without_a_cycles_output_is_black() -> None:
    """ADDON-2: a material with no Cycles output takes the constant path, which is black."""
    material = _material("no output")
    _node(material.node_tree, "ShaderNodeBsdfPrincipled", "principled")
    scene = RecordingScene()
    stats = SyncStats()
    MaterialTable(scene, stats=stats).material_index_of(material)
    assert scene.calls == [("add_material", [("diffuse", (0.0, 0.0, 0.0), 0.0)], (0.0, 0.0, 0.0))]
    assert stats.warnings == []


def test_an_unlinked_surface_world_is_black_through_sync_world() -> None:
    """ADDON-1: ``sync_world`` on a world whose output's Surface is unlinked gives black.

    The Background has no link to the World Output, so the output does not reach it: Cycles' clean
    removes it, the background shader is an empty graph with no closure, and it renders black. The
    world's viewport colour (0.25, 0.5, 0.75) never reaches the core. This locks the node path's
    behaviour through ``sync_world`` (the caller, not ``world_radiance``): a sync that sent such a
    world to its viewport colour would set the background to that colour, and the calls below would
    differ.
    """
    world = _world("unlinked world")
    world.color = (0.25, 0.5, 0.75)
    tree = world.node_tree
    _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    background.inputs["Color"].default_value = (0.25, 0.5, 0.75, 1.0)
    background.inputs["Strength"].default_value = 1.0
    scene = RecordingScene()
    stats = SyncStats()
    sync_world(scene, SimpleNamespace(world=world), stats=stats)
    assert scene.calls == [
        ("add_shader", [], []),
        ("set_background_shader", 0),
    ]
    assert stats.warnings == []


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
        "Painterly: the node 'lightpath' (ShaderNodeAmbientOcclusion) is not supported yet; "
        "material "
        "'principled material' uses constant values instead of its node graph: replace the node "
        "with a supported one (see docs/install.md)"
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
    """E14: a closure zone the output reaches takes the constant mapping with B7's message."""
    material = _material("zone material")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    zone = _node(tree, "NodeClosureInput", "zone")
    tree.links.new(zone.outputs["__extend__"], output.inputs["Surface"])
    scene = RecordingScene()
    stats = SyncStats()
    MaterialTable(scene, stats=stats).material_index_of(material)
    assert [call[0] for call in scene.calls] == ["add_material"]
    monkeypatch.setattr(material_sync, "export_material", _disabled)
    constant = RecordingScene()
    MaterialTable(constant).material_index_of(material)
    assert scene.calls == constant.calls
    assert stats.warnings == [
        "Painterly: the closure zone of node 'zone' is not supported yet; material 'zone material' "
        "uses constant values instead of its node graph: replace the node with a supported one "
        "(see docs/install.md)"
    ]


def test_an_unconnected_repeat_zone_beside_a_principled_exports_normally() -> None:
    """E21: a repeat zone the output does not reach is dropped (shader_graph.cpp:801-860).

    The material exports as the same material without the zone, with no fallback and no warning.
    """
    stats = SyncStats()
    calls = []
    for name, with_zone in (("e21 plane", True), ("e21 control", False)):
        material = _material(name)
        tree = material.node_tree
        output = _node(tree, "ShaderNodeOutputMaterial", "output")
        principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
        tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
        if with_zone:
            _node(tree, "GeometryNodeRepeatInput", "repeat")
        scene = RecordingScene()
        assert MaterialTable(scene, stats=stats).material_index_of(material) == 0
        calls.append(scene.calls)
    assert calls[0] == calls[1]
    assert [call[0] for call in calls[0]] == ["add_shader", "add_node_material"]
    assert stats.warnings == []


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

    The unsupported node is an Ambient Occlusion linked into a Background (N12 step 8: the
    Background has
    a row now, the Ambient Occlusion has none, card 30; IES Texture has a row since V1X-NODES batch
    29).
    """
    _fresh(bpy.data.worlds, "evening")
    world = bpy.data.worlds.new("evening")
    tree = world.node_tree
    tree.nodes.clear()
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    ao = _node(tree, "ShaderNodeAmbientOcclusion", "ao")
    tree.links.new(ao.outputs["AO"], background.inputs["Color"])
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
        "Painterly: the node 'ao' (ShaderNodeAmbientOcclusion) is not supported yet; the world "
        "'evening' "
        "uses constant values instead of its node graph: replace the node with a supported one "
        "(see docs/install.md)"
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
        "Painterly: the node 'lightpath' (ShaderNodeAmbientOcclusion) is not supported yet; "
        "material "
        "'principled material' uses constant values instead of its node graph: replace the node "
        "with a supported one (see docs/install.md)"
    ]


def test_a_world_fallback_is_warned_once_without_stats() -> None:
    """E16 through the warning channel: with no stats, the world's message is still warned once."""
    world = _world("evening warned")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    lightpath = _node(tree, "ShaderNodeAmbientOcclusion", "lightpath")
    tree.links.new(lightpath.outputs["AO"], background.inputs["Strength"])
    expected = (
        "Painterly: the node 'lightpath' (ShaderNodeAmbientOcclusion) is not supported yet; the "
        "world "
        "'evening warned' uses constant values instead of its node graph: replace the node with a "
        "supported one (see docs/install.md)"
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
    lightpath = _node(tree, "ShaderNodeAmbientOcclusion", "lightpath")
    tree.links.new(lightpath.outputs["AO"], background.inputs["Strength"])
    messages: list[str] = []
    monkeypatch.setattr(world_sync, "WarnOnce", lambda: messages.append)
    scene = RecordingScene()
    sync_world(scene, SimpleNamespace(world=world), stats=SyncStats())
    # The constant radiance also warns that Strength is linked (world_radiance), after the fallback.
    assert (
        messages.count(
            "Painterly: the node 'lightpath' (ShaderNodeAmbientOcclusion) is not supported yet; "
            "the "
            "world "
            "'evening recorded' uses constant values instead of its node graph: replace the node "
            "with a supported one (see docs/install.md)"
        )
        == 1
    )


def _png(path, width: int, height: int, rgba) -> str:
    """An 8-bit RGBA PNG of one colour, written with ``zlib`` and ``struct``."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    row = b"\x00" + bytes(rgba) * width
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)
    return str(path)


def _udim(tmp_path) -> bpy.types.Image:
    """A tiled image: tile 1001 is a red 2 x 2 file and tile 1002 a blue 4 x 4 one.

    ``Image.pixels`` and ``Image.size`` read tile 1001 whichever tile is active (checked on Blender
    5.2.2), so the export of this image has tile 1001's 2 x 2 red pixels.
    """
    _png(tmp_path / "udim.1001.png", 2, 2, (255, 0, 0, 255))
    _png(tmp_path / "udim.1002.png", 4, 4, (0, 0, 255, 255))
    image = bpy.data.images.load(str(tmp_path / "udim.1001.png"), check_existing=False)
    image.source = "TILED"
    image.filepath = str(tmp_path / "udim.<UDIM>.png")
    image.reload()
    if 1002 not in [tile.number for tile in image.tiles]:
        image.tiles.new(tile_number=1002)
        image.reload()
    return image


# The Principled BSDF inputs that the image textures of a test material are linked into, in order.
_TEXTURE_INPUTS = ("Base Color", "Emission Color", "Sheen Tint")


def _image_material(name: str, image, *interpolations: str) -> bpy.types.Material:
    """A material whose output takes a Principled BSDF, with one Image Texture per entry.

    Each entry of ``interpolations`` is one Image Texture node of ``image`` with that interpolation,
    linked into its own input of the Principled BSDF (the output reaches it, so the export keeps
    it).
    """
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    for index, interpolation in enumerate(interpolations):
        texture = _node(tree, "ShaderNodeTexImage", f"texture {index}")
        texture.image = image
        texture.interpolation = interpolation
        tree.links.new(texture.outputs["Color"], principled.inputs[_TEXTURE_INPUTS[index]])
    return material


def test_a_tiled_image_warns_once_and_exports_its_first_tile(monkeypatch, tmp_path) -> None:
    """ADDON-4: a UDIM image warns once through the sync's warning path, and exports tile 1001.

    The material has two Image Texture nodes on the image with different interpolations, so the
    image is added twice (one entry per sampling mode), and a second material shares it. The
    warning is still once, and the image is exported at tile 1001's 2 x 2 size.
    """
    monkeypatch.setattr(sync_image, "_classify", lambda name: "scene_linear_srgb")
    image = _udim(tmp_path)
    scene = RecordingScene()
    stats = SyncStats()
    table = MaterialTable(scene, stats=stats)
    table.material_index_of(_image_material("tiled one", image, "Linear", "Closest"))
    table.material_index_of(_image_material("tiled two", image, "Linear"))
    assert stats.warnings == [
        f"Painterly: the image {image.name!r} is tiled (UDIM); only its first tile is exported"
    ]
    exported = [call for call in scene.calls if call[0] == "add_image"]
    assert len(exported) == 2
    first_tile = exported[0][1]
    assert first_tile.shape == (2, 2, 4)
    assert np.array_equal(first_tile, np.tile(np.array([255, 0, 0, 255], np.uint8), (2, 2, 1)))


def test_sync_world_ends_the_sync_so_the_classifier_is_uncached(monkeypatch) -> None:
    """ADDON-3: ``sync_world``, the sync's last step, ends the cache, so a later call classifies.

    The table starts the sync and the first ``sRGB`` call is cached. ``sync_world`` on a world with
    no node tree (the constant path, which needs no image) ends the sync, so the second call makes
    a second spy call. Without the ``end_sync`` in ``sync_world`` the spy would be called once.
    """
    calls: list[str] = []

    def spy(name: str) -> str:
        calls.append(name)
        return "scene_linear_srgb"

    monkeypatch.setattr(sync_image, "_classify", spy)
    MaterialTable(RecordingScene())
    sync_image.classify_colorspace("sRGB")
    sync_world(RecordingScene(), SimpleNamespace(world=None))
    sync_image.classify_colorspace("sRGB")
    assert calls == ["sRGB", "sRGB"]


def test_each_colourspace_name_is_classified_once_in_a_sync(monkeypatch, tmp_path) -> None:
    """ADDON-3: in one sync the classifier runs once per colour-space name, not once per node.

    The material has three Image Texture nodes, two on one sRGB image and one on a linear image, so
    the classifier would be asked for "sRGB" twice and "Linear Rec.709" once without the cache. The
    spy is the uncached classifier, which is what the cache saves. (A data image is not classified
    at all: test_sync_image_fallback.py.)
    """
    monkeypatch.setattr(sync_image, "_sync_classes", None)
    calls: list[str] = []

    def spy(name: str) -> str:
        calls.append(name)
        return "scene_linear" if name == "Linear Rec.709" else "scene_linear_srgb"

    monkeypatch.setattr(sync_image, "_classify", spy)
    srgb = bpy.data.images.new("classify srgb", width=1, height=1, alpha=True)
    data = bpy.data.images.new("classify linear", width=1, height=1, alpha=True)
    data.colorspace_settings.name = "Linear Rec.709"
    material = _material("classify material")
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    images = (("a", srgb), ("b", srgb), ("c", data))
    for (name, image), socket in zip(images, _TEXTURE_INPUTS, strict=True):
        node = _node(tree, "ShaderNodeTexImage", f"texture {name}")
        node.image = image
        tree.links.new(node.outputs["Color"], principled.inputs[socket])
    try:
        MaterialTable(RecordingScene()).material_index_of(material)
    finally:
        bpy.data.images.remove(srgb)
        bpy.data.images.remove(data)
    assert sorted(calls) == ["Linear Rec.709", "sRGB"]


def test_a_world_fallback_keeps_the_background_radiance_on_the_constant_path() -> None:
    """TESTS-10: the fallback's constant radiance is the Background's Color times Strength.

    The world has a Background linked to the output (Color (0.5, 0.25, 1.0), Strength 2.0) and a
    Light Path, which has no row, feeding the Strength, so the node path falls back. The constant
    radiance is
    (1.0, 0.5, 2.0); a fallback forced to black would send (0.0, 0.0, 0.0).
    """
    world = _world("fallback radiance")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    background.inputs["Color"].default_value = (0.5, 0.25, 1.0, 1.0)
    background.inputs["Strength"].default_value = 2.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    lightpath = _node(tree, "ShaderNodeAmbientOcclusion", "lightpath")
    tree.links.new(lightpath.outputs["AO"], background.inputs["Strength"])
    scene = RecordingScene()
    stats = SyncStats()
    sync_world(scene, SimpleNamespace(world=world), stats=stats)
    assert scene.calls == [("set_background", (1.0, 0.5, 2.0))]
    assert len(stats.warnings) == 1


def test_a_tiled_image_in_a_world_warns_into_the_stats_once(monkeypatch, tmp_path) -> None:
    """ADDON-4 for the world: a UDIM image in the world's graph warns through the stats, once.

    The world's node graph exports, so the warning comes from ``sync_world``'s record loop, which
    runs only after the export succeeds. The texture feeds the Background, so the output reaches it.
    """
    monkeypatch.setattr(sync_image, "_classify", lambda name: "scene_linear_srgb")
    image = _udim(tmp_path)
    world = _world("tiled world")
    tree = world.node_tree
    output = _node(tree, "ShaderNodeOutputWorld", "output")
    background = _node(tree, "ShaderNodeBackground", "background")
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    texture = _node(tree, "ShaderNodeTexImage", "texture")
    texture.image = image
    tree.links.new(texture.outputs["Color"], background.inputs["Color"])
    scene = RecordingScene()
    stats = SyncStats()
    sync_world(scene, SimpleNamespace(world=world), stats=stats)
    assert image.source == TILED_SOURCE
    assert [call[0] for call in scene.calls] == ["add_image", "add_shader", "set_background_shader"]
    assert stats.warnings == [
        f"Painterly: the image {image.name!r} is tiled (UDIM); only its first tile is exported"
    ]


def test_build_scene_ends_the_colour_space_cache_when_the_sync_stops_early(monkeypatch) -> None:
    """ADDON-3, TQ7b: a sync that stops before ``sync_world`` still closes the colour-space cache.

    The material table opens the cache, then the geometry sync raises. The cache is closed in the
    ``finally`` of ``build_scene``, so the two later calls each classify (the spy sees two calls);
    without that ``finally`` the cache stays open and the second call is answered from it.
    """
    monkeypatch.setattr(sync_package, "sync_camera", lambda *args, **kwargs: None)

    def stop(*args, **kwargs):
        raise RuntimeError("the sync stops here")

    monkeypatch.setattr(sync_package, "sync_geometry", stop)
    calls: list[str] = []

    def spy(name: str) -> str:
        calls.append(name)
        return "scene_linear_srgb"

    monkeypatch.setattr(sync_image, "_classify", spy)
    with pytest.raises(RuntimeError, match="the sync stops here"):
        # The depsgraph carries the scene's time, which every content sync reads (Scene Time).
        time_scene = SimpleNamespace(
            render=SimpleNamespace(fps=24, fps_base=1.0), frame_current=1, frame_subframe=0.0
        )
        sync_package.build_scene(SimpleNamespace(scene=time_scene), SimpleNamespace(), 4, 4)
    sync_image.classify_colorspace("sRGB")
    sync_image.classify_colorspace("sRGB")
    assert calls == ["sRGB", "sRGB"]
