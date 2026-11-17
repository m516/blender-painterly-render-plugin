# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The stale-native-module notice: what :func:`__init__.register` shows instead of the engine.

A packaged add-on carries its build id (:mod:`build_id`), and the native module ``_painterly``
reports
the build it was compiled from (``_painterly.version_info()["version"]``). Blender keeps an older
``_painterly.abi3.so`` in its shared extension site-packages when a new zip carries a wheel of the
same name (fixed by ``tools/wheel_version.py``, but an install from before that fix keeps it). Then
the add-on's Python is new and the native module is old. ``register()`` finds the mismatch with
:func:`engine.native_mismatch` and calls :func:`register_stale` instead of registering the engine,
its properties and its panels, which would raise tracebacks on every redraw and render.

The one panel of this module is registered in Blender's Render properties and says, in plain words,
what is wrong and how to fix it.
"""

from __future__ import annotations

import os

import bpy

# The panel's lines are set by register_stale() before the class is registered; draw() shows them.
_lines: list[str] = []
_registered = False


def _site_packages_hint() -> str:
    """The folder that holds the stale ``_painterly``, or a description of where it is."""
    try:
        import _painterly
    except ImportError:
        return (
            "Blender's extension site-packages folder "
            "(extensions/.local/lib/python3.13/site-packages)"
        )
    return os.path.dirname(os.path.abspath(_painterly.__file__))


def stale_lines(found: str | None, expected: str, site: str) -> list[str]:
    """The notice's lines: what is stale, why, and the exact fix."""
    native = "no build id" if found is None else f"build {found}"
    return [
        "Painterly's native module is stale, so Painterly is not active.",
        f"This add-on is build {expected}; the installed _painterly module is {native}.",
        "Blender keeps an old _painterly when a zip reuses the old wheel name.",
        "Fix:",
        "1. Quit Blender.",
        f"2. Delete {site}/_painterly.abi3.so",
        "    and the painterly_core-*.dist-info folder next to it.",
        "3. Start Blender, then reinstall the Painterly zip.",
    ]


class PAINTERLY_PT_stale_native(bpy.types.Panel):
    """The notice of a stale native module, in Render properties."""

    bl_label = "Painterly: native module is stale"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"

    def draw(self, context):
        for line in _lines:
            self.layout.label(text=line)


def register_stale(found: str | None, expected: str) -> None:
    """Register only the notice; the engine, its properties and its panels stay unregistered."""
    global _registered, _lines
    _lines = stale_lines(found, expected, _site_packages_hint())
    if not _registered:
        bpy.utils.register_class(PAINTERLY_PT_stale_native)
        _registered = True


def unregister_stale() -> bool:
    """Remove the notice if :func:`register_stale` registered it; True when it did."""
    global _registered
    if not _registered:
        return False
    bpy.utils.unregister_class(PAINTERLY_PT_stale_native)
    _registered = False
    return True
