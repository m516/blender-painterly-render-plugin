# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Node batch 10 (N10): the Image Texture row, its parameters, enums and export on bpy 5.2.2.

The row is checked against its vendored node definition (read from ``third_party/`` and never
written), its parameters against the node's RNA, and the golden scene's exported lists against a
literal. The colour-space class of an sRGB image needs Blender's PyOpenColorIO, which the project
venv does not import (test_sync_image.py), so these tests patch :func:`classify_colorspace` with the
classes the golden scenes' images have (sRGB is ``scene_linear_srgb``, B10's ``_BUILTIN_CLASSES``;
Linear Rec.709 is ``scene_linear``); the golden render uses the real classifier. Every expected
value is a literal compared with exact equality; no tolerance appears.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import _painterly
import bpy
import pytest
from painterly.sync import image as sync_image
from painterly.sync.geometry import SyncStats
from painterly.sync.shader import node_table
from painterly.sync.shader.export import export_graph, export_material, export_world
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import NODE_TABLE, enum_name

from painterly import sync

# tests/blender/<this file> -> the repository root.
REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = REPO / "third_party/cycles/fragments/scene/shader_nodes_cpp/node_define"
BATCH_MODULE = REPO / "tests/blender_it/golden_batch_10_scenes.py"

SOCKET_IN = re.compile(r'SOCKET_IN_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
SOCKET_OUT = re.compile(r'SOCKET_OUT_[A-Z0-9_]+\(\s*\w+\s*,\s*"([^"]+)"')
NODE_TYPE = re.compile(r'NodeType::add\("([a-z_]+)"')
# The enum inserts of ImageTextureNode.inc: insert("<Cycles name>", NODE_IMAGE_PROJ_<X>) and so on.
PROJECTION_ENUM = re.compile(r'projection_enum\.insert\("([a-z_]+)"')
EXTENSION_ENUM = re.compile(r'extension_enum\.insert\("([a-z_]+)"')
INTERPOLATION_ENUM = re.compile(r'interpolation_enum\.insert\("([a-z_]+)"')


def _load_batch_module():
    """``golden_batch_10_scenes.py`` loaded by path, as the golden test loads its scene."""
    spec = importlib.util.spec_from_file_location("golden_batch_10_scenes", BATCH_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def classes(monkeypatch):
    """Patch the classifier: sRGB is scene_linear_srgb, Linear Rec.709 is scene_linear.

    The golden scene's float image is tagged Linear Rec.709 (N10 rulings, after the second run).
    """
    classes = {"sRGB": "scene_linear_srgb", "Linear Rec.709": "scene_linear"}

    def classify(colorspace: str) -> str:
        return classes[colorspace]

    monkeypatch.setattr(node_table, "classify_colorspace", classify)
    monkeypatch.setattr(sync_image, "classify_colorspace", classify)
    return classify


def _reloaded_tree(tmp_path: Path, builder) -> bpy.types.NodeTree:
    """Build a golden scene, write its material to ``tmp_path``, load it back and return its tree.

    The round trip makes the expected values a ``.blend``'s (BRIEF.md:233), as B8's export tests do.
    The image of the material is written with it.
    """
    scene = builder()
    material = scene.objects["GoldenPlane"].data.materials[0]
    path = tmp_path / "fixture.blend"
    bpy.data.libraries.write(str(path), {material})
    with bpy.data.libraries.load(str(path)) as (source, target):
        target.materials = source.materials
    return target.materials[0].node_tree


def test_the_image_texture_row_is_the_vendored_node_definition() -> None:
    """The row names the Cycles type and the sockets of ImageTextureNode.inc (step 2's table).

    The file's ten parameters are SOCKET_STRING, SOCKET_ENUM, SOCKET_FLOAT, SOCKET_INT_ARRAY and
    SOCKET_BOOLEAN, none of which the input and output regexes match, so the test filters the file
    to its ``SOCKET_IN_`` and ``SOCKET_OUT_`` lines, which are the linkable input and the outputs.
    """
    text = (NODE_DEFINE / "ImageTextureNode.inc").read_text(encoding="utf-8")
    assert NODE_TYPE.findall(text) == ["image_texture"]
    assert SOCKET_IN.findall(text) == ["Vector"]
    assert SOCKET_OUT.findall(text) == ["Color", "Alpha"]
    row = NODE_TABLE["ShaderNodeTexImage"]
    assert row.cycles_type == "image_texture"
    assert row.inputs == tuple(SOCKET_IN.findall(text))
    assert row.outputs == tuple(SOCKET_OUT.findall(text))


def test_the_image_texture_parameters_are_the_node_members(classes) -> None:
    """The getter returns the eight members of ``NODE_SOCKET_API`` by name, with the image's values.

    A fresh node has no image: ``filename`` is ``""``, the enums are Cycles' defaults and the
    colour space and alpha type are ``auto``. With an image, the colour space is the class of its
    colour space, the alpha type is ``alpha_type_of`` of its ``alpha_mode``, and the ``image`` entry
    is the image (``export`` replaces it with an index). A generated image has no file, so
    ``filename`` stays ``""``.
    """
    material = bpy.data.materials.new("n10-params")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    node = tree.nodes.new("ShaderNodeTexImage")

    fresh = NODE_TABLE["ShaderNodeTexImage"].parameters(node)
    assert fresh == {
        "filename": "",
        "colorspace": "auto",
        "alpha_type": "auto",
        "projection": "flat",
        "interpolation": "linear",
        "extension": "periodic",
        "projection_blend": 0.0,
        "animated": False,
    }

    image = bpy.data.images.new("n10-probe", 4, 4)
    try:
        node.image = image
        with_image = NODE_TABLE["ShaderNodeTexImage"].parameters(node)
        assert with_image["colorspace"] == "scene_linear_srgb"
        assert with_image["alpha_type"] == "unassociated"
        assert with_image["filename"] == ""
        assert with_image["image"] is image
        assert {key: value for key, value in with_image.items() if key != "image"} == {
            **fresh,
            "colorspace": "scene_linear_srgb",
            "alpha_type": "unassociated",
        }
    finally:
        bpy.data.images.remove(image)
        bpy.data.materials.remove(material)


def test_the_image_texture_enums_are_cycles_node_enum_names() -> None:
    """Each enum's RNA identifiers map onto the NodeEnum names of ImageTextureNode.inc.

    ``projection`` and ``extension`` use the row's own tables, because their RNA identifiers are
    not the lowercase of the Cycles names; ``interpolation`` is the lowercase of its identifiers
    (``enum_name``). Each table's values are checked against the file's own inserts.
    """
    text = (NODE_DEFINE / "ImageTextureNode.inc").read_text(encoding="utf-8")
    assert sorted(PROJECTION_ENUM.findall(text)) == sorted(
        node_table._IMAGE_PROJECTION_NAMES.values()
    )
    assert sorted(EXTENSION_ENUM.findall(text)) == sorted(
        node_table._IMAGE_EXTENSION_NAMES.values()
    )
    assert sorted(INTERPOLATION_ENUM.findall(text)) == sorted(
        enum_name(identifier) for identifier in ("Linear", "Closest", "Cubic", "Smart")
    )
    assert node_table._IMAGE_PROJECTION_NAMES == {
        "FLAT": "flat",
        "BOX": "box",
        "SPHERE": "sphere",
        "TUBE": "tube",
    }
    assert node_table._IMAGE_EXTENSION_NAMES == {
        "REPEAT": "periodic",
        "EXTEND": "clamp",
        "CLIP": "black",
        "MIRROR": "mirror",
    }
    assert [enum_name(identifier) for identifier in ("Linear", "Closest", "Cubic", "Smart")] == [
        "linear",
        "closest",
        "cubic",
        "smart",
    ]


def test_the_image_texture_scene_exports_these_lists(tmp_path: Path, classes) -> None:
    """The golden scene's exported lists, with the image's entry as its name.

    The node order is the tree's own (B7's walk); ``Vector`` is linked from the Texture Coordinate's
    ``UV``, so no default is exported for it; the Emission's ``Color`` is linked, so only its
    ``Strength`` is; ``colorspace`` is ``scene_linear`` (the Linear Rec.709 class, classify above),
    and ``interpolation`` is ``closest`` (the golden scene's node, see its module).
    """
    builder = _load_batch_module().image_texture_float_scene
    tree = _reloaded_tree(tmp_path, builder)
    nodes, links = export_graph(flatten_tree(tree))
    named = [
        (cycles_type, {k: (v.name if k == "image" else v) for k, v in params.items()}, defaults)
        for cycles_type, params, defaults in nodes
    ]
    expected_nodes = [
        ("texture_coordinate", {"from_dupli": False}, {}),
        (
            "image_texture",
            {
                "filename": "",
                "colorspace": "scene_linear",
                "alpha_type": "unassociated",
                "projection": "flat",
                "interpolation": "closest",
                "extension": "periodic",
                "projection_blend": 0.0,
                "animated": False,
                # The builder's "golden_float" is still in the session when the material is loaded
                # back, so the loaded image takes Blender's next free name.
                "image": "golden_float.001",
            },
            {},
        ),
        ("emission", {}, {"Strength": 1.0}),
    ]
    assert named == expected_nodes
    assert links == [
        (0, "UV", 1, "Vector"),
        (1, "Color", 2, "Color"),
        (2, "Emission", -1, "Surface"),
    ]


class FakeCore:
    """A recording fake of ``_painterly.Scene``'s image and shader methods (the calls made)."""

    def __init__(self) -> None:
        self.images: list[tuple[object, dict]] = []
        self.shaders: list[list] = []
        self.materials: list[int] = []
        self.background: int | None = None

    def add_image(self, pixels, **kwargs) -> int:
        self.images.append((pixels, kwargs))
        return len(self.images) - 1

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.shaders.append(nodes)
        return len(self.shaders) - 1

    def add_node_material(self, shader: int) -> int:
        self.materials.append(shader)
        return len(self.materials) - 1

    def set_background_shader(self, shader: int) -> None:
        self.background = shader


def test_one_sync_adds_a_shared_image_once(tmp_path: Path, classes) -> None:
    """Two materials and a world that use one image add it once, and each node takes its index.

    ``export_material`` and ``export_world`` take the sync's ``images`` dict, which
    ``MaterialTable``
    holds. A call without a dict is a sync of its own, so it adds the image again.
    """
    builder = _load_batch_module().image_texture_float_scene
    tree = _reloaded_tree(tmp_path, builder)
    core = FakeCore()
    images: dict = {}
    first = export_material(core, flatten_tree(tree), images)
    second = export_material(core, flatten_tree(tree), images)
    assert (first, second) == (0, 1)
    assert len(core.images) == 1
    assert list(images.values()) == [0]
    for nodes in core.shaders:
        (_, parameters, _) = [node for node in nodes if node[0] == "image_texture"][0]
        assert parameters["image"] == 0

    export_world(core, flatten_tree(tree), images)
    assert len(core.images) == 1
    assert core.background == 2

    # Without a shared dict each call adds the image: the rule is the dict, not the call.
    export_material(core, flatten_tree(tree))
    assert len(core.images) == 2


def _image_material(name: str, image: bpy.types.Image, interpolation: str) -> bpy.types.Material:
    """A material whose Emission reads ``image`` with ``interpolation`` (a Blender enum name)."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    image_node = tree.nodes.new("ShaderNodeTexImage")
    image_node.image = image
    image_node.interpolation = interpolation
    tree.links.new(image_node.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return material


def test_one_image_sampled_two_ways_is_two_core_images(classes) -> None:
    """One Blender image sampled Closest by one node and Linear by another gives two core images.

    The core keeps the sampling with each image (ImageParams), so the sync's images dict keys an
    image by ``(image, interpolation, extension)``. Each node takes its own index: the Closest node
    0 and the Linear node 1. The test fails when the key drops the interpolation (N10 rulings,
    after the fourth run): the second node then reuses index 0 and only one image is added.
    """
    image = bpy.data.images.new("n10-two-ways", 4, 4)
    closest = _image_material("n10-closest", image, "Closest")
    linear = _image_material("n10-linear", image, "Linear")
    try:
        core = FakeCore()
        images: dict = {}
        export_material(core, flatten_tree(closest.node_tree), images)
        export_material(core, flatten_tree(linear.node_tree), images)
        assert len(core.images) == 2
        assert [kwargs["interpolation"] for _, kwargs in core.images] == ["closest", "linear"]
        indices = []
        for nodes in core.shaders:
            (_, parameters, _) = [node for node in nodes if node[0] == "image_texture"][0]
            indices.append((parameters["interpolation"], parameters["image"]))
        assert indices == [("closest", 0), ("linear", 1)]
    finally:
        bpy.data.materials.remove(closest)
        bpy.data.materials.remove(linear)
        bpy.data.images.remove(image)


def test_a_node_without_an_image_exports_no_image_parameter(tmp_path: Path, classes) -> None:
    """A node with no image exports no ``image`` (the N10 ruling: the core then reports the empty
    handle at compile); its other parameters are the fresh node's."""
    material = bpy.data.materials.new("n10-no-image")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    image_node = tree.nodes.new("ShaderNodeTexImage")
    tree.links.new(image_node.outputs["Color"], output.inputs["Surface"])
    try:
        nodes, links = export_graph(flatten_tree(tree))
        ((cycles_type, parameters, defaults),) = nodes
        assert cycles_type == "image_texture"
        assert "image" not in parameters
        assert parameters["colorspace"] == "auto"
        assert defaults == {"Vector": (0.0, 0.0, 0.0)}
        assert links == [(0, "Color", -1, "Surface")]
    finally:
        bpy.data.materials.remove(material)


class CountingScene(_painterly.Scene):
    """The real core scene, which counts the images it is given."""

    def __init__(self) -> None:
        super().__init__()
        self.image_adds = 0

    def add_image(self, *args, **kwargs) -> int:
        self.image_adds += 1
        return super().add_image(*args, **kwargs)


def test_build_scene_adds_an_image_shared_by_a_material_and_the_world_once(
    classes, addon, monkeypatch
) -> None:
    """build_scene gives sync_world the sync's one images dict, so a shared image is added once.

    The golden plane's material and the scene's world both sample one image with the same
    interpolation (Closest) and extension (the default). ``MaterialTable`` holds the sync's dict;
    without it, :func:`sync.world.sync_world` starts a dict of its own and adds the image again, so
    the core counts two adds instead of one.
    """
    scene = _load_batch_module().image_texture_float_scene()
    image = scene.objects["GoldenPlane"].data.materials[0].node_tree.nodes["image"].image
    world = bpy.data.worlds.new("N10 shared world")
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    # An Emission, not a Background: the node table has the former, so the world takes the
    # node-graph export (and its images) rather than the constant fallback.
    emit = tree.nodes.new("ShaderNodeEmission")
    image_node = tree.nodes.new("ShaderNodeTexImage")
    image_node.image = image
    image_node.interpolation = "Closest"
    tree.links.new(image_node.outputs["Color"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    scene.world = world
    window = bpy.context.window
    previous = window.scene
    window.scene = scene
    monkeypatch.setattr(_painterly, "Scene", CountingScene)
    try:
        bpy.context.view_layer.update()
        stats = SyncStats()
        scene_core = sync.build_scene(
            bpy.context.evaluated_depsgraph_get(), scene.painterly, 16, 16, stats
        )
    finally:
        window.scene = previous
        scene.world = None
        bpy.data.worlds.remove(world)

    # No fallback: the world took the node-graph export, so its image was offered to the core.
    assert stats.warnings == []
    assert scene_core.image_adds == 1


def test_the_image_texture_getters_read_non_default_values() -> None:
    """TESTS-2: the Image Texture getters return the node's values, not the defaults.

    The defaults are projection ``flat``, ``projection_blend`` 0.0, extension ``periodic``; this
    node sets projection BOX, ``projection_blend`` 0.25 (exact in float32), extension CLIP and
    interpolation Closest, so a getter that returned a fixed value fails here.
    """
    material = bpy.data.materials.new("n10-getters")
    try:
        tree = material.node_tree
        tree.nodes.clear()
        node = tree.nodes.new("ShaderNodeTexImage")
        node.projection = "BOX"
        node.projection_blend = 0.25
        node.extension = "CLIP"
        node.interpolation = "Closest"
        params = NODE_TABLE["ShaderNodeTexImage"].parameters(node)
        assert params["projection"] == "box"
        assert params["projection_blend"] == 0.25
        assert params["extension"] == "black"
        assert params["interpolation"] == "closest"
    finally:
        bpy.data.materials.remove(material)
