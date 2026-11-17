# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene.set_time (V1X-NODES batch 32, Scene Time): the binding's contract.

The stored values reach kernel_data.scene_time through the device update; the C++ tests check that
path (src/test/test_cycles_svm_batch_32.cpp). Here: the signature, the refusals of a non-finite
value and of a wrong type, and that a refused call leaves the scene usable.
"""

import math

import pytest
from _painterly import Scene


def test_set_time_takes_two_floats_and_returns_none() -> None:
    scene = Scene()
    assert scene.set_time(1.0, 24.0) is None
    assert scene.set_time(seconds=0.5, frame=12) is None


def test_a_non_finite_value_is_a_value_error() -> None:
    scene = Scene()
    for seconds, frame in [(math.nan, 1.0), (1.0, math.nan), (math.inf, 1.0), (1.0, -math.inf)]:
        with pytest.raises(ValueError, match="finite"):
            scene.set_time(seconds, frame)


def test_a_wrong_type_is_a_type_error() -> None:
    scene = Scene()
    with pytest.raises(TypeError):
        scene.set_time("1.0", 24.0)
    with pytest.raises(TypeError):
        scene.set_time(1.0, None)


def test_a_refused_call_leaves_the_scene_usable() -> None:
    scene = Scene()
    with pytest.raises(ValueError):
        scene.set_time(math.nan, 0.0)
    scene.set_time(2.0, 48.0)
    scene.clear()
    scene.set_time(0.0, 0.0)
