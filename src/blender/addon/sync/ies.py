# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The IES light profile of an IES Texture node: the bytes that ``Scene.add_ies`` takes (V1X-NODES"
"batch 29).

Cycles reads the profile in two modes (``blender/shader.cpp:1115-1131``). EXTERNAL reads the file at
``filepath``, made absolute (``blender_absolute_path``), as text
(``LightManager::add_ies_from_file``,
``scene/light.cpp:1533-1548``). INTERNAL takes the content of the Text datablock ``ies``
(``get_text_datablock_content``, ``blender/util.h:511-527``): every line followed by a newline.
Painterly
passes the bytes of either to the core, which keys the slot by the bytes (binding revision 3,
``docs/proposals/binding-revision-3-ies.md``), so two nodes that read equal text share one slot,
whichever
file or Text datablock it came from.

An empty path, or a node with no Text datablock, is empty content, as Cycles gives it: no warning,
and the
invalid profile. A file that cannot be read warns once per path (Cycles logs "Could not read IES
file
from ..."), and its node gets the invalid profile too.
"""

from __future__ import annotations

import warnings

import bpy

# The paths whose warning has been given: a file that does not read warns once, not once per node.
_WARNED_PATHS: set[str] = set()

# blender/util.h:511-527: each line of the Text datablock is followed by a newline.
_TEXT_LINE_END = "\n"


def ies_text_bytes(text: bpy.types.Text | None) -> bytes:
    """The content of an IES Text datablock, as Cycles reads it (``get_text_datablock_content``).

    Args:
        text: the node's ``ies`` Text datablock, or ``None`` when it has none.

    Returns:
        The lines joined, each followed by a newline, in UTF-8; ``b""`` for no datablock.
    """
    if text is None:
        return b""
    return "".join(line.body + _TEXT_LINE_END for line in text.lines).encode("utf-8")


def ies_file_bytes(path: str) -> bytes:
    """The bytes of an IES file, or ``b""`` (with one warning per path) when it cannot be read.

    Args:
        path: the absolute path of the file (``bpy.path.abspath`` of the node's ``filepath``).

    Returns:
        The file's bytes, or ``b""`` when it cannot be read.
    """
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        if path not in _WARNED_PATHS:
            _WARNED_PATHS.add(path)
            warnings.warn(
                f"Painterly: the IES file {path!r} could not be read: its IES Texture node gives "
                "the"
                ""
                "invalid profile, which renders 100 times Strength (Cycles logs 'Could not read IES"
                ""
                "file' and uses the same empty profile)",
                stacklevel=2,
            )
        return b""


def ies_bytes_of(node: bpy.types.Node) -> bytes:
    """The IES profile of an IES Texture node: the file in EXTERNAL mode, the Text datablock in"
    "INTERNAL.

    Args:
        node: a ``ShaderNodeTexIES``; its ``mode``, ``filepath`` and ``ies`` are read.

    Returns:
        The bytes that ``Scene.add_ies`` takes; ``b""`` for no profile.
    """
    if node.mode == "EXTERNAL":
        if not node.filepath:
            return b""
        return ies_file_bytes(bpy.path.abspath(node.filepath))
    return ies_text_bytes(node.ies)
