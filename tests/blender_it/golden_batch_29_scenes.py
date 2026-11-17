# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The golden scenes of node batch 29 (V1X-NODES batch 29): IES Texture, binding revision 3.

Two scenes on B9's ``build()`` (the plane, the camera and the film of ``golden_scenes``), each an
IES
Texture whose Fac is the Emission Color of the plane, its Vector input the Texture Coordinate
Generated
output (so each pixel reads the profile in its own direction):

- ``ies_plane_text``: the profile is a Text datablock, INTERNAL mode (the fixture's text, one line
per
  line of ``tests/data/ies/painterly_fixture.ies``).
- ``ies_plane_file``: the same profile read from the file, EXTERNAL mode, at the fixture's absolute
path.

Strength is ``IES_STRENGTH``, not 1. The fixture's candela run to 120, and the profile reaches
120 * 0.0706650768394 (the candela conversion of util/ies.cpp:131-137) at the peak, so at Strength 1
the
Cycles radiance exceeds DOMAIN_MAX (the band's domain, golden_batch_27_scenes.py); Strength 0.1
keeps the
largest value under it. Both engines read the same bytes through the same parser.

This module needs ``bpy`` and runs inside Blender only. ``golden_scenes.py`` registers each builder
lazily
by path (``_batch_builder``).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import bpy

# The fixture of the scenes: tests/data/ies/painterly_fixture.ies, beside the repository's tests.
FIXTURE = Path(__file__).resolve().parents[1] / "data" / "ies" / "painterly_fixture.ies"

# The Strength of the IES Texture (see the module docstring): 0.1 keeps the Cycles radiance in the
# band's domain.
IES_STRENGTH = 0.1


def _golden_scenes() -> ModuleType:
    """``golden_scenes.py`` loaded by path, as ``render_golden.py`` loads it."""
    path = Path(__file__).resolve().with_name("golden_scenes.py")
    spec = importlib.util.spec_from_file_location("golden_scenes", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _node(tree: bpy.types.NodeTree, idname: str, name: str) -> bpy.types.Node:
    """A node of ``idname`` named ``name`` in ``tree``."""
    node = tree.nodes.new(idname)
    node.name = name
    return node


def _plane_scene(mode: str) -> bpy.types.Scene:
    """Output <- Emission <- IES Texture (``mode``), its Vector Generated, on B9's plane."""
    scene = _golden_scenes().build()
    material = scene.objects["GoldenPlane"].data.materials[0]
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = _node(tree, "ShaderNodeOutputMaterial", "output")
    emit = _node(tree, "ShaderNodeEmission", "emit")
    emit.inputs["Strength"].default_value = 1.0
    coords = _node(tree, "ShaderNodeTexCoord", "coords")
    ies = _node(tree, "ShaderNodeTexIES", "ies")
    ies.inputs["Strength"].default_value = IES_STRENGTH
    if mode == "INTERNAL":
        text = bpy.data.texts.new("painterly_fixture.ies")
        text.write(FIXTURE.read_text(encoding="utf-8").rstrip("\n"))
        ies.ies = text
    else:
        ies.mode = "EXTERNAL"
        ies.filepath = str(FIXTURE)
    tree.links.new(coords.outputs["Generated"], ies.inputs["Vector"])
    tree.links.new(ies.outputs["Fac"], emit.inputs["Color"])
    tree.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    return scene


def ies_plane_text_scene() -> bpy.types.Scene:
    """The IES profile from a Text datablock (INTERNAL), read through Generated on the plane."""
    return _plane_scene("INTERNAL")


def ies_plane_file_scene() -> bpy.types.Scene:
    """The IES profile from the fixture file (EXTERNAL), read through Generated on the plane."""
    return _plane_scene("EXTERNAL")
