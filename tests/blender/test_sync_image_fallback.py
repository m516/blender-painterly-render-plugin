# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The colour spaces of an image without a usable configuration (V1X-OCIO-FALLBACK, sync/image.py).

Two rules, and both are checked here without PyOpenColorIO (the project venv has none):

- an image whose ``colorspace_settings.is_data`` is set is exported as data with no conversion, and
  the configuration is never consulted for it (its tests make the configuration raise);
- a colour space the configuration lacks, in Blender's fallback mode or not, is read as scene linear
  (Cycles and Blender 5.2.2 do the same in fallback mode; image.py's note has the measurements), and
  the sync warns once per image, naming the image, its colour space and the fallback mode.

The configurations are fakes: a configuration with no colour spaces and no scene_linear role is
Blender's fallback configuration (``getRoleColorSpace`` is empty there), and one with the role is an
ordinary configuration that lacks the one colour space.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import bpy
import numpy as np
import pytest
from painterly.sync import image as sync_image
from painterly.sync.geometry import SyncStats
from painterly.sync.material import MaterialTable
from painterly.sync.shader import export as shader_export


class RecordingScene:
    """A ``_painterly.Scene`` stand-in: logs ``add_image`` and gives the other calls an index."""

    def __init__(self) -> None:
        self.images: list[tuple] = []
        self.count = 0

    def add_image(self, pixels, colorspace="scene_linear", alpha_type="auto", converted=None, **_):
        self.images.append((pixels, colorspace, alpha_type, converted))
        return len(self.images) - 1

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.count += 1
        return self.count - 1

    def add_node_material(self, shader) -> int:
        self.count += 1
        return self.count - 1

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.count += 1
        return self.count - 1


class _FallbackConfig:
    """Blender's fallback configuration: one raw space, no roles (measured on Blender 5.2.2)."""

    def getColorSpace(self, name: str):  # noqa: N802 (the PyOpenColorIO name)
        return None

    def getRoleColorSpace(self, role: str):  # noqa: N802 (the PyOpenColorIO name)
        return ""

    def getProcessor(self, source: str, target: str):  # noqa: N802
        raise AssertionError("a space the configuration lacks has no processor to consult")


class _ConfigWithoutOneSpace(_FallbackConfig):
    """An ordinary configuration (its scene_linear role is set) that lacks the colour space."""

    def getRoleColorSpace(self, role: str):  # noqa: N802 (the PyOpenColorIO name)
        return "Linear Rec.709" if role == "scene_linear" else ""


class _Refuses:
    """Stands in for the configuration, and for the classifier, where they must not be consulted."""

    def __call__(self, *args, **kwargs):
        raise AssertionError("the colour-space configuration was consulted")


@pytest.fixture(autouse=True)
def no_sync_cache():
    """No sync is running, so no class is cached and each call classifies (ADDON-3)."""
    sync_image.end_sync()
    yield
    sync_image.end_sync()


@pytest.fixture
def images():
    """The Blender images a test creates; they are removed at teardown."""
    created: list[bpy.types.Image] = []
    yield created
    for image in created:
        bpy.data.images.remove(image)


def _byte_image(images, name: str, colourspace: str, values) -> bpy.types.Image:
    """A byte image of ``values`` (0 to 255 per channel, RGBA, bottom row first)."""
    height, width = len(values), len(values[0])
    image = bpy.data.images.new(name, width=width, height=height, alpha=True)
    images.append(image)
    image.colorspace_settings.name = colourspace
    image.pixels.foreach_set(np.asarray(values, dtype=np.float32).ravel() / np.float32(255))
    return image


def _float_image(images, name: str, colourspace: str, values) -> bpy.types.Image:
    """A float image of ``values`` (RGBA) in ``colourspace``."""
    height, width = len(values), len(values[0])
    image = bpy.data.images.new(name, width=width, height=height, alpha=True, float_buffer=True)
    images.append(image)
    image.colorspace_settings.name = colourspace
    image.pixels.foreach_set(np.asarray(values, dtype=np.float32).ravel())
    return image


def _material(name: str) -> bpy.types.Material:
    """A material with its nodes emptied, so the test adds exactly the nodes it needs."""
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


BYTE_VALUES = [[(255, 128, 0, 255), (1, 2, 3, 4)]]
FLOAT_VALUES = [[(0.25, 0.5, 0.75, 1.0)]]


# The is_data path: no configuration is consulted (image.py image_class, unconfigured_colourspace).


def test_a_data_byte_image_exports_its_bytes_without_the_configuration(monkeypatch, images):
    monkeypatch.setattr(sync_image, "colour_config", _Refuses())
    monkeypatch.setattr(sync_image, "classify_colorspace", _Refuses())
    image = _byte_image(images, "data bytes", "Non-Color", BYTE_VALUES)
    assert image.colorspace_settings.is_data
    scene = RecordingScene()

    assert sync_image.export_image(scene, image) == 0

    ((pixels, colorspace, alpha_type, converted),) = scene.images
    assert colorspace == "data"
    assert alpha_type == "unassociated"
    assert converted is None
    # The bytes are the file's: b / 255 rounded back, with no conversion (export_image's rule).
    assert pixels.dtype == np.uint8
    assert np.array_equal(pixels, np.array([[[255, 128, 0, 255], [1, 2, 3, 4]]], np.uint8))


def test_a_data_float_image_exports_float32_bits_without_the_configuration(monkeypatch, images):
    monkeypatch.setattr(sync_image, "colour_config", _Refuses())
    monkeypatch.setattr(sync_image, "classify_colorspace", _Refuses())
    image = _float_image(images, "data float", "Non-Color", FLOAT_VALUES)
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    ((pixels, colorspace, _, converted),) = scene.images
    assert colorspace == "data"
    assert converted is None
    expected = np.array(FLOAT_VALUES, dtype=np.float32)
    assert np.array_equal(pixels.view(np.uint32), expected.view(np.uint32))


def test_a_data_image_is_never_reported_as_unconfigured(monkeypatch, images):
    monkeypatch.setattr(sync_image, "colour_config", _Refuses())
    image = _byte_image(images, "data unreported", "Non-Color", BYTE_VALUES)
    assert sync_image.unconfigured_colourspace(image) is None


def test_a_data_image_in_a_normal_configuration_is_still_data(monkeypatch, images):
    # is_data decides before the configuration: the same answer the configuration would give.
    monkeypatch.setattr(sync_image, "classify_colorspace", _Refuses())
    image = _byte_image(images, "data normal", "Non-Color", BYTE_VALUES)
    assert sync_image.image_class(image) == "data"


# The fallback path: a colour space the configuration lacks is scene linear, unconverted.


def test_a_space_the_configuration_lacks_is_scene_linear(monkeypatch):
    monkeypatch.setattr(sync_image, "colour_config", lambda: _FallbackConfig())
    monkeypatch.setattr(sync_image, "ocio_module", lambda: SimpleNamespace(Exception=Exception))
    assert sync_image.classify_colorspace("sRGB") == "scene_linear"
    assert sync_image.classify_colorspace("Linear") == "scene_linear"
    assert sync_image.MISSING_COLOURSPACE_CLASS == "scene_linear"


def test_a_byte_srgb_image_in_fallback_exports_its_bytes_as_scene_linear(monkeypatch, images):
    # Blender 5.2.2 in fallback reads an sRGB byte image unconverted (image.py's note), and the
    # export does the same: the bytes as scene_linear, with no converted copy.
    monkeypatch.setattr(sync_image, "colour_config", lambda: _FallbackConfig())
    monkeypatch.setattr(sync_image, "ocio_module", lambda: SimpleNamespace(Exception=Exception))
    image = _byte_image(images, "fallback bytes", "sRGB", BYTE_VALUES)
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    ((pixels, colorspace, alpha_type, converted),) = scene.images
    assert colorspace == "scene_linear"
    assert alpha_type == "unassociated"
    assert converted is None
    assert np.array_equal(pixels, np.array([[[255, 128, 0, 255], [1, 2, 3, 4]]], np.uint8))


def test_a_float_image_in_fallback_exports_scene_linear_floats(monkeypatch, images):
    monkeypatch.setattr(sync_image, "colour_config", lambda: _FallbackConfig())
    image = _float_image(images, "fallback float", "sRGB", FLOAT_VALUES)
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    ((pixels, colorspace, _, converted),) = scene.images
    assert colorspace == "scene_linear"
    assert converted is None
    expected = np.array(FLOAT_VALUES, dtype=np.float32)
    assert np.array_equal(pixels.view(np.uint32), expected.view(np.uint32))


def test_unconfigured_names_the_fallback_mode_and_the_missing_space(monkeypatch, images):
    image = _byte_image(images, "unconfigured fallback", "sRGB", BYTE_VALUES)
    monkeypatch.setattr(sync_image, "colour_config", lambda: _FallbackConfig())
    assert sync_image.unconfigured_colourspace(image) == ("sRGB", True)
    monkeypatch.setattr(sync_image, "colour_config", lambda: _ConfigWithoutOneSpace())
    assert sync_image.unconfigured_colourspace(image) == ("sRGB", False)


def test_a_builtin_name_is_never_unconfigured(monkeypatch, images):
    monkeypatch.setattr(sync_image, "colour_config", _Refuses())
    image = _byte_image(images, "builtin unconfigured", "scene_linear", BYTE_VALUES)
    assert sync_image.unconfigured_colourspace(image) is None


def test_an_ocio_error_reading_the_configuration_is_no_configuration(monkeypatch, images):
    # $OCIO naming an unreadable file makes GetCurrentConfig() raise. The sync must not fail: the
    # configuration is then none (NoConfiguration), so an sRGB image is scene linear, and the
    # colour rows are the textbook ones (test_sync_colour's no-role case).
    class OcioError(Exception):
        pass

    def unreadable():
        raise OcioError("Error could not read '/nonexistent.ocio' OCIO profile.")

    fake = SimpleNamespace(Exception=OcioError, GetCurrentConfig=unreadable)
    monkeypatch.setattr(sync_image, "ocio_module", lambda: fake)
    assert isinstance(sync_image.colour_config(), sync_image.NoConfiguration)
    assert sync_image.classify_colorspace("sRGB") == "scene_linear"
    image = _byte_image(images, "ocio error", "sRGB", BYTE_VALUES)
    assert sync_image.unconfigured_colourspace(image) == ("sRGB", True)
    scene = RecordingScene()
    sync_image.export_image(scene, image)
    assert scene.images[0][1] == "scene_linear"


def test_no_pyopencolorio_gives_no_fallback_message(monkeypatch, images):
    # Without PyOpenColorIO the configuration is unknown: the export reports that, not a fallback.
    def missing_module():
        raise ModuleNotFoundError("No module named 'PyOpenColorIO'")

    monkeypatch.setattr(sync_image, "ocio_module", missing_module)
    image = _byte_image(images, "no ocio", "sRGB", BYTE_VALUES)
    assert sync_image.unconfigured_colourspace(image) is None


# The sync's warning: once per image, from the material path (shader/export.colourspace_messages).


# The Principled BSDF input the sRGB texture of a test material feeds.
_TEXTURE_INPUT = "Base Color"


def _srgb_material(name: str, image: bpy.types.Image) -> bpy.types.Material:
    material = _material(name)
    tree = material.node_tree
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    principled = _node(tree, "ShaderNodeBsdfPrincipled", "principled")
    tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    texture = _node(tree, "ShaderNodeTexImage", "texture")
    texture.image = image
    tree.links.new(texture.outputs["Color"], principled.inputs[_TEXTURE_INPUT])
    return material


def _fallback_sync(monkeypatch, config) -> None:
    monkeypatch.setattr(sync_image, "colour_config", lambda: config)
    monkeypatch.setattr(sync_image, "ocio_module", lambda: SimpleNamespace(Exception=Exception))


def test_a_fallback_image_warns_once_naming_its_space_and_the_fallback(monkeypatch, images):
    _fallback_sync(monkeypatch, _FallbackConfig())
    image = _byte_image(images, "fallback warns", "sRGB", BYTE_VALUES)
    stats = SyncStats()
    table = MaterialTable(RecordingScene(), stats=stats)
    table.material_index_of(_srgb_material("fallback one", image))
    table.material_index_of(_srgb_material("fallback two", image))
    assert stats.warnings == [
        shader_export.COLOURSPACE_FALLBACK_MESSAGE.format(name=image.name, colourspace="sRGB")
    ]
    (message,) = stats.warnings
    assert "'sRGB'" in message and image.name in message and "fallback mode" in message


def test_a_missing_space_outside_fallback_warns_without_the_fallback_wording(monkeypatch, images):
    _fallback_sync(monkeypatch, _ConfigWithoutOneSpace())
    image = _byte_image(images, "missing warns", "sRGB", BYTE_VALUES)
    stats = SyncStats()
    MaterialTable(RecordingScene(), stats=stats).material_index_of(_srgb_material("missing", image))
    assert stats.warnings == [
        shader_export.COLOURSPACE_MISSING_MESSAGE.format(name=image.name, colourspace="sRGB")
    ]
    assert "fallback" not in stats.warnings[0]


def test_a_data_image_in_fallback_has_no_message_and_exports_data(monkeypatch, images):
    _fallback_sync(monkeypatch, _FallbackConfig())
    image = _byte_image(images, "fallback data", "Non-Color", BYTE_VALUES)
    stats = SyncStats()
    scene = RecordingScene()
    MaterialTable(scene, stats=stats).material_index_of(_srgb_material("data fallback", image))
    assert stats.warnings == []
    assert [colourspace for _, colourspace, _, _ in scene.images] == ["data"]


def test_the_warning_is_not_recorded_when_the_export_fails(monkeypatch, images):
    # A material whose graph has a node with no row takes the constant fallback, whose own warning
    # is the one the user sees; the colour-space message is recorded only after a successful export.
    _fallback_sync(monkeypatch, _FallbackConfig())
    image = _byte_image(images, "fallback unexported", "sRGB", BYTE_VALUES)
    material = _srgb_material("fallback unexported material", image)
    tree = material.node_tree
    lightpath = _node(tree, "ShaderNodeAmbientOcclusion", "lightpath")
    tree.links.new(lightpath.outputs["AO"], tree.nodes["principled"].inputs["Roughness"])
    stats = SyncStats()
    MaterialTable(RecordingScene(), stats=stats).material_index_of(material)
    assert stats.warnings
    assert not any("colour space" in message for message in stats.warnings)
