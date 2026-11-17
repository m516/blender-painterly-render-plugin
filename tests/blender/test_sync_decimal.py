# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The decimal reading of float32 values (V1X-EXACT-01, ``sync/decimal.py``, SPEC §6).

Every expected value is a literal, or the float32 round-trip of the literal, compared with exact
equality. The module is pure numpy, so these tests need no Blender.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from painterly.sync.decimal import decimal_value, decimal_vector


@pytest.mark.parametrize(
    "typed",
    [1.45, -1.9, -4.4, 0.6, 1.05, 2.05, 1.95, 0.75, 2.75, 5.5],
)
def test_typed_decimal_reads_back_as_the_double_of_that_decimal(typed: float) -> None:
    # The artist types the decimal; Blender stores its float32; the reading is the decimal's double.
    assert decimal_value(np.float32(typed)) == typed


def test_float32_without_a_short_name_reads_as_its_shortest_repr() -> None:
    # 1/3 has no short decimal as a float32. The reading is float(str(float32)), which is
    # '0.33333334' as a double. It is not float(np.float32(1/3)) (0.3333333432674408): the card's
    # wording said that, but the card's formula gives the shortest repr, so this test
    # follows the formula.
    value = np.float32(1 / 3)
    assert decimal_value(value) == float(str(value)) == 0.33333334
    # The reading names the same float32 again, so the float32 storage is unchanged.
    assert np.float32(decimal_value(value)) == value


def test_zero_keeps_its_sign() -> None:
    assert decimal_value(np.float32(0.0)) == 0.0
    assert math.copysign(1.0, decimal_value(np.float32(0.0))) == 1.0
    assert math.copysign(1.0, decimal_value(np.float32(-0.0))) == -1.0


def test_inf_and_nan_pass_through() -> None:
    assert decimal_value(np.float32(math.inf)) == math.inf
    assert decimal_value(np.float32(-math.inf)) == -math.inf
    assert math.isnan(decimal_value(np.float32(math.nan)))


def test_input_is_cast_to_float32_first() -> None:
    # A float64 that float32 rounds to 1.0 reads as 1.0, not as its own shortest repr.
    assert decimal_value(1.00000001) == 1.0


def test_vector_maps_each_channel() -> None:
    result = decimal_vector((np.float32(1.45), np.float32(-1.9), np.float32(0.6)))
    assert isinstance(result, tuple)
    assert result == (1.45, -1.9, 0.6)
