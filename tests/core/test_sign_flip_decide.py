# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests of ``ensemble.decide``, the sign-flip decision against a reference ensemble's mean.

These use only exact arithmetic (values chosen so every difference is exactly representable), so
each p-value is an exact count of sign patterns, with no tolerance.
"""

import pytest
from painterly_analysis import ensemble

N = 16


def _runs(values: list[float], key: str = "k") -> list[dict]:
    return [{key: v} for v in values]


def test_all_positive_shift_gives_the_two_sided_minimum() -> None:
    # Every difference is +1 (the reference mean is exactly 0.5 and the runs are 1.5). The all-plus
    # pattern is the observed one and the all-minus pattern is its mirror, so the two-sided exact
    # p is 2 / 2**16. A one-sided test would give 1 / 2**16 (the mutant this test catches).
    a = _runs([1.5] * N)
    reference = _runs([0.5] * N)
    comparison = ensemble.decide(a, reference, ["k"], alpha=0.01)
    assert comparison.pvalues["k"] == 2 / 2**N
    assert comparison.rejected["k"] is True
    assert comparison.min_attainable_p == 2 / 2**N


def test_no_shift_is_not_rejected() -> None:
    # The runs equal the reference mean: every difference is 0, every pattern ties the observed
    # statistic, so p = 1.
    a = _runs([0.5] * N)
    reference = _runs([0.5] * N)
    comparison = ensemble.decide(a, reference, ["k"], alpha=0.01)
    assert comparison.pvalues["k"] == 1.0
    assert comparison.rejected["k"] is False


def test_holm_is_applied_over_the_keys() -> None:
    # Two keys: "big" is rejected at 2/2**16 (<= 0.01 / 2), "flat" is not (p = 1).
    a = [{"big": 1.5, "flat": 0.5} for _ in range(N)]
    reference = [{"big": 0.5, "flat": 0.5} for _ in range(N)]
    comparison = ensemble.decide(a, reference, ["big", "flat"], alpha=0.01)
    assert comparison.rejected == {"big": True, "flat": False}


def test_power_guard_raises_when_no_key_can_be_rejected() -> None:
    # n = 8 gives a two-sided minimum of 2 / 256 = 0.0078, above alpha / 9 = 0.0011 for nine keys.
    keys = [f"k{i}" for i in range(9)]
    a = [{key: 1.5 for key in keys} for _ in range(8)]
    reference = [{key: 0.5 for key in keys} for _ in range(8)]
    with pytest.raises(ValueError, match="no key can be rejected"):
        ensemble.decide(a, reference, keys, alpha=0.01)


def test_nan_is_refused() -> None:
    a = _runs([float("nan")] * N)
    reference = _runs([0.5] * N)
    with pytest.raises(ValueError, match="finite"):
        ensemble.decide(a, reference, ["k"], alpha=0.01)
