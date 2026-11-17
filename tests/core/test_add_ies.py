# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""``Scene.add_ies``, ``Scene.ies_is_valid`` and the ``ies_slot`` parameter on the built module
(V1X-NODES batch 29, binding revision 3: docs/proposals/binding-revision-3-ies.md).

The slots are dense from 0 and keyed by the bytes (Cycles keys them by a hash of the text,
scene/light.cpp:1551-1589); an empty or unparsable text takes an invalid slot. The fixture is the
hand-written profile tests/data/ies/painterly_fixture.ies.
"""

from pathlib import Path

import pytest
from _painterly import Scene

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "data" / "ies" / "painterly_fixture.ies"


def fixture_bytes() -> bytes:
    return FIXTURE.read_bytes()


def test_equal_bytes_share_one_slot():
    scene = Scene()
    text = fixture_bytes()
    assert scene.add_ies(text) == 0
    assert scene.add_ies(bytes(text)) == 0
    assert scene.ies_is_valid(0)


def test_different_bytes_take_the_next_dense_slot():
    scene = Scene()
    assert scene.add_ies(fixture_bytes()) == 0
    assert scene.add_ies(b"not an IES file") == 1
    assert scene.add_ies(fixture_bytes() + b"\n") == 2


def test_a_str_is_a_type_error():
    scene = Scene()
    with pytest.raises(TypeError) as error:
        scene.add_ies(fixture_bytes().decode("latin-1"))
    assert "text must be bytes" in str(error.value)


def test_empty_and_unparsable_texts_are_invalid_slots():
    scene = Scene()
    assert scene.add_ies(b"") == 0
    assert scene.add_ies(b"IESNA:LM-63-1995\nTILT=NONE\n1 2 3\n") == 1
    assert not scene.ies_is_valid(0)
    assert not scene.ies_is_valid(1)
    assert scene.add_ies(fixture_bytes()) == 2
    assert scene.ies_is_valid(2)


def test_ies_is_valid_refuses_a_slot_that_was_not_returned():
    scene = Scene()
    scene.add_ies(fixture_bytes())
    with pytest.raises(ValueError):
        scene.ies_is_valid(1)
    with pytest.raises(ValueError):
        scene.ies_is_valid(-1)


def test_clear_removes_every_slot():
    scene = Scene()
    scene.add_ies(fixture_bytes())
    scene.add_ies(b"")
    scene.clear()
    assert scene.add_ies(fixture_bytes()) == 0
    with pytest.raises(ValueError):
        scene.ies_is_valid(1)


def test_ies_slot_names_a_slot_of_an_ies_light_node():
    scene = Scene()
    slot = scene.add_ies(fixture_bytes())
    index = scene.add_shader([("ies_light", {"ies_slot": slot}, {"Strength": 1.0})], [])
    assert index == 0


def test_ies_slot_out_of_range_is_a_value_error():
    scene = Scene()
    scene.add_ies(fixture_bytes())
    with pytest.raises(ValueError):
        scene.add_shader([("ies_light", {"ies_slot": 1}, {})], [])
    with pytest.raises(ValueError):
        scene.add_shader([("ies_light", {"ies_slot": -1}, {})], [])


def test_ies_slot_that_is_not_an_int_is_a_type_error():
    scene = Scene()
    scene.add_ies(fixture_bytes())
    with pytest.raises(TypeError):
        scene.add_shader([("ies_light", {"ies_slot": "0"}, {})], [])


def test_ies_slot_on_another_node_is_refused():
    scene = Scene()
    scene.add_ies(fixture_bytes())
    with pytest.raises(ValueError):
        scene.add_shader([("emission", {"ies_slot": 0}, {})], [])


def test_a_refused_ies_slot_adds_no_shader():
    scene = Scene()
    scene.add_ies(fixture_bytes())
    with pytest.raises(ValueError):
        scene.add_shader([("ies_light", {"ies_slot": 3}, {})], [])
    assert scene.add_shader([("emission", {}, {})], []) == 0
