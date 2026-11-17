# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The interactive viewport: a persistent core scene, restarted on edit (V1X-VIEWPORT).

Mirrors the split of Cycles' viewport (``intern/cycles/blender/addon/__init__.py:86-106``,
``blender/session.cpp:902-972``): ``view_update`` hands the depsgraph's updates to
:meth:`ViewportSession.update`, which syncs; ``view_draw`` hands the region's view to
:meth:`ViewportSession.set_view`, starts or restarts the render when anything changed, and draws
the pixels :meth:`ViewportSession.poll` produced (:mod:`display`).

One ``_painterly.Scene`` and one ``_painterly.Session`` live as long as the viewport. The scene is
append-only between ``clear()`` calls (``_painterly.pyi``), so an edit of the content clears and
re-syncs it, except a move or a removal of a synced mesh object, which is one
``set_object_transform`` or ``remove_object`` call (V1X-VIEWPORTEDITS); a knob sets the integrator;
a view change sets the camera. Mutating the scene while
the previous render finishes its pass is safe: ``Session.start`` snapshots the scene into a device
scene that owns its arrays, and every mutator and the snapshot take the scene's lock
(M6b-FIX-TQ7a, CORE-1 and CORE-2).

Everything here runs without a GPU, so the tests drive it headless; :mod:`display` holds the only
``gpu`` calls. See ``docs/tasks/V1X/VIEWPORT-interactive-viewport.md``.
"""

from __future__ import annotations

from types import SimpleNamespace

import _painterly
import numpy as np

from . import session, sync
from .sync.camera import sync_view_camera

# The settings the sync reads (sync/light.py, sync/camera.py). A change of any of them changes the
# scene content, so the viewport re-syncs; the flags of a depsgraph update do not report a settings
# change made from Python, so these are compared by value.
SYNC_SETTINGS = (
    "units",
    "emission_scale",
    "ghost_lights",
    "area_light_segments",
    "spiral_frame",
)

# The settings film_rgba reads (session.film_rgba, properties.effective_units). The viewport maps
# the sums with a copy of them, because the depsgraph's settings are not valid after view_update.
FILM_SETTINGS = ("units", "reference_scene", "output_mode", "emission_gain", "exposure")

# The status text of a viewport that renders nothing because of the reference scene (SPEC §9: the
# reference scene needs a square image and smallpaint's camera, which a viewport region is not).
REFERENCE_SCENE_MESSAGE = (
    "Painterly: the reference scene renders with F12 only; the viewport renders the Blender scene "
    "when Reference Scene is off"
)


def sync_key(settings) -> tuple:
    """The values of the settings the sync reads, for comparison between two updates.

    Args:
        settings: ``scene.painterly``.

    Returns:
        A tuple of plain values: :data:`SYNC_SETTINGS`, and the spiral object's name and world
        matrix (the sync reads its rotation, sync/camera.py), so a move of it re-syncs.
    """
    spiral_object = settings.spiral_object
    spiral = (
        None
        if spiral_object is None
        else (spiral_object.name, tuple(map(tuple, spiral_object.matrix_world)))
    )
    return tuple(getattr(settings, name) for name in SYNC_SETTINGS) + (spiral,)


def film_settings(settings) -> SimpleNamespace:
    """A copy of the settings :func:`session.film_rgba` reads (:data:`FILM_SETTINGS`)."""
    return SimpleNamespace(**{name: getattr(settings, name) for name in FILM_SETTINGS})


def needs_rebuild(updates) -> bool:
    """Whether the depsgraph's updates need the scene cleared and re-synced.

    A geometry or shading update of any datablock does. A transform update does not: a move of a
    synced mesh object is one core edit (:func:`incremental_edits`), and a move of anything else is
    caught there too. An update with no flag (a selection, probed with bpy 5.2.2) does not either.

    Args:
        updates: ``Depsgraph.updates``, or any iterable of objects with the three
            ``is_updated_*`` flags.
    """
    return any(update.is_updated_geometry or update.is_updated_shading for update in updates)


def incremental_edits(recorded: dict, current: dict) -> list | None:
    """The core edits that bring the scene from the recorded instances to the current ones.

    A geometry instance that moved is one ``set_object_transform``; one that is gone is one
    ``remove_object``. Anything else (a new instance, a light or sun that moved or was removed, a
    geometry instance the sync could not index) needs a rebuild, because the core has no edit for
    it. A removed instance is not re-synced, so it does not come back as an edit: its key leaves
    the recorded table, and a later instance with the same key is new.

    Args:
        recorded: the :class:`sync.SyncedInstance` of every instance the last sync put in, by key.
        current: the same of the depsgraph now.

    Returns:
        ``None`` when the scene must be rebuilt; otherwise a list of ``(op, key, index, matrix)``
        with ``op`` ``"set"`` (``matrix`` is the new world matrix) or ``"remove"`` (``matrix`` is
        ``None``). The list is empty when nothing changed.
    """
    if current.keys() - recorded.keys():
        return None
    edits = []
    for key, old in recorded.items():
        new = current.get(key)
        if new is not None and np.array_equal(old.matrix, new.matrix):
            continue
        if old.kind != "geometry" or old.index is None:
            return None
        if new is None:
            edits.append(("remove", key, old.index, None))
        else:
            edits.append(("set", key, old.index, new.matrix))
    return edits


class ViewportSession:
    """The viewport's persistent core scene and session, and the pixels to draw.

    Attributes:
        scene: the persistent ``_painterly.Scene``.
        session: the ``_painterly.Session``, ``None`` before the first start.
        generation: the number of renders started; each restart adds one.
        rebuilds: the number of times the content was cleared and re-synced.
        pixels: the last drawable (H, W, 4) float32 image, bottom row first, or ``None``.
        drawn_passes: the passes ``pixels`` covers in the current render, 0 after a restart.
        message: the status text: an error, or why nothing renders; empty otherwise.
    """

    def __init__(self) -> None:
        self.scene = _painterly.Scene()
        self.session = None
        self.generation = 0
        self.rebuilds = 0
        self.pixels: np.ndarray | None = None
        self.drawn_passes = 0
        self.message = ""
        self._threads: int | None = None
        self._passes = 0
        self._batch = 0
        self._sync_key: tuple | None = None
        self._time: tuple[float, float] | None = None
        self._instances: dict | None = None
        self._knobs: dict[str, object] | None = None
        self._film = None
        self._settings = None
        self._view: tuple | None = None
        self._content_ready = False
        self._blocked = False
        self._restart_needed = True

    # --- view_update ---

    def update(self, depsgraph, updates=None) -> None:
        """Apply the depsgraph's updates to the persistent scene (``view_update``).

        Re-syncs the content when :func:`needs_rebuild` or :func:`sync_key` says so, sets the
        integrator when a knob changed, and marks the render for a restart on any change. The
        restart itself happens in :meth:`start_if_needed`, once the view is known.

        Args:
            depsgraph: the viewport's evaluated depsgraph.
            updates: the updates to classify; ``None`` (``view_update``'s case) reads
                ``depsgraph.updates``. The tests pass their own, because Blender fills
                ``depsgraph.updates`` only inside the update callbacks.
        """
        if updates is None:
            updates = depsgraph.updates
        scene = depsgraph.scene
        settings = scene.painterly
        self._settings = settings
        self._film = film_settings(settings)

        reason = (
            REFERENCE_SCENE_MESSAGE if settings.reference_scene else session.film_error(settings)
        )
        if reason is not None:
            self._block(reason)
            return
        if self._blocked:
            self._blocked = False
            self._restart_needed = True

        key = sync_key(settings)
        rebuilt = False
        edits = None
        if self._content_ready and key == self._sync_key:
            edits = self._edits(depsgraph, updates)
        if edits is None:
            if not self._rebuild(depsgraph, settings):
                return
            self._sync_key = key
            rebuilt = True
        elif edits:
            self._apply(edits)

        # V1X-NODES batch 32: a frame change moves the scene's time without any content edit, so
        # it is one set_time (a rebuild sets it in sync_content).
        time = sync.scene_time(scene)
        if rebuilt:
            self._time = time
        elif time != self._time:
            self.scene.set_time(*time)
            self._time = time
            self._restart_needed = True

        knobs = session.integrator_knobs(settings, scene)
        if rebuilt or knobs != self._knobs:
            self.scene.set_integrator(**knobs)
            self._knobs = knobs
            self._restart_needed = True

        run = (settings.passes, settings.batch, settings.threads)
        if run != (self._passes, self._batch, self._threads):
            self._passes, self._batch = settings.passes, settings.batch
            if settings.threads != self._threads:
                self._threads = settings.threads
                self._drop_session()
            self._restart_needed = True

    def _edits(self, depsgraph, updates) -> list | None:
        """The incremental edits for this update, or ``None`` when the content must be rebuilt.

        A geometry or shading change rebuilds, and so does an instance the scene does not hold.
        Nothing is changed here, so a rebuild is always safe.
        """
        if needs_rebuild(updates):
            return None
        try:
            current = sync.synced_instances(depsgraph)
        except ValueError:
            # The rebuild syncs the same instances and reports the error.
            return None
        return incremental_edits(self._instances, current)

    def _apply(self, edits: list) -> None:
        """Make the core edits of :func:`incremental_edits` and restart the render."""
        self._cancel()
        for op, key, index, matrix in edits:
            if op == "remove":
                self.scene.remove_object(index)
                del self._instances[key]
            else:
                self.scene.set_object_transform(index, np.ascontiguousarray(matrix, np.float32))
                self._instances[key].matrix = matrix
        self._restart_needed = True

    def _rebuild(self, depsgraph, settings) -> bool:
        """Clear the scene and sync its content, and its camera when the view is known.

        Returns:
            ``True`` on success. On a sync error the message is kept, the content is marked not
            ready (the next update retries) and nothing renders.
        """
        self._cancel()
        self.scene.clear()
        self._content_ready = False
        stats = sync.SyncStats()
        try:
            sync.sync_content(self.scene, depsgraph, settings, stats)
            self._instances = sync.synced_instances(depsgraph, stats.object_indices)
            if self._view is not None:
                width, height, region = self._view
                sync_view_camera(self.scene, settings, width, height, region)
        except (NotImplementedError, ValueError) as exc:
            # The sync's messages already start with "Painterly:".
            self._block(str(exc))
            return False
        self._content_ready = True
        self.rebuilds += 1
        self.message = ""
        self._restart_needed = True
        return True

    # --- view_draw ---

    def set_view(
        self,
        width: int,
        height: int,
        region_data,
        clip: tuple[float, float],
        camera_view: bool,
    ) -> None:
        """Set the camera from the region's view when it changed (``view_draw``).

        Blender sends no update for navigation or a resize, so ``view_draw`` checks the view on
        every draw, as Cycles does (``session.cpp:913-953``).

        Args:
            width: the region width in pixels.
            height: the region height in pixels.
            region_data: the ``RegionView3D``, or any object with ``window_matrix`` and
                ``view_matrix``.
            clip: the region's ``(clip_start, clip_end)`` (:func:`sync.camera.view_clip`).
            camera_view: whether the region is a camera view.
        """
        window = np.array(region_data.window_matrix, dtype=np.float64)
        view = np.array(region_data.view_matrix, dtype=np.float64)
        clip = (float(clip[0]), float(clip[1]))
        if self._view is not None:
            old_width, old_height, old = self._view
            if (
                (old_width, old_height) == (width, height)
                and np.array_equal(old.window_matrix, window)
                and np.array_equal(old.view_matrix, view)
                and old.clip == clip
                and old.camera_view == camera_view
            ):
                return
        region = SimpleNamespace(
            window_matrix=window, view_matrix=view, clip=clip, camera_view=camera_view
        )
        self._view = (width, height, region)
        if self._content_ready and not self._blocked:
            try:
                sync_view_camera(self.scene, self._settings, width, height, region)
            except ValueError as exc:
                self._block(str(exc))
                return
        self._restart_needed = True

    def start_if_needed(self) -> None:
        """Restart the render when the content, a knob or the view changed since the last start."""
        if not self._restart_needed or self._blocked or not self._content_ready:
            return
        if self._view is None:
            return
        self._cancel()
        if self.session is None:
            self.session = _painterly.Session(self.scene, self._threads or 0)
        try:
            self.session.start(self._passes, self._batch)
        except (RuntimeError, ValueError) as exc:
            # device_update's errors, e.g. a shader no material may name (CORE-4).
            self._block(f"Painterly: {exc}")
            return
        self.generation += 1
        self.drawn_passes = 0
        self._restart_needed = False
        self.message = ""

    def poll(self) -> bool:
        """Take the newest finished passes into :attr:`pixels`.

        The sums are used only when the pass count read before and after them agrees, as in the
        F12 loop (``session.render``): T3.14 publishes the count together with the buffers.

        Returns:
            ``True`` when :attr:`pixels` changed.
        """
        if self.session is None or self._blocked:
            return False
        progress = self.session.progress()
        if progress["state"] == "error":
            self.message = f"Painterly: {progress['error']}"
            return False
        if progress["passes_done"] <= self.drawn_passes:
            return False
        p0 = self.session.progress()["passes_done"]
        sums = self.session.combined()
        p1 = self.session.progress()["passes_done"]
        if p0 != p1 or p0 <= self.drawn_passes:
            return False
        self.pixels = session.film_rgba(self._film, sums, p0)
        self.drawn_passes = p0
        return True

    def is_rendering(self) -> bool:
        """Whether a render is running, so ``view_draw`` asks Blender for another draw."""
        return self.session is not None and self.session.progress()["state"] == "rendering"

    def status(self) -> str:
        """The viewport's status text: the message, or the pass count."""
        if self.message:
            return self.message
        return f"Pass {self.drawn_passes}/{self._passes}"

    # --- lifetime ---

    def free(self) -> None:
        """Cancel the render and drop the session (``engine.free``)."""
        self._drop_session()

    def _block(self, message: str) -> None:
        """Render nothing until an update clears the reason; keep the message for the status."""
        self._cancel()
        self._blocked = True
        self.message = message
        self.pixels = None
        self.drawn_passes = 0

    def _cancel(self) -> None:
        """Ask the running render to stop and wait until its worker has stopped."""
        if self.session is not None:
            self.session.cancel()
            self.session.wait(None)

    def _drop_session(self) -> None:
        """Cancel and drop the core session; the next start creates one with the new threads."""
        self._cancel()
        self.session = None
