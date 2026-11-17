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

from . import build_id

# The extension manifest is the one source of the add-on's version. In a packaged add-on the build
# id (addon/build_id.py, the bundled wheel's version) is what the native module must report instead;
# the manifest's version is the fallback of a source tree.
MANIFEST_PATH = Path(__file__).with_name("blender_manifest.toml")


def manifest_version() -> str:
    """The ``version`` field of ``blender_manifest.toml``, for example ``"1.0.0"``."""
    with MANIFEST_PATH.open("rb") as handle:
        return tomllib.load(handle)["version"]


def native_mismatch() -> tuple[str | None, str] | None:
    """Compare the native module with this add-on: ``None`` when they match.

    Returns:
        ``None`` when ``_painterly`` reports the version this add-on expects, else
        ``(found, expected)``: the version the module reports (``None`` when it cannot be
        imported or reports nothing) and the version the add-on expects. Never raises, so
        :func:`__init__.register` can show a notice instead of failing.
    """
    expected = build_id.BUILD_ID if build_id.BUILD_ID is not None else manifest_version()
    try:
        import _painterly
    except ImportError:
        return None, expected
    try:
        found = _painterly.version_info()["version"]
    except (AttributeError, KeyError, TypeError):
        found = None
    if found != expected:
        return found, expected
    return None


def check_native_version() -> None:
    """Raise ImportError when :func:`native_mismatch` finds the native module stale.

    Raises:
        ImportError: if ``_painterly`` cannot be imported, or reports another version.
    """
    mismatch = native_mismatch()
    if mismatch is None:
        return
    found, expected = mismatch
    if found is None:
        raise ImportError(
            f"Painterly: the native module _painterly does not report a version (this add-on is "
            f"build {expected}). Reinstall the Painterly zip after deleting the old _painterly."
        )
    raise ImportError(
        f"Painterly: the native module _painterly is build {found}, but this add-on is build "
        f"{expected}. Reinstall the Painterly zip after deleting the old _painterly."
    )


# These modules import the native module at load time; the check above does not need them.
from . import (  # noqa: E402
    passes,
    session,
    viewport,
)
from .sync.camera import view_clip  # noqa: E402


def init() -> None:
    """Check again that the native module matches the add-on; ``register()`` makes this call.

    Raises:
        ImportError: if ``_painterly`` cannot be imported, or reports another version.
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
