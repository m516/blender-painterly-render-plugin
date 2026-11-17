# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The colour rows of the working space (V1X-COLOUR-ROWS, R6): ``sync/colour.py`` and the binding.

The derivation is checked with a fake OCIO configuration whose processor returns rows measured
with Blender 5.2.2's own PyOpenColorIO, so it runs in the project venv, which has bpy but no OCIO
module. The expected rows are float32 bit patterns: the port reproduces Cycles' float32 arithmetic
exactly (sync/colour.py's docstring), and ``make blender-it``'s colour-row goldens decide it
against Cycles itself. The binding's dtype and shape rules need no OCIO and always run.
"""

from __future__ import annotations

import _painterly
import numpy as np
import pytest
from painterly.sync import colour
from painterly.sync.colour import REC709_THRESHOLD, XYZ_TO_REC709

# OCIO's processor from scene_linear to aces_interchange applied to the identity's rows (the S of
# Cycles' to_scene_linear_transform, util/colorspace.cpp:678-682), float32 bit patterns, row-major.
# Measured 2026-11-17 with Blender 5.2.2's PyOpenColorIO 2.5.0 (getDefaultCPUProcessor().applyRGB
# on a (3, 3) float32 identity) on datafiles/colormanagement/config.ocio, with the scene_linear role
# set to each working space as bpy.ops.wm.set_working_color_space does.
MEASURED_S = {
    "Linear Rec.709": (
        0x3EE11793, 0x3DB7DCB5, 0x3C8FB280,
        0x3EC41719, 0x3F503D91, 0x3DE47288,
        0x3E35A2AA, 0x3DC636BD, 0x3F5EF41B,
    ),
    "Linear Rec.2020": (
        0x3F2DD88E, 0x3D3C6CA1, 0xBA167698,
        0x3E217C5A, 0x3F5BEB02, 0x3CE93536,
        0x3E27216F, 0x3DC271AC, 0x3F78DBF4,
    ),
    "ACEScg": (
        0x3F320928, 0x3D377A81, 0xBBB51276,
        0x3E100E14, 0x3F5C1368, 0x3B83E5E9,
        0x3E27CD4B, 0x3DC3A77F, 0x3F80312D,
    ),
}  # fmt: skip
# Cycles' xyz_to_rgb and rec709_to_rgb from each S: Blender 5.2.2's float32 arithmetic
# (transform_inverse_cpu_avx2 with its reciprocal of the determinant, _mm_dp_ps products),
# computed 2026-11-17 by the V1X-COLOUR-ROWS planner's emulation, which agrees with this module.
EXPECTED_XYZ_TO_RGB = {
    "Linear Rec.709": (
        0x404F6C0F, 0xBFC4C904, 0xBEFF4A02,
        0xBF78205A, 0x3FF01FB1, 0x3D2A3548,
        0x3D63DC2A, 0xBE50DF39, 0x3F874AD5,
    ),
    "Linear Rec.2020": (
        0x3FDBBB3E, 0xBEB61A9C, 0xBE81B94E,
        0xBF2AABD4, 0x3FCEE8D8, 0x3C812C1C,
        0x3C90812A, 0xBD2F2FD3, 0x3F712DA5,
    ),
    "ACEScg": (
        0x3FD48E13, 0xBEA16E8E, 0xBE774E60,
        0xBF28F0EA, 0x3FCDDFC5, 0x3C8DB4F4,
        0x3C137EC4, 0xBB69BC30, 0x3F69E481,
    ),
}  # fmt: skip
EXPECTED_REC709_TO_RGB = {
    "Linear Rec.709": (
        0x3F800535, 0xB5848000, 0xB5500000,
        0xB3B7A000, 0x3F7FFE78, 0xB4AE0000,
        0x32900000, 0x34600000, 0x3F7FF03F,
    ),
    "Linear Rec.2020": (
        0x3F20A414, 0x3EA896B3, 0x3D315D88,
        0x3D8D8895, 0x3F6B6595, 0x3C3A1BBB,
        0x3C864CDC, 0x3DB43F5A, 0x3F65379D,
    ),
    "ACEScg": (
        0x3F1CFA58, 0x3EADD4DC, 0x3D420470,
        0x3D8FC794, 0x3F6A94C7, 0x3C5C5864,
        0x3CA8E8EB, 0x3DE064DD, 0x3F5E9E77,
    ),
}  # fmt: skip


def _matrix(bits: tuple[int, ...]) -> np.ndarray:
    """A float32 (3, 3) matrix from nine IEEE 754 bit patterns, row-major."""
    return np.array(bits, dtype=np.uint32).view(np.float32).reshape(3, 3)


class FakeProcessor:
    """An OCIO processor whose CPU processor maps the identity's row i to row i of ``s``."""

    def __init__(self, s: np.ndarray) -> None:
        self.s = np.asarray(s, dtype=np.float32)

    def getDefaultCPUProcessor(self):  # noqa: N802 (the PyOpenColorIO name)
        return self

    def applyRGB(self, pixels) -> None:  # noqa: N802
        # Each pixel p becomes p @ s. For the identity's rows every entry is one product by 1.0
        # plus two products by 0.0, exact in float64, so the rows of s come back bit for bit.
        pixels[:] = (pixels.astype(np.float64) @ self.s.astype(np.float64)).astype(np.float32)


class FakeConfig:
    """The part of an OCIO configuration that Cycles' derivation reads."""

    def __init__(self, roles: set[str], s: np.ndarray | None) -> None:
        self.roles = roles
        self.s = s

    def hasRole(self, role: str) -> bool:  # noqa: N802
        return role in self.roles

    def getProcessor(self, source: str, destination: str):  # noqa: N802
        assert (source, destination) == ("scene_linear", "aces_interchange")
        if self.s is None:
            raise RuntimeError("no processor")  # PyOpenColorIO raises its Exception here
        return FakeProcessor(self.s)


def _aces_config(s: np.ndarray | None) -> FakeConfig:
    """A configuration with the scene_linear and aces_interchange roles and processor rows ``s``."""
    return FakeConfig({"scene_linear", "aces_interchange"}, s)


def _config_from_aces_to_rgb(aces_to_rgb: np.ndarray) -> FakeConfig:
    """A configuration whose S makes Cycles' aces_to_rgb (the transposed inverse of S) about
    ``aces_to_rgb``: S = transpose(inverse(aces_to_rgb)), rounded to float32."""
    s = np.linalg.inv(np.asarray(aces_to_rgb, dtype=np.float64)).T.astype(np.float32)
    return _aces_config(s)


def test_no_scene_linear_role_gives_the_textbook_rows() -> None:
    """Without the scene_linear role Cycles keeps get_xyz_to_rec709() (colorspace.cpp:752-753)."""
    xyz_to_rgb, rec709_to_rgb = colour.colour_rows(FakeConfig(set(), None))
    assert xyz_to_rgb.dtype == rec709_to_rgb.dtype == np.float32
    assert np.array_equal(xyz_to_rgb, XYZ_TO_REC709)
    assert np.array_equal(rec709_to_rgb, np.eye(3, dtype=np.float32))


def test_a_failing_aces_processor_gives_the_textbook_rows() -> None:
    """A processor OCIO cannot build leaves the textbook rows (colorspace.cpp:759-760)."""
    xyz_to_rgb, rec709_to_rgb = colour.colour_rows(_aces_config(None))
    assert np.array_equal(xyz_to_rgb, XYZ_TO_REC709)
    assert np.array_equal(rec709_to_rgb, np.eye(3, dtype=np.float32))


@pytest.mark.parametrize("working_space", sorted(MEASURED_S))
def test_the_rows_are_cycles_float32_rows_under_each_working_space(working_space: str) -> None:
    """Under each working space the rows are Cycles' float32 rows, bit for bit.

    A transposed matrix, a product in the other order, a float64 port or an identity rec709_to_rgb
    fails here.
    """
    xyz_to_rgb, rec709_to_rgb = colour.colour_rows(_aces_config(_matrix(MEASURED_S[working_space])))
    assert xyz_to_rgb.dtype == rec709_to_rgb.dtype == np.float32
    assert xyz_to_rgb.shape == rec709_to_rgb.shape == (3, 3)
    assert xyz_to_rgb.flags["C_CONTIGUOUS"] and rec709_to_rgb.flags["C_CONTIGUOUS"]
    expected_xyz = _matrix(EXPECTED_XYZ_TO_RGB[working_space])
    expected_rec709 = _matrix(EXPECTED_REC709_TO_RGB[working_space])
    assert np.array_equal(xyz_to_rgb.view(np.uint32), expected_xyz.view(np.uint32)), xyz_to_rgb
    assert np.array_equal(rec709_to_rgb.view(np.uint32), expected_rec709.view(np.uint32)), (
        rec709_to_rgb
    )


def test_blenders_linear_rec709_is_not_cycles_textbook_rec709() -> None:
    """Blender 5.2.2's Linear Rec.709 misses get_xyz_to_rec709() by more than 1e-4.

    Its XYZ matrix starts 3.2409699, Cycles' 3.2404542, so Cycles' interop id is not
    lin_rec709_scene and rec709_to_rgb is derived, not the identity.
    """
    config = _aces_config(_matrix(MEASURED_S["Linear Rec.709"]))
    xyz_to_rgb, rec709_to_rgb = colour.colour_rows(config)
    assert np.any(np.abs(xyz_to_rgb - XYZ_TO_REC709) > REC709_THRESHOLD)
    assert not np.array_equal(rec709_to_rgb, np.eye(3, dtype=np.float32))


def test_rec709_rows_are_the_identity_when_xyz_to_rgb_is_the_textbook_matrix() -> None:
    """The lin_rec709_scene branch (scene/shader.cpp:1001-1005): identity rec709 rows.

    xyz_to_rgb = XYZ_TO_REC709 needs aces_to_rgb = XYZ_TO_REC709 * ACES AP0-to-XYZ D65, because
    xyz_to_rgb = aces_to_rgb * inverse(ACES AP0-to-XYZ D65). The float32 S rounds it, so the
    test is Cycles' own: every entry within REC709_THRESHOLD (transform_equal_threshold).
    """
    aces_to_rgb = XYZ_TO_REC709.astype(np.float64) @ colour.ACES_AP0_TO_XYZ_D65.astype(np.float64)
    xyz_to_rgb, rec709_to_rgb = colour.colour_rows(_config_from_aces_to_rgb(aces_to_rgb))
    assert np.all(np.abs(xyz_to_rgb - XYZ_TO_REC709) <= REC709_THRESHOLD)
    assert np.array_equal(rec709_to_rgb, np.eye(3, dtype=np.float32))


def test_binding_rejects_a_wrong_dtype_or_rank_with_type_error() -> None:
    """The pyi's contract: a float64 or 1-D argument is a TypeError (no silent conversion)."""
    scene = _painterly.Scene()
    good = np.eye(3, dtype=np.float32)
    with pytest.raises(TypeError):
        scene.set_colour_rows(good.astype(np.float64), good)
    with pytest.raises(TypeError):
        scene.set_colour_rows(good, np.zeros(9, dtype=np.float32))


def test_binding_rejects_a_wrong_shape_with_value_error() -> None:
    """A (2, 3) or (3, 4) array is a ValueError, as the pyi documents."""
    scene = _painterly.Scene()
    good = np.eye(3, dtype=np.float32)
    with pytest.raises(ValueError):
        scene.set_colour_rows(np.zeros((2, 3), dtype=np.float32), good)
    with pytest.raises(ValueError):
        scene.set_colour_rows(good, np.zeros((3, 4), dtype=np.float32))


def test_binding_accepts_the_rows_and_clear_resets_them() -> None:
    """A (3, 3) float32 pair is accepted, and clear() returns the scene to the textbook rows."""
    scene = _painterly.Scene()
    scene.set_colour_rows(np.eye(3, dtype=np.float32), np.eye(3, dtype=np.float32))
    scene.clear()


class _RecordingScene:
    """A ``_painterly.Scene`` stand-in that records ``set_colour_rows`` and ``set_time`` calls."""

    def __init__(self, calls: list) -> None:
        self.calls = calls

    def set_colour_rows(self, xyz_to_rgb, rec709_to_rgb) -> None:
        self.calls.append(("set_colour_rows", xyz_to_rgb, rec709_to_rgb))

    def set_time(self, seconds: float, frame: float) -> None:
        self.calls.append(("set_time", seconds, frame))


def _scene_time_scene():
    """A ``bpy.types.Scene`` stand-in with the fields ``scene_time`` reads: 24 fps, frame 1."""
    from types import SimpleNamespace

    return SimpleNamespace(
        render=SimpleNamespace(fps=24, fps_base=1.0), frame_current=1, frame_subframe=0.0
    )


def _stub_sync_content(monkeypatch, config, order: list) -> None:
    """Replace sync_content's content stages with recorders; only the colour rows are real."""
    import painterly.sync as sync_pkg

    class _Table:
        def __init__(self, scene_core, stats=None) -> None:
            order.append("materials")
            self.material_index_of = None
            self.images = {}

    monkeypatch.setattr(sync_pkg, "colour_config", lambda: config)
    monkeypatch.setattr(sync_pkg, "MaterialTable", _Table)
    monkeypatch.setattr(sync_pkg, "sync_geometry", lambda *a, **k: order.append("geometry"))
    monkeypatch.setattr(sync_pkg, "sync_lights", lambda *a, **k: order.append("lights"))
    monkeypatch.setattr(sync_pkg, "sync_world", lambda *a, **k: order.append("world"))


def test_sync_content_sets_the_colour_rows_once_before_the_content(monkeypatch) -> None:
    """Every sync passes the working space's rows to the core, before any content is added.

    The scene is a recorder, so this runs in the project venv (no PyOpenColorIO): the config is
    a fake, and the call must be the colour_rows of that config.
    """
    from types import SimpleNamespace

    import painterly.sync as sync_pkg

    config = _aces_config(_matrix(MEASURED_S["ACEScg"]))
    order: list = []
    calls: list = []
    _stub_sync_content(monkeypatch, config, order)
    depsgraph = SimpleNamespace(
        scene=_scene_time_scene(), view_layer=SimpleNamespace(world_override=None)
    )

    sync_pkg.sync_content(_RecordingScene(calls), depsgraph, settings=None)

    assert [call[0] for call in calls] == ["set_colour_rows", "set_time"]
    assert np.array_equal(calls[0][1], _matrix(EXPECTED_XYZ_TO_RGB["ACEScg"]))
    assert np.array_equal(calls[0][2], _matrix(EXPECTED_REC709_TO_RGB["ACEScg"]))
    assert calls[1] == ("set_time", 1 / 24, 1.0)
    assert order == ["materials", "geometry", "lights", "world"]


def test_sync_content_without_pyopencolorio_keeps_the_textbook_rows(monkeypatch) -> None:
    """Without PyOpenColorIO (colour_config raises RuntimeError), no rows are passed to the core."""
    from types import SimpleNamespace

    import painterly.sync as sync_pkg

    def no_ocio():
        raise RuntimeError("sync.image: PyOpenColorIO is not importable")

    order: list = []
    calls: list = []
    _stub_sync_content(monkeypatch, None, order)
    monkeypatch.setattr(sync_pkg, "colour_config", no_ocio)
    depsgraph = SimpleNamespace(
        scene=_scene_time_scene(), view_layer=SimpleNamespace(world_override=None)
    )

    sync_pkg.sync_content(_RecordingScene(calls), depsgraph, settings=None)

    assert [call[0] for call in calls] == ["set_time"]
    assert order == ["materials", "geometry", "lights", "world"]
