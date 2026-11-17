# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The colour rows of the scene-linear working space (V1X-COLOUR-ROWS, R6).

Cycles derives its ``xyz_to_*`` and ``rec709_to_*`` rows from OCIO's current configuration when
the shader manager starts (``intern/cycles/scene/shader.cpp:995-1023``, through
``ColorSpaceManager::get_xyz_to_scene_linear_rgb``, ``util/colorspace.cpp:737-793``). Painterly has
no OCIO, so this module computes the two matrices with Cycles' derivation, from the configuration
the image code reads (:func:`sync.image.colour_config`), and the core derives the rest
(``Scene.set_colour_rows``, ``ShaderManager::set_xyz_transforms``).

Each matrix is a 3x3 float32 array, row-major, as Cycles' Transform rows: row ``i`` of
``xyz_to_rgb`` is ``xyz_to_r``, ``xyz_to_g``, ``xyz_to_b`` for ``i = 0, 1, 2``; the same for
``rec709_to_rgb``.

The arithmetic is Cycles' own float32 arithmetic, operation by operation, as Blender 5.2.2 runs it
on a CPU with AVX2 (the golden band, 2^-30 in output space, is a few float32 ulps of radiance, and
a float64 port misses Cycles' rows by up to 46 ulps):

- ``transform_inverse`` (``util/transform.h:529-584``) takes ``transform_inverse_cpu_avx2``
  (``util/transform_avx2.cpp``). Its cross products are ``_mm_fmsub_ps`` (one rounding,
  ``util/transform.h:500-512``) and its determinant is ``_mm_dp_ps``. Blender compiles Cycles with
  ``-freciprocal-math`` (``intern/cycles/CMakeLists.txt:177``), so the adjoint rows are multiplied
  by ``1 / det`` instead of divided by ``det``: the function in Blender 5.2.2's binary is one
  ``vdivps`` of 1.0f by the broadcast determinant and three ``vmulps`` (disassembled at
  ``0x5223bd0``, V1X-COLOUR-ROWS commit message).
- ``Transform * Transform`` (``util/transform.h:273-285``) is ``dot`` of float4 rows and columns,
  ``_mm_dp_ps`` (``util/math_float4.h:391-403``): the products, then ``(p0 + p1) + p2``, each
  rounded to float32 (the w lanes are zero).
- The Rec.709 test is ``transform_equal_threshold`` (``util/transform.h:381-393``) in float32.

A CPU without AVX2 runs ``transform_inverse_impl`` without the fused cross product, so Cycles'
own rows can differ there in the last bit; this module follows the AVX2 path.

This module imports no ``bpy`` or OCIO: the caller passes the configuration, so the arithmetic is
testable with any configuration.
"""

from __future__ import annotations

from fractions import Fraction

import numpy as np

# util/colorspace.cpp:687-703, get_xyz_to_rec709(): the textbook XYZ-to-linear-Rec.709 matrix, as
# make_transform's float literals (rows).
XYZ_TO_REC709 = np.array(
    [
        [3.2404542, -1.5371385, -0.4985314],
        [-0.9692660, 1.8760108, 0.0415560],
        [0.0556434, -0.2040259, 1.0572252],
    ],
    dtype=np.float32,
)
# util/colorspace.cpp:765-776, the OCIO builtin UTILITY - ACES-AP0_to_CIE-XYZ-D65_BFD, as
# make_transform's float literals (rows).
ACES_AP0_TO_XYZ_D65 = np.array(
    [
        [0.938280, -0.004451, 0.016628],
        [0.337369, 0.729522, -0.066890],
        [0.001174, -0.003711, 1.091595],
    ],
    dtype=np.float32,
)
# util/colorspace.cpp:839: get_scene_linear_interop_id() calls
# transform_equal_threshold(xyz_to_rgb, get_xyz_to_rec709(), 0.0001f).
REC709_THRESHOLD = np.float32(0.0001)


def _round_f32(value: Fraction) -> np.float32:
    """The float32 nearest to the exact ``value``, ties to even (IEEE 754 round to nearest).

    ``float(value)`` is the nearest float64; rounding that to float32 can differ from rounding
    ``value`` itself only by one float32 step, so the nearest of the candidate and its two
    neighbours, compared exactly, is the correctly rounded result.
    """
    candidate = np.float32(float(value))
    best = candidate
    for neighbour in (
        np.nextafter(candidate, np.float32(-np.inf)),
        np.nextafter(candidate, np.float32(np.inf)),
    ):
        d_neighbour = abs(Fraction(float(neighbour)) - value)
        d_best = abs(Fraction(float(best)) - value)
        if d_neighbour < d_best or (
            d_neighbour == d_best and int(neighbour.view(np.uint32)) % 2 == 0
        ):
            best = neighbour
    return best


def _mul(a, b) -> np.float32:
    """``a * b`` in float32."""
    return np.float32(np.float32(a) * np.float32(b))


def _add(a, b) -> np.float32:
    """``a + b`` in float32."""
    return np.float32(np.float32(a) + np.float32(b))


def _fms(a, b, c) -> np.float32:
    """``a * b - c`` with one rounding, as ``_mm_fmsub_ps`` computes it (exact, then rounded)."""
    return _round_f32(Fraction(float(a)) * Fraction(float(b)) - Fraction(float(c)))


def _cross(a, b) -> tuple[np.float32, np.float32, np.float32]:
    """``transform_inverse_cross`` (util/transform.h:500-512), AVX2 path.

    ``_mm_fmsub_ps(a, shuffle(b), shuffle(a) * b)`` shuffled back: component ``x`` is
    ``a.y * b.z - round(a.z * b.y)``, and so on cyclically.
    """
    return (
        _fms(a[1], b[2], _mul(a[2], b[1])),
        _fms(a[2], b[0], _mul(a[0], b[2])),
        _fms(a[0], b[1], _mul(a[1], b[0])),
    )


def _dot(a, b) -> np.float32:
    """``_mm_dp_ps``: the three products, then ``(p0 + p1) + p2``, each rounded to float32."""
    return _add(_add(_mul(a[0], b[0]), _mul(a[1], b[1])), _mul(a[2], b[2]))


def _inverse(m: np.ndarray) -> np.ndarray:
    """``transform_inverse`` of a 3x3 (util/transform.h:529-584), as Blender 5.2.2 runs it.

    The columns ``x``, ``y``, ``z`` of ``m``; ``det = dot(x, cross(y, z))``; the rows of the
    inverse are ``cross(y, z)``, ``cross(z, x)`` and ``cross(x, y)``, each times ``1 / det``
    (``-freciprocal-math``, see the module docstring).

    Raises:
        ValueError: for ``det == 0``. Cycles nudges such a matrix (util/transform.h:541-556); no
            colour space has a singular matrix, so the nudge is not ported.
    """
    x = (m[0, 0], m[1, 0], m[2, 0])
    y = (m[0, 1], m[1, 1], m[2, 1])
    z = (m[0, 2], m[1, 2], m[2, 2])
    yz = _cross(y, z)
    det = _dot(x, yz)
    if det == 0.0:
        raise ValueError("sync.colour: a colour matrix with determinant 0 has no inverse")
    reciprocal = np.float32(np.float32(1.0) / det)
    rows = (yz, _cross(z, x), _cross(x, y))
    return np.array([[_mul(c, reciprocal) for c in row] for row in rows], dtype=np.float32)


def _matmul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cycles' ``Transform * Transform`` of two 3x3 (util/transform.h:273-285)."""
    return np.array(
        [[_dot(a[i], (b[0, j], b[1, j], b[2, j])) for j in range(3)] for i in range(3)],
        dtype=np.float32,
    )


def _to_scene_linear(config, colourspace: str) -> np.ndarray | None:
    """Cycles' to_scene_linear_transform (util/colorspace.cpp:657-684).

    The matrix from ``colourspace`` to scene linear, or None when OCIO has no processor for it.
    """
    try:
        processor = config.getProcessor("scene_linear", colourspace)
    except Exception:  # OCIO::Exception in Cycles
        return None
    if processor is None:
        return None
    cpu = processor.getDefaultCPUProcessor()
    if cpu is None:
        return None
    # The processor applied to the identity's rows gives S, whose row i is f(e_i) (Cycles writes
    # the rows in place, applyRGB on &to_scene_linear.x.x). The result is transform_transposed_
    # inverse(S) (util/transform.cpp:15-19): the transpose of transform_inverse(S).
    rows = np.eye(3, dtype=np.float32)
    cpu.applyRGB(rows)
    return np.ascontiguousarray(_inverse(rows).T)


def xyz_to_scene_linear_rgb(config) -> np.ndarray:
    """Cycles' ColorSpaceManager::get_xyz_to_scene_linear_rgb (util/colorspace.cpp:737-793).

    Returns the float32 3x3 matrix ``xyz_to_rgb``. Without the scene_linear role, or when a
    conversion fails, it is the textbook XYZ-to-Rec.709 matrix, as in Cycles.
    """
    fallback = XYZ_TO_REC709.copy()
    if not config.hasRole("scene_linear"):
        return fallback

    if config.hasRole("aces_interchange"):
        aces_to_rgb = _to_scene_linear(config, "aces_interchange")
        if aces_to_rgb is None:
            return fallback
        # Cycles: xyz_to_rgb = aces_to_rgb * transform_inverse(ACES_AP0_to_xyz_D65).
        return _matmul(aces_to_rgb, _inverse(ACES_AP0_TO_XYZ_D65))

    if config.hasRole("XYZ"):
        xyz_to_rgb = _to_scene_linear(config, "XYZ")
        if xyz_to_rgb is not None:
            return xyz_to_rgb

    return fallback


def colour_rows(config) -> tuple[np.ndarray, np.ndarray]:
    """The working space's ``(xyz_to_rgb, rec709_to_rgb)``, both float32 (3, 3), row-major.

    ``rec709_to_rgb`` is the identity when every entry of ``xyz_to_rgb`` is within
    REC709_THRESHOLD of the textbook Rec.709 matrix (Cycles' lin_rec709_scene interop id,
    scene/shader.cpp:1001-1007); otherwise it is ``xyz_to_rgb * inverse(XYZ_TO_REC709)``
    (scene/shader.cpp:1008-1013). Blender 5.2.2's own Linear Rec.709 is not within it (its XYZ
    matrix starts 3.2409699, util/colorspace.cpp's 3.2404542), so there too the rows are derived.

    Args:
        config: a PyOpenColorIO configuration, normally ``GetCurrentConfig()``.
    """
    xyz_to_rgb = xyz_to_scene_linear_rgb(config)
    if np.all(np.abs(xyz_to_rgb - XYZ_TO_REC709) <= REC709_THRESHOLD):
        return xyz_to_rgb, np.eye(3, dtype=np.float32)
    return xyz_to_rgb, _matmul(xyz_to_rgb, _inverse(XYZ_TO_REC709))
