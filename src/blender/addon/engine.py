# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The engine facade of the Painterly add-on.

Mirrors Cycles' ``intern/cycles/blender/addon/engine.py``. ``PainterlyRender`` in ``__init__.py``
forwards every callback here. This module owns the version check of the native module
``_painterly``; :mod:`session` and :mod:`properties` import the module for its renderer and its
socket reflection. The render loop itself lives in :mod:`session`.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

# The extension manifest is the one source of the add-on's version. The check below refuses a
# native module whose PAINTERLY_VERSION differs from it, so a stale `_painterly` cannot be paired
# with this add-on silently.
MANIFEST_PATH = Path(__file__).with_name("blender_manifest.toml")


def manifest_version() -> str:
    """The ``version`` field of ``blender_manifest.toml``, for example ``"0.1.0"``."""
    with MANIFEST_PATH.open("rb") as handle:
        return tomllib.load(handle)["version"]


def check_native_version() -> None:
    """Import the native module and check that its version matches the manifest's.

    Raises:
        ImportError: if ``_painterly`` cannot be imported, or reports a different version.
    """
    import _painterly

    expected = manifest_version()
    found = _painterly.version_info()["version"]
    if found != expected:
        raise ImportError(
            f"Painterly: the native module _painterly is version {found}, but the add-on's "
            f"blender_manifest.toml declares {expected}. "
            "Build the module from this tree (`make build`)."
        )


# The check runs when this module is imported, which is before `from . import session` below and
# before `__init__.py` imports `properties`. Both use the native module at import time --
# `session` imports it and `properties` calls `_painterly.integrator_sockets()` -- so a stale
# module without those would otherwise fail with AttributeError instead of the ImportError that
# T4.1 promises. `init()` calls the same function again, for a caller that registers the add-on
# from a module that was already imported.
check_native_version()

from . import (  # noqa: E402 - the version check above must run before this import
    passes,
    session,
    viewport,
)
from .sync.camera import view_clip  # noqa: E402 - after the version check, as above


def init() -> None:
    """Check again that the native module's version matches the manifest's.

    The check itself runs at import time (see above); this is the call that ``register()`` makes.

    Raises:
        ImportError: if ``_painterly`` cannot be imported, or reports a different version.
    """
    check_native_version()


def free(engine) -> None:
    """Release the render session of ``engine``, if it has one.

    The core's ``Session`` cancels its render and joins its thread when it is destroyed (T3.14),
    so dropping the reference is the release. ``__del__`` calls this on an engine that may never
    have rendered, which is why the attribute is read with ``getattr``.
    """
    if getattr(engine, "session", None) is not None:
        engine.session = None
    if getattr(engine, "viewport", None) is not None:
        engine.viewport.free()
        engine.viewport = None
    engine.display = None


def register_passes(engine, scene, view_layer) -> None:
    """Register the engine's render passes for ``scene`` and ``view_layer``.

    These are Blender's render passes, not the sample passes that the ``passes`` setting counts
    (SPEC §0:12); the name stays ``register_passes`` as in Cycles. Blender registers nothing for
    an engine that registers no pass, so the engine registers ``Combined`` itself, as Cycles does
    (Cycles' ``intern/cycles/blender/addon/engine.py:184``, ``:275-277``), and then each data pass
    the view layer enables under Cycles' name (:func:`passes.list_render_passes`, V1X-PASSES).
    """
    for name, channel_ids, channel_type in passes.list_render_passes(view_layer):
        engine.register_pass(scene, view_layer, name, len(channel_ids), channel_ids, channel_type)


def render(engine, depsgraph) -> None:
    """Render one frame; the loop itself is :func:`session.render`."""
    session.render(engine, depsgraph)


def view_update(engine, context, depsgraph) -> None:
    """Apply the depsgraph's updates to the viewport's persistent scene (V1X-VIEWPORT).

    Creates the :class:`viewport.ViewportSession` on the first call, as Cycles creates its session
    in its first ``view_update`` (Cycles' ``addon/__init__.py:86-103``).
    """
    if getattr(engine, "viewport", None) is None:
        engine.viewport = viewport.ViewportSession()
    engine.viewport.update(depsgraph)


def view_draw(engine, context, depsgraph) -> None:
    """Check the view, (re)start the render if needed, and draw the newest passes.

    Blender sends no update for navigation or a resize, so the view is checked here on every draw,
    as Cycles does (``session.cpp:913-953``). While the render runs, ``tag_redraw`` asks Blender
    for the next draw (``session.cpp:1074-1090``).
    """
    state = getattr(engine, "viewport", None)
    if state is None:
        return
    region = context.region
    clip, camera_view = view_clip(context.space_data, context.scene, context.region_data)
    state.set_view(region.width, region.height, context.region_data, clip, camera_view)
    state.start_if_needed()

    # The GPU module works only in a drawing context, so it is imported here (display.py).
    from . import display

    if getattr(engine, "display", None) is None:
        engine.display = display.ViewportDisplay()
    if state.poll():
        engine.display.upload(state.pixels)
    if state.pixels is None:
        engine.display.texture = None
    engine.display.draw(engine, depsgraph.scene)
    engine.update_stats("", state.status())
    if state.is_rendering():
        engine.tag_redraw()
