"""The interactive viewport's scene updates, restarts and pass accumulation (V1X-VIEWPORT).

``view_draw`` needs a window's GPU context, which headless bpy does not have, so these tests drive
:class:`painterly.viewport.ViewportSession` directly: what ``view_update`` and ``view_draw`` do
apart from the GPU calls of ``display.py``. Blender fills ``Depsgraph.updates`` only inside the
update callbacks, so the tests pass the updates themselves, with the flags bpy 5.2.2 reports (the
card's probe: a selection has none, a move ``is_updated_transform``).

Every comparison is exact: SPEC §3 makes the image after N passes independent of threads and
batch, so the viewport's pixels equal a separately built render's bit for bit.
"""

from __future__ import annotations

from types import ModuleType, SimpleNamespace

import _painterly
import bpy
import numpy as np
import pytest

from painterly import session, sync, viewport

# A small region and a short render: the test is about the plumbing, not the image.
WIDTH = 24
HEIGHT = 16
PASSES = 3
THREADS = 1
BATCH = 1

# The cube of the scene, centred on the origin, half-side 1.
CUBE_VERTICES = [(x, y, z) for x in (-1.0, 1.0) for y in (-1.0, 1.0) for z in (-1.0, 1.0)]
CUBE_FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
LIGHT_LOCATION = (2.0, -4.0, 3.0)
LIGHT_POWER_W = 1000.0
# A point light needs a radius to spread its power over (sync/light.py), as the reference light has.
LIGHT_RADIUS = 0.5

# The view: a 90° perspective window (near 1, far 100), and a camera at y = -6 looking along +y
# with +z up. Every entry is 0 or ±1 or an integer, so the inverse the add-on takes is exact.
NEAR = 1.0
FAR = 100.0
CAMERA_Y = -6.0
WINDOW_MATRIX = np.array(
    [
        [NEAR, 0.0, 0.0, 0.0],
        [0.0, NEAR * WIDTH / HEIGHT, 0.0, 0.0],
        [0.0, 0.0, -(FAR + NEAR) / (FAR - NEAR), -2.0 * FAR * NEAR / (FAR - NEAR)],
        [0.0, 0.0, -1.0, 0.0],
    ]
)
# camera → world: X_cam → +x, Y_cam → +z, Z_cam → -y (so -Z_cam, the view direction, is +y).
CAMERA_TO_WORLD = np.array(
    [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, -1.0, CAMERA_Y],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]
)
VIEW_MATRIX = np.linalg.inv(CAMERA_TO_WORLD)
# A second view: the same camera one unit further back.
OTHER_CAMERA_TO_WORLD = CAMERA_TO_WORLD.copy()
OTHER_CAMERA_TO_WORLD[1, 3] = CAMERA_Y - 1.0

NO_FLAGS = SimpleNamespace(
    is_updated_geometry=False, is_updated_transform=False, is_updated_shading=False
)
MOVED = SimpleNamespace(
    is_updated_geometry=False, is_updated_transform=True, is_updated_shading=False
)
GEOMETRY = SimpleNamespace(
    is_updated_geometry=True, is_updated_transform=False, is_updated_shading=False
)


def region(camera_to_world: np.ndarray = CAMERA_TO_WORLD) -> SimpleNamespace:
    """A ``RegionView3D`` stand-in with the two matrices ``view_draw`` reads."""
    return SimpleNamespace(window_matrix=WINDOW_MATRIX, view_matrix=np.linalg.inv(camera_to_world))


def _depsgraph():
    """The evaluated dependency graph of the window's scene, after any change to it."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


@pytest.fixture()
def viewport_scene(addon: ModuleType):
    """A fresh window scene with a cube and a point light, and no camera; removed afterwards."""
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("V1X viewport")
    window.scene = scene
    mesh = bpy.data.meshes.new("V1X viewport cube")
    mesh.from_pydata(CUBE_VERTICES, [], CUBE_FACES)
    mesh.update()
    cube = bpy.data.objects.new("V1X viewport cube", mesh)
    scene.collection.objects.link(cube)
    light_data = bpy.data.lights.new("V1X viewport light", "POINT")
    light_data.energy = LIGHT_POWER_W
    light_data.shadow_soft_size = LIGHT_RADIUS
    light = bpy.data.objects.new("V1X viewport light", light_data)
    light.location = LIGHT_LOCATION
    scene.collection.objects.link(light)
    settings = scene.painterly
    settings.passes = PASSES
    settings.threads = THREADS
    settings.batch = BATCH
    state = viewport.ViewportSession()
    try:
        yield scene, cube, state
    finally:
        state.free()
        window.scene = previous
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(cube)
        bpy.data.objects.remove(light)
        bpy.data.meshes.remove(mesh)
        bpy.data.lights.remove(light_data)


def _draw(state: viewport.ViewportSession, camera_to_world: np.ndarray = CAMERA_TO_WORLD) -> None:
    """What ``view_draw`` does before drawing: the view, then a start if one is needed."""
    state.set_view(WIDTH, HEIGHT, region(camera_to_world))
    state.start_if_needed()


def _finish(state: viewport.ViewportSession) -> None:
    """Wait for the render and take its last passes."""
    state.session.wait(None)
    state.poll()


def _fresh_pixels(scene) -> np.ndarray:
    """The image of the scene's current content, rendered by a scene built from scratch (as F12)."""
    depsgraph = _depsgraph()
    settings = scene.painterly
    expected_scene = _painterly.Scene()
    sync.sync_content(expected_scene, depsgraph, settings)
    viewport.sync_view_camera(expected_scene, settings, WIDTH, HEIGHT, region())
    expected_scene.set_integrator(**session.integrator_knobs(settings, scene))
    expected = _painterly.Session(expected_scene, THREADS)
    expected.start(PASSES, BATCH)
    expected.wait(None)
    return session.film_rgba(settings, expected.combined(), PASSES)


@pytest.fixture()
def sync_calls(monkeypatch: pytest.MonkeyPatch) -> list:
    """Every call of the content sync, which a rebuild makes after ``clear()`` (the spy)."""
    calls: list = []
    real = viewport.sync.sync_content

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(viewport.sync, "sync_content", spy)
    return calls


def test_the_engine_has_the_viewport_callbacks(addon: ModuleType) -> None:
    engine_class = bpy.types.RenderEngine.bl_rna_get_subclass_py("PAINTERLY")
    assert "view_update" in vars(engine_class)
    assert "view_draw" in vars(engine_class)


def test_the_update_flags_decide_a_rebuild() -> None:
    assert not viewport.needs_rebuild([NO_FLAGS])
    assert not viewport.needs_rebuild([])
    # A transform is an incremental edit, not a rebuild (V1X-VIEWPORTEDITS).
    assert not viewport.needs_rebuild([NO_FLAGS, MOVED])
    assert viewport.needs_rebuild([NO_FLAGS, GEOMETRY])
    for flag in ("is_updated_geometry", "is_updated_shading"):
        update = SimpleNamespace(**vars(NO_FLAGS))
        setattr(update, flag, True)
        assert viewport.needs_rebuild([update])


def test_the_viewport_image_is_the_render_of_the_same_view(viewport_scene) -> None:
    scene, _, state = viewport_scene
    depsgraph = _depsgraph()
    state.update(depsgraph, [])
    _draw(state)
    assert (state.rebuilds, state.generation) == (1, 1)
    _finish(state)
    assert state.drawn_passes == PASSES
    assert state.status() == f"Pass {PASSES}/{PASSES}"
    # No new pass: nothing to upload.
    assert not state.poll()

    # The same view rendered by a scene built from scratch, as the F12 sync does (SPEC §3: the
    # image does not depend on threads or batch).
    settings = scene.painterly
    expected_scene = _painterly.Scene()
    sync.sync_content(expected_scene, depsgraph, settings)
    viewport.sync_view_camera(expected_scene, settings, WIDTH, HEIGHT, region())
    expected_scene.set_integrator(**session.integrator_knobs(settings, scene))
    expected = _painterly.Session(expected_scene, THREADS)
    expected.start(PASSES, BATCH)
    expected.wait(None)
    expected_pixels = session.film_rgba(settings, expected.combined(), PASSES)
    assert state.pixels.shape == (HEIGHT, WIDTH, 4)
    assert state.pixels.dtype == np.float32
    np.testing.assert_array_equal(state.pixels, expected_pixels)
    # The image is not black: the light reaches the cube.
    assert state.pixels[..., :3].max() > 0.0


def test_a_selection_neither_rebuilds_nor_restarts(viewport_scene) -> None:
    _, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    state.update(_depsgraph(), [NO_FLAGS])
    _draw(state)
    assert (state.rebuilds, state.generation) == (1, 1)
    assert state.drawn_passes == PASSES


def test_a_move_is_one_transform_edit_without_a_rebuild(viewport_scene, sync_calls) -> None:
    scene, cube, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    before = state.pixels.copy()
    cube.location = (0.5, 0.0, 0.0)
    state.update(_depsgraph(), [MOVED])
    _draw(state)
    # No clear() and no sync: the object's transform is replaced, and the render restarts.
    assert (state.rebuilds, state.generation) == (1, 2)
    assert len(sync_calls) == 1
    # The restart begins at 0 passes; the last image stays until the first new pass.
    assert state.drawn_passes == 0
    np.testing.assert_array_equal(state.pixels, before)
    _finish(state)
    assert state.drawn_passes == PASSES
    assert not np.array_equal(state.pixels, before)
    # The moved image is the image of the moved scene, built from scratch (SPEC §3).
    np.testing.assert_array_equal(state.pixels, _fresh_pixels(scene))


def test_a_deleted_object_is_one_removal_without_a_rebuild(viewport_scene, sync_calls) -> None:
    scene, cube, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    before = state.pixels.copy()
    scene.collection.objects.unlink(cube)
    state.update(_depsgraph(), [NO_FLAGS])
    _draw(state)
    assert (state.rebuilds, state.generation) == (1, 2)
    assert len(sync_calls) == 1
    _finish(state)
    assert not np.array_equal(state.pixels, before)
    np.testing.assert_array_equal(state.pixels, _fresh_pixels(scene))


def test_a_geometry_update_still_rebuilds(viewport_scene, sync_calls) -> None:
    _, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    state.update(_depsgraph(), [GEOMETRY])
    _draw(state)
    assert (state.rebuilds, state.generation) == (2, 2)
    assert len(sync_calls) == 2


def test_a_moved_light_still_rebuilds(viewport_scene, sync_calls) -> None:
    # A light is not a mesh object, so the core has no edit for it: its move re-syncs the content.
    scene, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    light = scene.objects["V1X viewport light"]
    light.location = (LIGHT_LOCATION[0] + 1.0, LIGHT_LOCATION[1], LIGHT_LOCATION[2])
    state.update(_depsgraph(), [MOVED])
    _draw(state)
    assert (state.rebuilds, state.generation) == (2, 2)
    _finish(state)
    np.testing.assert_array_equal(state.pixels, _fresh_pixels(scene))


def test_a_new_object_still_rebuilds(viewport_scene, sync_calls) -> None:
    # The table has no key for a new object, so the content is re-synced.
    scene, cube, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    copy = cube.copy()
    scene.collection.objects.link(copy)
    copy.location = (0.0, 0.0, 2.0)
    try:
        state.update(_depsgraph(), [MOVED])
        _draw(state)
        assert (state.rebuilds, state.generation) == (2, 2)
    finally:
        scene.collection.objects.unlink(copy)
        bpy.data.objects.remove(copy)


def test_a_knob_sets_the_integrator_and_restarts_without_a_rebuild(viewport_scene) -> None:
    scene, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    scene.painterly.seed = scene.painterly.seed + 1
    state.update(_depsgraph(), [])
    _draw(state)
    assert (state.rebuilds, state.generation) == (1, 2)
    assert state.scene.get_integrator()["seed"] == scene.painterly.seed


def test_a_sync_setting_rebuilds(viewport_scene) -> None:
    scene, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    scene.painterly.area_light_segments = scene.painterly.area_light_segments + 1
    state.update(_depsgraph(), [])
    _draw(state)
    assert (state.rebuilds, state.generation) == (2, 2)


def test_a_view_change_restarts_without_a_rebuild(viewport_scene) -> None:
    _, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    # The same view again: nothing to do.
    _draw(state)
    assert (state.rebuilds, state.generation) == (1, 1)
    _draw(state, OTHER_CAMERA_TO_WORLD)
    assert (state.rebuilds, state.generation) == (1, 2)
    # A resize is a view change too.
    state.set_view(WIDTH + 1, HEIGHT, region(OTHER_CAMERA_TO_WORLD))
    state.start_if_needed()
    assert state.generation == 3
    _finish(state)
    assert state.pixels.shape == (HEIGHT, WIDTH + 1, 4)


def test_the_reference_scene_renders_nothing_in_the_viewport(viewport_scene) -> None:
    scene, _, state = viewport_scene
    scene.painterly.reference_scene = True
    state.update(_depsgraph(), [])
    _draw(state)
    assert state.generation == 0
    assert state.pixels is None
    assert state.status() == viewport.REFERENCE_SCENE_MESSAGE
    scene.painterly.reference_scene = False
    state.update(_depsgraph(), [])
    _draw(state)
    assert state.generation == 1
    assert state.status() == f"Pass 0/{PASSES}"


def test_a_zero_emission_gain_in_blender_units_renders_nothing(viewport_scene) -> None:
    scene, _, state = viewport_scene
    settings = scene.painterly
    settings.units = "blender"
    settings.emission_gain = 0.0
    state.update(_depsgraph(), [])
    _draw(state)
    assert state.generation == 0
    assert state.status() == session.film_error(settings)
