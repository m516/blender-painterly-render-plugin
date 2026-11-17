# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Animated images are read as Cycles reads them (V1X-N10b).

Cycles reads a sequence's file of the scene frame (``intern/cycles/blender/shader.cpp:966``,
``util.h:306-316``), and its ``animated`` flag is ``is_image_animated()`` (``shader.cpp:296-302``).
The node's image user holds the frame: Blender computes ``ImageUser.frame_current`` on the evaluated
node tree, so these tests read the materials of an evaluated depsgraph, as the sync does. Every
expected value is a literal, compared exactly.
"""

from __future__ import annotations

from pathlib import Path

import bpy
import pytest
from painterly.sync import image as sync_image
from painterly.sync.shader import node_table
from painterly.sync.shader.export import (
    animated_image_messages,
    export_material,
)
from painterly.sync.shader.flatten import flatten_tree

RED = (1.0, 0.0, 0.0, 1.0)
BLUE = (0.0, 0.0, 1.0, 1.0)
RED_BYTES = [255, 0, 0, 255]
BLUE_BYTES = [0, 0, 255, 255]


@pytest.fixture(autouse=True)
def srgb_class(monkeypatch):
    """sRGB is ``scene_linear_srgb`` (B10's builtin classes), so no PyOpenColorIO is needed."""

    def classify(colorspace: str) -> str:
        return "scene_linear_srgb"

    monkeypatch.setattr(sync_image, "classify_colorspace", classify)
    monkeypatch.setattr(node_table, "classify_colorspace", classify)


class FakeCore:
    """A recording fake of ``_painterly.Scene``: the images, shaders and materials added."""

    def __init__(self) -> None:
        self.images: list[dict] = []
        self.shaders: list[list] = []

    def add_image(self, pixels, **kwargs) -> int:
        self.images.append({"pixels": pixels, **kwargs})
        return len(self.images) - 1

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.shaders.append(nodes)
        return len(self.shaders) - 1

    def add_node_material(self, shader: int) -> int:
        return shader


def _solid(width: int, height: int, colour) -> list[float]:
    return [channel for _ in range(width * height) for channel in colour]


def _save_frame(path: Path, colour) -> None:
    image = bpy.data.images.new(path.stem, 2, 2, alpha=True)
    image.pixels.foreach_set(_solid(2, 2, colour))
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


@pytest.fixture
def sequence_dir(tmp_path: Path) -> Path:
    """A folder with two 2x2 frames: frame 1 is red, frame 2 is blue."""
    _save_frame(tmp_path / "frame_0001.png", RED)
    _save_frame(tmp_path / "frame_0002.png", BLUE)
    return tmp_path


@pytest.fixture
def scene_objects():
    """Blender data a test creates (a plane with one material per test); removed at teardown."""
    created: list = []
    yield created
    for datablock in created:
        if isinstance(datablock, bpy.types.Object):
            mesh = datablock.data
            bpy.data.objects.remove(datablock)
            bpy.data.meshes.remove(mesh)
        elif isinstance(datablock, bpy.types.Material):
            bpy.data.materials.remove(datablock)
        else:
            bpy.data.images.remove(datablock)


def _load_sequence(sequence_dir: Path, created: list) -> bpy.types.Image:
    bpy.ops.image.open(
        filepath=str(sequence_dir / "frame_0001.png"),
        directory=str(sequence_dir),
        files=[{"name": "frame_0001.png"}, {"name": "frame_0002.png"}],
        relative_path=False,
        show_multiview=False,
    )
    sequence = [image for image in bpy.data.images if image.source == "SEQUENCE"][-1]
    created.append(sequence)
    return sequence


def _material_with_image(name: str, image, created: list, auto_refresh: bool, offset: int = 0):
    """An Emission material whose Image Texture reads ``image``; its plane is in the scene."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    created.append(material)
    tree = material.node_tree
    for node in list(tree.nodes):
        if node.bl_idname != "ShaderNodeOutputMaterial":
            tree.nodes.remove(node)
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.image_user.use_auto_refresh = auto_refresh
    texture.image_user.frame_start = 1
    texture.image_user.frame_duration = 2
    texture.image_user.frame_offset = offset
    emit = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(texture.outputs["Color"], emit.inputs["Color"])
    output = tree.get_output_node("CYCLES")
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    created.append(obj)
    return material


def _evaluated_material(material, name: str) -> bpy.types.Material:
    """The evaluated copy of ``material`` on its plane, as the sync reads it (the frame is set)."""
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    obj = bpy.context.scene.objects[name]
    return obj.evaluated_get(depsgraph).material_slots[0].material


def _texture_node(material) -> bpy.types.Node:
    return [node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeTexImage"][0]


def _image_parameters(material) -> dict:
    return node_table.NODE_TABLE["ShaderNodeTexImage"].parameters(_texture_node(material))


def _export(material) -> FakeCore:
    core = FakeCore()
    export_material(core, flatten_tree(material.node_tree), {})
    return core


@pytest.fixture
def frame_scene():
    """The scene's frame is restored after each test."""
    scene = bpy.context.scene
    saved = scene.frame_current
    yield scene
    scene.frame_set(saved)


def test_a_still_image_is_not_animated_and_exports_its_own_pixels(scene_objects, frame_scene):
    image = bpy.data.images.new("animation_still", 2, 2, alpha=True)
    scene_objects.append(image)
    image.pixels.foreach_set(_solid(2, 2, BLUE))
    material = _material_with_image("animation_still_mat", image, scene_objects, True)
    material = _evaluated_material(material, "animation_still_mat")
    params = _image_parameters(material)
    assert params["animated"] is False
    assert "image_frame_file" not in params

    core = _export(material)

    assert len(core.images) == 1
    assert core.images[0]["pixels"].tolist() == [[BLUE_BYTES] * 2] * 2


def test_a_sequence_with_auto_refresh_is_animated_and_names_the_scene_frame(
    sequence_dir, scene_objects, frame_scene
):
    sequence = _load_sequence(sequence_dir, scene_objects)
    material = _material_with_image("animation_seq_mat", sequence, scene_objects, True)
    frame_scene.frame_set(2)
    material = _evaluated_material(material, "animation_seq_mat")

    params = _image_parameters(material)

    assert params["animated"] is True
    assert params["image_frame_file"] == str(sequence_dir / "frame_0002.png")


def test_the_export_of_a_sequence_is_the_frame_of_the_scene_frame(
    sequence_dir, scene_objects, frame_scene
):
    sequence = _load_sequence(sequence_dir, scene_objects)
    material = _material_with_image("animation_frames_mat", sequence, scene_objects, True)

    frame_scene.frame_set(1)
    red = _export(_evaluated_material(material, "animation_frames_mat"))
    frame_scene.frame_set(2)
    blue = _export(_evaluated_material(material, "animation_frames_mat"))

    assert red.images[0]["pixels"].tolist() == [[RED_BYTES] * 2] * 2
    assert blue.images[0]["pixels"].tolist() == [[BLUE_BYTES] * 2] * 2


def test_a_sequence_without_auto_refresh_is_still_and_keeps_its_current_pixels(
    sequence_dir, scene_objects, frame_scene
):
    """Blender leaves the frame of an image user without auto refresh at 0 (measured), so such a
    sequence has no frame file and is not read at the scene frame (V1X-N10b, open question)."""
    sequence = _load_sequence(sequence_dir, scene_objects)
    material = _material_with_image("animation_still_seq", sequence, scene_objects, False)
    frame_scene.frame_set(2)
    material = _evaluated_material(material, "animation_still_seq")

    params = _image_parameters(material)

    assert params["animated"] is False
    assert "image_frame_file" not in params


def test_two_materials_on_one_frame_share_one_core_image(sequence_dir, scene_objects, frame_scene):
    """One sync's images dict adds the frame once, as for a still image (N10 rulings)."""
    sequence = _load_sequence(sequence_dir, scene_objects)
    first = _material_with_image("animation_shared_a", sequence, scene_objects, True)
    second = _material_with_image("animation_shared_b", sequence, scene_objects, True)
    frame_scene.frame_set(2)
    first = _evaluated_material(first, "animation_shared_a")
    second = _evaluated_material(second, "animation_shared_b")
    core = FakeCore()
    images: dict = {}
    export_material(core, flatten_tree(first.node_tree), images)
    export_material(core, flatten_tree(second.node_tree), images)

    assert len(core.images) == 1
    assert list(images.values()) == [0]


def test_a_missing_frame_file_exports_the_current_frame_and_warns(
    sequence_dir, scene_objects, frame_scene
):
    sequence = _load_sequence(sequence_dir, scene_objects)
    material = _material_with_image("animation_missing_mat", sequence, scene_objects, True)
    frame_scene.frame_set(2)
    material = _evaluated_material(material, "animation_missing_mat")
    (sequence_dir / "frame_0002.png").unlink()

    messages = animated_image_messages(flatten_tree(material.node_tree))

    assert messages == [
        "Painterly: the image 'frame_0001.png' has no file for its frame "
        f"{str(sequence_dir / 'frame_0002.png')!r}: its pixels are the frame Blender holds now, "
        "not the frame of the scene"
    ]


def test_a_readable_sequence_has_no_animation_message(sequence_dir, scene_objects, frame_scene):
    sequence = _load_sequence(sequence_dir, scene_objects)
    material = _material_with_image("animation_readable_mat", sequence, scene_objects, True)
    frame_scene.frame_set(2)
    material = _evaluated_material(material, "animation_readable_mat")

    assert animated_image_messages(flatten_tree(material.node_tree)) == []


def test_the_animated_flag_is_the_sequence_with_auto_refresh(sequence_dir, scene_objects):
    sequence = _load_sequence(sequence_dir, scene_objects)
    refreshed = _material_with_image("animation_flag_on", sequence, scene_objects, True)
    stale = _material_with_image("animation_flag_off", sequence, scene_objects, False)
    on = _image_parameters(_evaluated_material(refreshed, "animation_flag_on"))
    off = _image_parameters(_evaluated_material(stale, "animation_flag_off"))
    assert on["animated"] is True
    assert off["animated"] is False
