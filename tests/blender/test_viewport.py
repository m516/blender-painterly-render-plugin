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
from painterly.sync.camera import view_clip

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


# The clip of the test views (SPEC §7, R8): a near plane at 0.5 and a far one at 50.
VIEW_CLIP = (0.5, 50.0)


def region(
    camera_to_world: np.ndarray = CAMERA_TO_WORLD,
    clip: tuple[float, float] = VIEW_CLIP,
    camera_view: bool = False,
) -> SimpleNamespace:
    """A region stand-in: the matrices ``view_draw`` reads, the clip and the camera-view flag."""
    return SimpleNamespace(
        window_matrix=WINDOW_MATRIX,
        view_matrix=np.linalg.inv(camera_to_world),
        clip=clip,
        camera_view=camera_view,
    )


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
    view = region(camera_to_world)
    state.set_view(WIDTH, HEIGHT, view, view.clip, view.camera_view)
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
    other = region(OTHER_CAMERA_TO_WORLD)
    state.set_view(WIDTH + 1, HEIGHT, other, other.clip, other.camera_view)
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


class _RecordingScene:
    """A ``_painterly.Scene`` stand-in that keeps the camera calls (no render, no GPU)."""

    def __init__(self) -> None:
        self.perspective: dict | None = None
        self.orthographic: dict | None = None

    def set_camera_perspective(self, width, height, raster_to_camera, camera_to_world, fit, clip):
        self.perspective = {"camera_to_world": camera_to_world, "clip": clip}

    def set_camera_orthographic(self, width, height, raster_to_camera, camera_to_world, fit, clip):
        self.orthographic = {"camera_to_world": camera_to_world, "clip": clip}


def _orthographic_window(near: float, far: float) -> np.ndarray:
    """The symmetric orthographic window of a view clipped at [near, far] (glOrtho, half-side 1)."""
    return np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, -2.0 / (far - near), -(far + near) / (far - near)],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )


def test_a_perspective_view_passes_the_view_clip(viewport_scene) -> None:
    """A perspective view that is not a camera view takes the View3D's clip (R8)."""
    scene, _, _ = viewport_scene
    recorded = _RecordingScene()
    viewport.sync_view_camera(recorded, scene.painterly, WIDTH, HEIGHT, region())
    assert recorded.orthographic is None
    assert recorded.perspective is not None
    assert recorded.perspective["clip"] == VIEW_CLIP
    # No origin shift: the view's camera → world is the inverse of its view matrix.
    np.testing.assert_array_equal(recorded.perspective["camera_to_world"], CAMERA_TO_WORLD)


def test_an_orthographic_view_moves_its_origin_to_the_near_plane(viewport_scene) -> None:
    """Not a camera view: Blender's symmetric clip [-clip_end/2, clip_end/2] puts the near plane
    behind the view point, so the origin moves there and the core clips (0, clip_end) (R8)."""
    scene, _, _ = viewport_scene
    clip_end = 100.0
    window = _orthographic_window(-clip_end / 2.0, clip_end / 2.0)
    view = SimpleNamespace(
        window_matrix=window,
        view_matrix=np.linalg.inv(CAMERA_TO_WORLD),
        clip=(VIEW_CLIP[0], clip_end),
        camera_view=False,
    )
    recorded = _RecordingScene()
    viewport.sync_view_camera(recorded, scene.painterly, WIDTH, HEIGHT, view)
    assert recorded.orthographic is not None
    assert recorded.orthographic["clip"] == (0.0, clip_end)
    # The near plane is camera z = +50 (behind the view point): world y = CAMERA_Y - 50, since the
    # camera's +Z is world -y in CAMERA_TO_WORLD.
    origin = recorded.orthographic["camera_to_world"][:3, 3]
    np.testing.assert_allclose(origin, [0.0, CAMERA_Y - 50.0, 0.0], rtol=0.0, atol=1e-12)


def test_a_camera_view_passes_the_camera_clip_without_a_shift(viewport_scene) -> None:
    """In camera view the window matrix holds the camera's frame, so the clip is the camera's and
    the origin stays where the view puts it, for an orthographic camera too (R8)."""
    scene, _, _ = viewport_scene
    window = _orthographic_window(0.2, 80.0)
    view = SimpleNamespace(
        window_matrix=window,
        view_matrix=np.linalg.inv(CAMERA_TO_WORLD),
        clip=(0.2, 80.0),
        camera_view=True,
    )
    recorded = _RecordingScene()
    viewport.sync_view_camera(recorded, scene.painterly, WIDTH, HEIGHT, view)
    assert recorded.orthographic is not None
    assert recorded.orthographic["clip"] == (0.2, 80.0)
    np.testing.assert_array_equal(recorded.orthographic["camera_to_world"], CAMERA_TO_WORLD)


def test_view_clip_reads_the_camera_in_camera_view_and_the_view_otherwise(viewport_scene) -> None:
    """The clip of a region: the camera data's in camera view (the View3D's own camera, or the scene
    camera), the View3D's otherwise (Cycles, blender/camera.cpp:920-1000)."""
    scene, _, _ = viewport_scene
    camera_data = SimpleNamespace(clip_start=0.3, clip_end=70.0)
    camera_object = SimpleNamespace(data=camera_data)
    space = SimpleNamespace(clip_start=0.7, clip_end=9.0, camera=None)
    scene_stand_in = SimpleNamespace(camera=camera_object)

    camera_view = SimpleNamespace(view_perspective="CAMERA")
    assert view_clip(space, scene_stand_in, camera_view) == ((0.3, 70.0), True)
    local_camera = SimpleNamespace(data=SimpleNamespace(clip_start=1.0, clip_end=2.0))
    local = SimpleNamespace(clip_start=0.7, clip_end=9.0, camera=local_camera)
    assert view_clip(local, scene_stand_in, camera_view) == ((1.0, 2.0), True)

    free_view = SimpleNamespace(view_perspective="PERSP")
    assert view_clip(space, scene_stand_in, free_view) == ((0.7, 9.0), False)
    ortho_view = SimpleNamespace(view_perspective="ORTHO")
    assert view_clip(space, scene_stand_in, ortho_view) == ((0.7, 9.0), False)

    with pytest.raises(ValueError):
        view_clip(space, SimpleNamespace(camera=None), camera_view)


def test_a_frame_change_sets_the_time_and_restarts_without_a_rebuild(
    viewport_scene, sync_calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V1X-NODES batch 32: a frame change is one set_time and a restart (viewport.update), with no
    content sync; the time it sets is the scene's subframe-aware frame and its FRA2TIME seconds."""
    scene, _, state = viewport_scene
    state.update(_depsgraph(), [])
    _draw(state)
    _finish(state)
    times: list = []
    real = viewport.sync.scene_time

    def spy(scene_arg):
        times.append(real(scene_arg))
        return times[-1]

    monkeypatch.setattr(viewport.sync, "scene_time", spy)
    scene.frame_set(24)
    state.update(_depsgraph(), [])
    _draw(state)
    # The last call is this state's update: a frame change can also reach the engine's own view
    # update in this window, which calls the same function, so the test reads the last value.
    assert times[-1] == sync.scene_time(scene)
    assert times[-1][1] == 24.0
    assert (state.rebuilds, state.generation) == (1, 2)
    assert len(sync_calls) == 1
    _finish(state)
    assert state.drawn_passes == PASSES
