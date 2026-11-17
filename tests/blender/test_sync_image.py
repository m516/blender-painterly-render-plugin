# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The image export (M6b B10, ``sync/image.py``) on bpy 5.2.2.

Each test builds a Blender image, exports it with :func:`export_image` into a recording fake of
``Scene.add_image`` (the call and its arguments are the observable), and compares with a literal.
The colour-space class is the classifier of experiment 013 (X-colour, H2), which needs Blender's
PyOpenColorIO and is not importable in the project venv; the plumbing tests therefore monkeypatch
:func:`classify_colorspace`, and the classifier itself is X-colour's subject. Nothing is rendered;
every expected value is exact.
"""

from __future__ import annotations

import struct
import zlib
from types import SimpleNamespace

import bpy
import numpy as np
import pytest
from painterly.sync import image as sync_image

# The 3 x 2 RGBA byte PNG of T6.8:1870-1871: top scanline first in the file (the file's order).
PNG_TOP = [(255, 0, 0, 255), (0, 128, 255, 128), (7, 10, 13, 0)]
PNG_BOTTOM = [(1, 2, 3, 255), (64, 128, 192, 255), (250, 251, 252, 254)]


class RecordingScene:
    """A fake ``Scene``: logs every ``add_image`` call and its arguments; returns ``answer``."""

    def __init__(self, answer: int = 0) -> None:
        self.answer = answer
        self.calls: list[dict] = []

    def add_image(
        self,
        pixels,
        colorspace="scene_linear",
        alpha_type="auto",
        converted=None,
        interpolation="linear",
        extension="repeat",
        **_,
    ):
        self.calls.append(
            {
                "pixels": pixels,
                "colorspace": colorspace,
                "alpha_type": alpha_type,
                "converted": converted,
                "interpolation": interpolation,
                "extension": extension,
            }
        )
        return self.answer


@pytest.fixture(autouse=True)
def no_sync_cache():
    """No sync is running, so no colour-space class is cached and each call classifies (ADDON-3).

    A test that makes a :class:`~sync.material.MaterialTable` starts a sync, which caches the
    classes of its names; this fixture ends any such sync before and after the test.
    """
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


def _write_png(path, rows) -> str:
    """An 8-bit RGBA PNG written with ``zlib`` and ``struct``; ``rows`` are top scanline first."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    height = len(rows)
    width = len(rows[0])
    scanlines = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in rows)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)
    return str(path)


def _float_image(images, name: str, width: int, height: int, values) -> bpy.types.Image:
    image = bpy.data.images.new(name, width=width, height=height, alpha=True, float_buffer=True)
    images.append(image)
    image.pixels.foreach_set(np.asarray(values, dtype=np.float32).ravel())
    return image


def test_a_byte_image_exports_the_file_bytes(tmp_path, monkeypatch, images):
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear_srgb")
    image = bpy.data.images.load(
        _write_png(tmp_path / "fixture.png", [PNG_TOP, PNG_BOTTOM]), check_existing=False
    )
    images.append(image)
    scene = RecordingScene(answer=0)

    assert sync_image.export_image(scene, image) == 0

    (call,) = scene.calls
    assert call["pixels"].dtype == np.uint8
    assert call["pixels"].shape == (2, 3, 4)
    # Row 0 is the bottom scanline (Image.pixels' order), so no flip is needed.
    expected = [
        [[1, 2, 3, 255], [64, 128, 192, 255], [250, 251, 252, 254]],
        [[255, 0, 0, 255], [0, 128, 255, 128], [7, 10, 13, 0]],
    ]
    assert np.array_equal(call["pixels"], np.array(expected, dtype=np.uint8))
    assert call["colorspace"] == "scene_linear_srgb"
    assert call["alpha_type"] == "unassociated"
    assert call["converted"] is None


def test_a_float_image_exports_its_float32_bits(monkeypatch, images):
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear")
    values = [0.1, 1 / 3, 65504.0, 0.5]
    image = _float_image(images, "export_float", 1, 1, [values])
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    (call,) = scene.calls
    assert call["pixels"].dtype == np.float32
    assert call["pixels"].shape == (1, 1, 4)
    expected = np.array(values, dtype=np.float32)
    assert np.array_equal(call["pixels"].ravel().view(np.uint32), expected.view(np.uint32))
    # A new float image's alpha_mode is STRAIGHT, which maps to unassociated (image.cpp:186-197).
    assert call["alpha_type"] == "unassociated"


def test_the_alpha_type_is_the_images_alpha_mode(monkeypatch, images):
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear_srgb")
    expected = {
        "STRAIGHT": "unassociated",
        "PREMUL": "associated",
        "CHANNEL_PACKED": "channel_packed",
        "NONE": "ignore",
    }
    for mode, alpha_type in expected.items():
        image = bpy.data.images.new(f"export_alpha_{mode}", width=1, height=1, alpha=True)
        images.append(image)
        image.alpha_mode = mode
        scene = RecordingScene()
        sync_image.export_image(scene, image)
        assert scene.calls[0]["alpha_type"] == alpha_type, mode


def test_a_converted_class_image_passes_the_converted_floats(monkeypatch, images):
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "converted")
    monkeypatch.setattr(
        sync_image, "scene_linear_processor", lambda colorspace: lambda rgba: 2 * rgba
    )
    # A byte image: only a byte buffer can be "converted" (a float buffer is scene_linear or data).
    image = bpy.data.images.new("export_converted", width=1, height=1, alpha=True)
    images.append(image)
    image.pixels.foreach_set(np.array([0.2, 0.4, 0.6, 1.0], dtype=np.float32))
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    (call,) = scene.calls
    # The source pixels stay the source, as the file's bytes round(255 * p) (51, 102, 153, 255);
    # the converted floats are a separate argument (image.h:57-75).
    assert call["pixels"].dtype == np.uint8
    assert np.array_equal(call["pixels"], np.array([[[51, 102, 153, 255]]], dtype=np.uint8))
    # The processor sees each b / 255 rounded to half, as Cycles converts a byte image's half
    # storage (blender/image.cpp:135-153): 51 / 255 = 0.2 is not a half, so the rounding shows.
    source = np.array(image.pixels[:], dtype=np.float32).reshape(1, 1, 4)
    expected_input = source.astype(np.float16).astype(np.float32)
    assert not np.array_equal(expected_input, source)
    assert call["colorspace"] == "converted"
    assert call["converted"].dtype == np.float32
    assert np.array_equal(call["converted"], 2 * expected_input)


def test_byte_pixels_as_half_rounds_to_nearest_half():
    # 0.2 lies between the halves 0.199951171875 and 0.2000732421875 (spacing 2^-13 in
    # [0.125, 0.25)); the nearest is the lower one. 1.0 and 0.0 are halves already.
    pixels = np.array([[[0.2, 1.0, 0.0, 1.0]]], dtype=np.float32)
    out = sync_image.byte_pixels_as_half(pixels)
    assert out.dtype == np.float32
    assert out.tolist() == [[[0.199951171875, 1.0, 0.0, 1.0]]]


def _counting_classifier(monkeypatch) -> list[str]:
    """Replace the uncached classifier with a spy; the returned list logs each call's name."""
    calls: list[str] = []

    def spy(name: str) -> str:
        calls.append(name)
        return "scene_linear_srgb"

    monkeypatch.setattr(sync_image, "_classify", spy)
    return calls


def test_within_a_sync_each_name_is_classified_once(monkeypatch):
    """ADDON-3: between ``begin_sync`` and ``end_sync`` a name is classified once."""
    calls = _counting_classifier(monkeypatch)
    sync_image.begin_sync()
    sync_image.classify_colorspace("sRGB")
    sync_image.classify_colorspace("sRGB")
    sync_image.end_sync()
    assert calls == ["sRGB"]


def test_each_begin_sync_starts_the_cache_afresh(monkeypatch):
    """ADDON-3: a ``begin_sync`` while a cache is open still starts afresh.

    Without the reset in ``begin_sync`` the second sync's call would be answered from the first
    sync's cache and make no spy call.
    """
    calls = _counting_classifier(monkeypatch)
    sync_image.begin_sync()
    sync_image.classify_colorspace("sRGB")
    sync_image.begin_sync()
    sync_image.classify_colorspace("sRGB")
    assert calls == ["sRGB", "sRGB"]


def test_a_classify_after_end_sync_is_uncached(monkeypatch):
    """ADDON-3: ``end_sync`` drops the cache, so a call outside a sync classifies every time.

    Without the drop in ``end_sync`` the calls after it would be answered from the cache and make
    no spy call.
    """
    calls = _counting_classifier(monkeypatch)
    sync_image.begin_sync()
    sync_image.classify_colorspace("sRGB")
    sync_image.end_sync()
    sync_image.classify_colorspace("sRGB")
    sync_image.classify_colorspace("sRGB")
    assert calls == ["sRGB", "sRGB", "sRGB"]


def test_the_classifier_needs_pyopencolorio_and_names_it(monkeypatch):
    def missing_module():
        raise ModuleNotFoundError("No module named 'PyOpenColorIO'")

    monkeypatch.setattr(sync_image, "ocio_module", missing_module)
    with pytest.raises(RuntimeError, match="PyOpenColorIO"):
        sync_image.classify_colorspace("sRGB")


class _FakeSpace:
    """A colour space of :class:`_FakeConfig`: only ``isData`` is read before the scan."""

    def __init__(self, is_data: bool) -> None:
        self.is_data = is_data

    def isData(self) -> bool:  # noqa: N802 (OCIO's method name)
        return self.is_data


class _FakeConfig:
    """An OCIO configuration with one colour space, ``"Tagged"``, data or not."""

    def __init__(self, is_data: bool) -> None:
        self.space = _FakeSpace(is_data)

    def getColorSpace(self, name: str):  # noqa: N802 (OCIO's method name)
        return self.space if name == "Tagged" else None


class _FakeOcio:
    """A ``PyOpenColorIO`` stand-in: ``GetCurrentConfig`` is the current configuration (data), and
    ``Config.CreateFromFile`` would be the file's (not data), so the two give different classes."""

    class Config:
        @staticmethod
        def CreateFromFile(path: str) -> _FakeConfig:  # noqa: N802 (OCIO's method name)
            return _FakeConfig(is_data=False)

    @staticmethod
    def GetCurrentConfig() -> _FakeConfig:  # noqa: N802 (OCIO's method name)
        return _FakeConfig(is_data=True)


def test_the_classifier_reads_ocios_current_configuration(monkeypatch):
    # Cycles reads OCIO::GetCurrentConfig() (intern/cycles/util/colorspace.cpp:185, 289), whose
    # scene_linear role is the file's working colour space; the file on disk is always Linear
    # Rec.709 (V1X-COLOUR). Under the fake, only the current configuration says "data".
    monkeypatch.setattr(sync_image, "ocio_module", lambda: _FakeOcio)
    assert sync_image.colour_config().space.is_data is True
    assert sync_image.classify_colorspace("Tagged") == "data"


def test_export_image_returns_the_index_add_image_returned(monkeypatch, images):
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear")
    image = bpy.data.images.new("export_index", width=1, height=1, alpha=True)
    images.append(image)
    assert sync_image.export_image(RecordingScene(answer=7), image) == 7


def test_a_float_image_tagged_srgb_exports_scene_linear(monkeypatch, images):
    # intern/cycles/blender/image.cpp:72-84: a float buffer is already converted on the Blender
    # side, so an sRGB-tagged float image is scene_linear and is not decoded a second time.
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear_srgb")
    image = _float_image(images, "export_float_srgb", 1, 1, [[0.25, 0.5, 0.75, 1.0]])
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    (call,) = scene.calls
    assert call["colorspace"] == "scene_linear"
    assert call["converted"] is None


def test_a_float_image_tagged_non_color_exports_data(monkeypatch, images):
    # The same rule for a data colour space: a float buffer tagged data is data (image.cpp:72-84).
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "data")
    image = _float_image(images, "export_float_data", 1, 1, [[0.25, 0.5, 0.75, 1.0]])
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    (call,) = scene.calls
    assert call["colorspace"] == "data"
    assert call["converted"] is None


def test_a_byte_image_keeps_the_class_of_its_setting(monkeypatch, images):
    # A byte buffer takes its class from the colour-space setting (image.cpp:85-91).
    image = bpy.data.images.new("export_byte_setting", width=1, height=1, alpha=True)
    images.append(image)
    scene = RecordingScene()
    for setting_class in ("scene_linear_srgb", "data", "scene_linear"):
        monkeypatch.setattr(sync_image, "classify_colorspace", lambda name, c=setting_class: c)
        sync_image.export_image(scene, image)
    assert [call["colorspace"] for call in scene.calls] == [
        "scene_linear_srgb",
        "data",
        "scene_linear",
    ]


# The rounding bound of the re-premultiplication test (CLAUDE.md rule 2, float32 round-off). The
# converted pixel is fl(fl(c * fl(1 / a)) * a) with the identity processor: each of the three
# float32 operations has relative error at most u = 2**-24 (round-to-nearest), so the total relative
# error is at most (1 + u)**3 - 1 < 4u = 2**-22. A missing re-premultiplication is off by 1 / a.
FLOAT32_UNIT_ROUNDOFF = 2.0**-24
PREMULTIPLY_RTOL = 4 * FLOAT32_UNIT_ROUNDOFF


def test_each_cycles_extension_is_the_core_extension_it_names(monkeypatch, images):
    """TESTS-8: the Cycles extension names map onto the core's names (``_CORE_EXTENSION``).

    The black entry is the one that matters here: Cycles' ``black`` (Clip) is the core's ``clip``.
    """
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "scene_linear_srgb")
    image = bpy.data.images.new("export_extension", width=1, height=1, alpha=True)
    images.append(image)
    expected = {"periodic": "repeat", "clamp": "extend", "black": "clip", "mirror": "mirror"}
    for cycles_name, core_name in expected.items():
        scene = RecordingScene()
        sync_image.export_image(scene, image, extension=cycles_name)
        assert scene.calls[0]["extension"] == core_name, cycles_name


def test_a_converted_associated_image_is_premultiplied_again(monkeypatch, images):
    """TESTS-6: the converted floats of a premultiplied pixel are premultiplied again.

    The identity processor leaves the straight colour c / a as it is, so the converted colour must
    be c, the premultiplied value the image stores. The alpha is 128 / 255, neither 0 nor 1, so the
    scaled branch runs (image.py converted_pixels). Without the second multiplication the result is
    c / a, about twice c here. The bound PREMULTIPLY_RTOL is the float32 round-off derived above.
    """
    monkeypatch.setattr(sync_image, "classify_colorspace", lambda name: "converted")
    monkeypatch.setattr(sync_image, "scene_linear_processor", lambda colorspace: lambda rgba: rgba)
    image = bpy.data.images.new("export_premultiplied", width=1, height=1, alpha=True)
    images.append(image)
    image.alpha_mode = "PREMUL"
    image.pixels.foreach_set(np.array([64, 32, 128, 128], np.float32) / np.float32(255))
    stored = np.array(image.pixels[:], dtype=np.float32).reshape(1, 1, 4)
    scene = RecordingScene()

    sync_image.export_image(scene, image)

    (call,) = scene.calls
    assert call["alpha_type"] == "associated"
    assert call["converted"].dtype == np.float32
    # The converted pixels are the stored ones widened to half first, as Cycles widens a byte
    # image (byte_pixels_as_half), alpha included: 128 / 255 is not a half.
    rounded = stored.astype(np.float16).astype(np.float32)
    assert np.array_equal(call["converted"][..., 3], rounded[..., 3])
    np.testing.assert_allclose(
        call["converted"][..., :3], rounded[..., :3], rtol=PREMULTIPLY_RTOL, atol=0.0
    )


class _StubSpace:
    """A colour space of a stub configuration: only ``isData()`` (the flag the test varies)."""

    def __init__(self, is_data: bool) -> None:
        self._is_data = is_data

    def isData(self) -> bool:  # noqa: N802 (the PyOpenColorIO name)
        return self._is_data


class _StubProcessor:
    """An identity processor: applying it changes no value."""

    def getDefaultCPUProcessor(self):  # noqa: N802 (the PyOpenColorIO name)
        return self

    def applyRGB(self, rgb) -> None:  # noqa: N803 (the PyOpenColorIO name)
        return None


class _StubConfig:
    """A configuration stub whose only space is ``Non-Color``, with the flag the test gives it."""

    def __init__(self, is_data: bool) -> None:
        self._space = _StubSpace(is_data)

    def getColorSpace(self, name: str):  # noqa: N802 (the PyOpenColorIO name)
        return self._space

    def getProcessor(self, source: str, target: str) -> _StubProcessor:  # noqa: N802
        return _StubProcessor()


def test_a_non_color_space_is_data_by_its_isdata_flag(monkeypatch):
    """TESTS-7: a space whose ``isData()`` is true is data; its transform is not consulted.

    The real Blender configuration is not importable in the project's bpy (no PyOpenColorIO here,
    as test_the_classifier_needs_pyopencolorio_and_names_it notes), so this test stubs the
    configuration. The stub's processor is the identity, which the transform test would class as
    scene_linear: the same space with ``isData()`` false gives scene_linear, so the flag decides.
    """
    monkeypatch.setattr(sync_image, "ocio_module", lambda: SimpleNamespace(Exception=Exception))
    monkeypatch.setattr(sync_image, "colour_config", lambda: _StubConfig(is_data=True))
    assert sync_image.classify_colorspace("Non-Color") == "data"
    monkeypatch.setattr(sync_image, "colour_config", lambda: _StubConfig(is_data=False))
    assert sync_image.classify_colorspace("Non-Color") == "scene_linear"
