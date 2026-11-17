# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The decimal reading of float32 Blender values (V1X-EXACT-01, SPEC §6, proposal G3).

Blender stores object and light values as float32. An artist who types ``1.45`` gets the float32
nearest ``1.45``, whose double value is ``1.4500000476837158``. :func:`decimal_value` reads such a
value back as the double nearest the shortest decimal that names the float32:
``float(str(float32))``. So a typed ``1.45`` is the double ``1.45``. A float32 with no short name,
such as ``1/3``, reads as the double of its shortest repr, which names the same float32.

This module is pure numpy: no ``bpy``, so the tests need no Blender.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np


def decimal_value(x) -> float:
    """The double nearest the shortest decimal that names ``x`` as a float32.

    ``x`` is first cast to ``np.float32``; ``str`` of a float32 is its shortest round-trip decimal.
    NaN and the infinities pass through as ``nan``, ``inf`` and ``-inf``. ``-0.0`` keeps its sign.
    """
    return float(str(np.float32(x)))


def decimal_vector(v: Iterable) -> tuple[float, float, float]:
    """:func:`decimal_value` over the three channels of a vector, as a tuple of three doubles."""
    x, y, z = v
    return (decimal_value(x), decimal_value(y), decimal_value(z))
