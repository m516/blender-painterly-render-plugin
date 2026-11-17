# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The IES profile of an IES Texture node (V1X-NODES batch 29, ``sync/ies.py``) on bpy 5.2.2.

EXTERNAL reads the file at ``filepath`` (Cycles' ``add_ies_from_file``, scene/light.cpp:1533-1548),
INTERNAL the Text datablock's lines, each followed by a newline (Cycles'
``get_text_datablock_content``,
blender/util.h:511-527). A missing file warns once per path and gives the invalid profile, as Cycles
gives empty content. Each expected value is a literal, compared with equality.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import bpy
import pytest
from painterly.sync.ies import ies_bytes_of, ies_file_bytes, ies_text_bytes

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "data" / "ies" / "painterly_fixture.ies"


def _ies_node(name: str) -> bpy.types.Node:
    """A fresh IES Texture in an empty node tree."""
    tree = bpy.data.materials.new(name).node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    return tree.nodes.new("ShaderNodeTexIES")


def test_a_fresh_node_is_internal_with_no_text() -> None:
    """Blender's default mode is INTERNAL, and a node with no Text datablock has no profile."""
    node = _ies_node("batch 29 fresh")
    assert node.mode == "INTERNAL"
    assert node.ies is None
    assert ies_bytes_of(node) == b""


def test_internal_mode_reads_the_text_datablock_line_by_line() -> None:
    """Each line of the Text datablock is followed by a newline (get_text_datablock_content)."""
    node = _ies_node("batch 29 internal")
    text = bpy.data.texts.new("batch 29 profile.ies")
    text.write("line one\nline two")
    node.ies = text
    assert ies_bytes_of(node) == b"line one\nline two\n"


def test_internal_mode_ignores_the_filepath() -> None:
    """The mode decides the source: INTERNAL reads the datablock even when a file path is set."""
    node = _ies_node("batch 29 internal path")
    text = bpy.data.texts.new("batch 29 other profile.ies")
    text.write("text only")
    node.ies = text
    node.filepath = str(FIXTURE)
    assert ies_bytes_of(node) == b"text only\n"


def test_external_mode_reads_the_file_bytes() -> None:
    """EXTERNAL reads the file at filepath, byte for byte (the fixture, as Cycles reads it)."""
    node = _ies_node("batch 29 external")
    node.mode = "EXTERNAL"
    node.filepath = str(FIXTURE)
    assert ies_bytes_of(node) == FIXTURE.read_bytes()


def test_external_mode_with_no_path_is_the_empty_profile_without_a_warning() -> None:
    """Cycles' empty filename gives empty content and logs nothing (add_ies_from_file)."""
    node = _ies_node("batch 29 no path")
    node.mode = "EXTERNAL"
    node.filepath = ""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert ies_bytes_of(node) == b""
    assert [w for w in caught if "IES" in str(w.message)] == []


def test_a_missing_file_warns_once_per_path_and_is_the_empty_profile(tmp_path: Path) -> None:
    """An unreadable file gives b"" and one warning, however many nodes read it (Cycles logs"
    "once)."""
    missing = tmp_path / "missing.ies"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert ies_file_bytes(str(missing)) == b""
        assert ies_file_bytes(str(missing)) == b""
    messages = [str(w.message) for w in caught if "IES" in str(w.message)]
    assert len(messages) == 1
    assert str(missing) in messages[0]
    assert "100 times Strength" in messages[0]


def test_the_text_helper_of_no_datablock_is_empty() -> None:
    assert ies_text_bytes(None) == b""


@pytest.mark.parametrize("mode", ["INTERNAL", "EXTERNAL"])
def test_two_nodes_with_the_same_text_read_the_same_bytes(mode: str, tmp_path: Path) -> None:
    """Equal text gives equal bytes whichever source it came from (the core shares the slot)."""
    copy = tmp_path / "copy.ies"
    copy.write_bytes(FIXTURE.read_bytes())
    text = bpy.data.texts.new(f"batch 29 shared {mode}")
    text.write(FIXTURE.read_text(encoding="utf-8").rstrip("\n"))
    first = _ies_node(f"batch 29 shared a {mode}")
    second = _ies_node(f"batch 29 shared b {mode}")
    for node in (first, second):
        node.mode = mode
        if mode == "INTERNAL":
            node.ies = text
        else:
            node.filepath = str(copy)
    assert ies_bytes_of(first) == ies_bytes_of(second)
    assert ies_bytes_of(first) == FIXTURE.read_bytes()
