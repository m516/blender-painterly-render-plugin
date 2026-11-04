"""The render loop reports a build error through the engine's report, and renders nothing (A7).

``sync.build_scene`` raises ``ValueError`` for a scene it cannot make correct (no camera, a missing
spiral object, a duplicate object key) and ``NotImplementedError`` for a camera or light type the
core lacks. Both must reach ``engine.report`` as one ``ERROR`` report, and no Render Result may be
begun. The engine is a stand-in that records those calls; a real RenderEngine would need a window.

The scene settings are restored afterwards, because the ``addon`` fixture registers the add-on once
per session and every test shares ``bpy.context.scene``.
"""

from __future__ import annotations

from types import ModuleType

import bpy
import pytest

from painterly import session


class RecordingEngine:
    """A ``bpy.types.RenderEngine`` stand-in: it records the reports and the Render Result calls."""

    def __init__(self) -> None:
        self.reports: list[tuple[set[str], str]] = []
        self.results_begun = 0

    def report(self, kinds, message: str) -> None:
        self.reports.append((set(kinds), message))

    def begin_result(self, *args, **kwargs):
        self.results_begun += 1
        raise AssertionError("the render began a Render Result after a build error")


@pytest.fixture()
def scene_for_render(addon: ModuleType):
    """The window's scene with the reference switch off, and its camera restored afterwards."""
    scene = bpy.context.scene
    settings = scene.painterly
    saved_reference = settings.reference_scene
    saved_camera = scene.camera
    settings.reference_scene = False
    try:
        yield scene
    finally:
        scene.camera = saved_camera
        settings.reference_scene = saved_reference


def _depsgraph():
    """The evaluated dependency graph of the window's scene, after any change to it."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def test_a_scene_without_a_camera_reports_one_error_and_renders_nothing(scene_for_render) -> None:
    """No camera is a ValueError from the sync: one ERROR report with its message, no render."""
    scene_for_render.camera = None
    engine = RecordingEngine()

    session.render(engine, _depsgraph())

    assert engine.reports == [
        ({"ERROR"}, "Painterly: the scene has no camera; add one before rendering")
    ]
    assert engine.results_begun == 0
    assert not hasattr(engine, "session")


def test_a_panoramic_camera_reports_one_error_and_renders_nothing(scene_for_render) -> None:
    """A panoramic camera is a NotImplementedError from the sync: the same report path (A7)."""
    camera = scene_for_render.camera
    camera_data = camera.data
    saved_type = camera_data.type
    camera_data.type = "PANO"
    engine = RecordingEngine()
    try:
        session.render(engine, _depsgraph())
    finally:
        camera_data.type = saved_type

    assert len(engine.reports) == 1
    kinds, message = engine.reports[0]
    assert kinds == {"ERROR"}
    assert message.startswith("Painterly: panoramic cameras are not supported")
    assert engine.results_begun == 0


def test_a_non_square_reference_render_names_the_fix(scene_for_render) -> None:
    """DOCS-1: the square-image error says how to fix it; DOCS-3: it names no internal milestone."""
    scene = scene_for_render
    saved_size = (scene.render.resolution_x, scene.render.resolution_y)
    scene.painterly.reference_scene = True
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    engine = RecordingEngine()
    try:
        session.render(engine, _depsgraph())
    finally:
        scene.render.resolution_x, scene.render.resolution_y = saved_size

    assert len(engine.reports) == 1
    kinds, message = engine.reports[0]
    assert kinds == {"ERROR"}
    assert message.startswith("Painterly: the reference scene needs a square image")
    assert "set Resolution X and Y to the same value" in message
    assert "M6" not in message
    assert engine.results_begun == 0
