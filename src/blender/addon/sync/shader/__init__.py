# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's shader node trees → the core's shader graphs (M6b, BRIEF.md:212-232).

:mod:`sync.shader.flatten` (B7) turns a material's or the world's node tree into one flat graph of
real nodes and links. ``node_table`` and ``export`` (B8) map that graph to the core's
``Scene.add_shader``.

The modules here import ``bpy``, so this package's ``__init__`` imports none of them: a caller that
does not need Blender imports ``sync.shader.flatten`` by module only.
"""

from __future__ import annotations
