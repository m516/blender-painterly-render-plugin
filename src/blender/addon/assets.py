# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The bundled demo asset library of the Painterly add-on (V1X-EXACT-10).

An extension manifest cannot declare an asset library, so the add-on adds one to the user's
preferences when it registers: ``bpy.context.preferences.filepaths.asset_libraries.new(name,
directory)`` (Blender 5.2.2). The library's directory is the ``assets/`` folder of the installed
extension, which holds ``painterly_demo_scenes.blend`` and its catalog
(``tools/make_demo_assets.py``). The library's import method is ``APPEND``: demo scenes are meant
to be edited, so an asset is copied into the user's file, not linked back to the library.

:func:`register` adds the entry only when no entry with that directory exists, and records that it
did. :func:`unregister` removes that one entry, and only when :func:`register` added it: a library
the user already had, with our directory or another, is never changed or removed.

This module imports ``bpy`` only inside functions, so the registration logic is testable with a
stand-in for the preferences (``tests/blender/test_assets_registration.py``).
"""

from __future__ import annotations

import os
from pathlib import Path

# The name the Asset Browser shows for the library.
LIBRARY_NAME = "Painterly Demo Scenes"
# The bundled folder of the installed extension: this module's sibling ``assets/``.
ASSETS_DIR = Path(__file__).resolve().parent / "assets"

# The library entry imports by APPEND: assets are copied into the file (Opus, 2026-11-17).
IMPORT_METHOD = "APPEND"

# True while this add-on owns the library entry it added in :func:`register`.
_added_entry = False


def _same_directory(path: str, directory: str) -> bool:
    """Whether two library paths name the same directory (normalised, as the platform compares)."""
    return os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(directory))


def _libraries(preferences):
    """The ``asset_libraries`` collection of ``preferences``, or of ``bpy.context.preferences``."""
    if preferences is None:
        import bpy

        preferences = bpy.context.preferences
    return preferences.filepaths.asset_libraries


def register(preferences=None) -> None:
    """Add the demo library to the preferences, unless a library with its directory already exists.

    Args:
        preferences: the preferences object; ``bpy.context.preferences`` when omitted.
    """
    global _added_entry
    libraries = _libraries(preferences)
    directory = str(ASSETS_DIR)
    if any(_same_directory(library.path, directory) for library in libraries):
        # Our entry from an earlier registration keeps its ownership; a user's entry is left alone.
        return
    entry = libraries.new(name=LIBRARY_NAME, directory=directory)
    entry.import_method = IMPORT_METHOD
    _added_entry = True


def unregister(preferences=None) -> None:
    """Remove the demo library entry that :func:`register` added; any other library stays.

    Args:
        preferences: the preferences object; ``bpy.context.preferences`` when omitted.
    """
    global _added_entry
    if not _added_entry:
        return
    libraries = _libraries(preferences)
    directory = str(ASSETS_DIR)
    for library in libraries:
        if library.name == LIBRARY_NAME and _same_directory(library.path, directory):
            libraries.remove(library)
            break
    _added_entry = False
