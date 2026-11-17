# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The pure-numpy half of the camera sync: raster → camera space and Blender's sensor fit (T5.1).

No ``bpy``, so the two functions are unit-testable without Blender
(``tests/core/test_camera_math.py`` loads this file by path). :mod:`sync.camera` composes them with
Blender's ``Object.calc_matrix_camera`` and ``Camera.view_frame``.

Conventions, both fixed by the project:

- Raster coordinates are ``(x, y)`` in pixels with the origin at the top-left corner of the image,
  ``x`` growing right and ``y`` growing down (SPEC §0; ``_painterly.pyi`` gives the core's buffers
  the same order). The outer frame corner is therefore ``(0, 0)`` at the top left and
  ``(width, height)`` at the bottom right, and a pixel's centre is at ``+0.5`` in each axis — the
  caller of :func:`raster_to_camera` adds that, this module does not.
- Camera space is Blender's (SPEC §7): +X right, +Y up, −Z along the viewing direction, so a
  raster point maps to a point whose ``z`` is negative.

``projection`` is Blender's ``Object.calc_matrix_camera`` matrix: it maps camera space to clip
space, and the projection divide by ``w`` gives normalised device coordinates (NDC) in
``[-1, 1]``. :func:`raster_to_camera` returns the composed raster → camera matrix, so that the
core's kernel (``src/painterly/kernel/camera/camera.h``, ``painterly_camera_raster_to_camera``)
computes ``p = raster_to_camera · (raster_x, raster_y, 0, 1)`` and ``Pc = p.xyz / p.w``.
"""

from __future__ import annotations

import numpy as np

# SPEC §0: the raster's origin is the top-left corner. In NDC x grows right from -1 to +1 and y
# grows up from -1 to +1, so raster x scales by +2/width and raster y by -2/height, with the
# offsets that put the image's outer corners at ±1. The third row carries the image plane's
# z = -1 and the fourth the homogeneous w = 1 (SPEC §7: the core's camera point is p.xyz / p.w).
NDC_FROM_RASTER = np.array(
    [
        [2.0, 0.0, 0.0, -1.0],
        [0.0, -2.0, 0.0, 1.0],
        [0.0, 0.0, 0.0, -1.0],
        [0.0, 0.0, 0.0, 1.0],
    ],
    dtype=np.float64,
)

# Blender's ``Camera.sensor_fit`` enum identifiers (Blender v5.2.2, ``DNA_camera_types.h``), and
# the two fit names the core's ``set_camera_*`` take (``_painterly.pyi``).
SENSOR_FIT_AUTO = "AUTO"
SENSOR_FIT_HORIZONTAL = "HORIZONTAL"
SENSOR_FIT_VERTICAL = "VERTICAL"

FIT_HORIZONTAL = "horizontal"
FIT_VERTICAL = "vertical"


def raster_to_camera(projection: np.ndarray, width: int, height: int) -> np.ndarray:
    """The composed raster → camera matrix of a perspective or orthographic camera.

    A raster point ``(x, y)`` becomes the NDC point ``(2x/width − 1, 1 − 2y/height, −1, 1)``, and
    the camera-space point is that NDC point through ``inverse(projection)``; the matrix returned
    here is the two steps composed, so one product per raster point suffices.

    Args:
        projection: Blender's ``calc_matrix_camera`` projection matrix, (4, 4) float, camera
            space → clip space. It may be any real dtype; it is read as float64.
        width: the image width in pixels, at least 1.
        height: the image height in pixels, at least 1.

    Returns:
        A C-contiguous (4, 4) float64 matrix, row-major: ``p = matrix · (x, y, 0, 1)``, and the
        camera-space point is ``p.xyz / p.w``.
    """
    matrix = np.asarray(projection, dtype=np.float64)
    if matrix.shape != (4, 4):
        raise ValueError(f"raster_to_camera: projection must be (4, 4), not {matrix.shape}")
    if width < 1 or height < 1:
        raise ValueError(f"raster_to_camera: the image must be at least 1x1, not {width}x{height}")

    # The raster → NDC scale depends on the image size; the rest of the table is a constant.
    ndc_from_raster = NDC_FROM_RASTER.copy()
    ndc_from_raster[0, 0] /= width
    ndc_from_raster[1, 1] /= height

    return np.ascontiguousarray(np.linalg.inv(matrix) @ ndc_from_raster)


def camera_fit(
    sensor_fit: str,
    width: int,
    height: int,
    pixel_aspect_x: float,
    pixel_aspect_y: float,
) -> str:
    """Blender's sensor fit, resolved to the image side the camera's field of view fits.

    This is the rule ``calc_matrix_camera`` applies (Blender v5.2.2
    ``source/blender/blenkernel/intern/camera.cc:334-337, 483``): ``AUTO`` fits the larger of the
    two *rendered* sides, where a side is its pixel count times its pixel aspect, and
    ``HORIZONTAL``/``VERTICAL`` name the side explicitly. So the result is the side that ``F`` —
    the fitted image side of SPEC §7, which the core's jitter is a fraction of — measures.

    Args:
        sensor_fit: Blender's ``Camera.sensor_fit`` identifier: ``"AUTO"``, ``"HORIZONTAL"`` or
            ``"VERTICAL"``.
        width: the image width in pixels.
        height: the image height in pixels.
        pixel_aspect_x: the pixel width in Blender units, ``RenderSettings.pixel_aspect_x``.
        pixel_aspect_y: the pixel height in Blender units, ``RenderSettings.pixel_aspect_y``.

    Returns:
        ``"horizontal"`` or ``"vertical"``, the fit names ``Scene.set_camera_*`` take.

    Raises:
        ValueError: if ``sensor_fit`` is not one of Blender's three identifiers.
    """
    if sensor_fit == SENSOR_FIT_HORIZONTAL:
        return FIT_HORIZONTAL
    if sensor_fit == SENSOR_FIT_VERTICAL:
        return FIT_VERTICAL
    if sensor_fit != SENSOR_FIT_AUTO:
        raise ValueError(
            f"camera_fit: unknown sensor_fit {sensor_fit!r}; expected one of "
            f"{(SENSOR_FIT_AUTO, SENSOR_FIT_HORIZONTAL, SENSOR_FIT_VERTICAL)}"
        )
    # AUTO: the larger rendered side wins, and a tie is horizontal (Blender's `>=`).
    if width * pixel_aspect_x >= height * pixel_aspect_y:
        return FIT_HORIZONTAL
    return FIT_VERTICAL


# The two camera kinds of the viewport (``_painterly.pyi``: ``set_camera_perspective`` and
# ``set_camera_orthographic``).
KIND_PERSPECTIVE = "perspective"
KIND_ORTHOGRAPHIC = "orthographic"

# The last row of a projection matrix, by kind. These are the definitions of the two projections:
# a perspective projection writes clip w = -z (the pinhole divide), an orthographic one w = 1.
PERSPECTIVE_LAST_ROW = (0.0, 0.0, -1.0, 0.0)
ORTHOGRAPHIC_LAST_ROW = (0.0, 0.0, 0.0, 1.0)

# The NDC point at the centre of the near plane (OpenGL clip conventions: NDC z = -1 is near).
NDC_NEAR_CENTRE = np.array([0.0, 0.0, -1.0, 1.0], dtype=np.float64)


def projection_kind(projection: np.ndarray) -> str:
    """Whether a projection matrix is perspective or orthographic, read from its last row.

    Args:
        projection: a (4, 4) camera space → clip space matrix, e.g. ``RegionView3D.window_matrix``.

    Returns:
        :data:`KIND_PERSPECTIVE` or :data:`KIND_ORTHOGRAPHIC`.

    Raises:
        ValueError: if the last row is neither definition's.
    """
    last_row = tuple(float(value) for value in np.asarray(projection, dtype=np.float64)[3])
    if last_row == PERSPECTIVE_LAST_ROW:
        return KIND_PERSPECTIVE
    if last_row == ORTHOGRAPHIC_LAST_ROW:
        return KIND_ORTHOGRAPHIC
    raise ValueError(
        f"projection_kind: the last row {last_row} is neither perspective "
        f"{PERSPECTIVE_LAST_ROW} nor orthographic {ORTHOGRAPHIC_LAST_ROW}"
    )


def view_camera(
    window_matrix: np.ndarray,
    view_matrix: np.ndarray,
    width: int,
    height: int,
    clip_start: float,
    clip_end: float,
    *,
    camera_view: bool = False,
) -> tuple[str, np.ndarray, np.ndarray, str, tuple[float, float]]:
    """The core camera of a 3D viewport region (V1X-VIEWPORT, SPEC §7 R8).

    The viewport is drawn with ``window_matrix`` (camera → clip) and ``view_matrix`` (world →
    camera), so the core gets the same two: ``raster_to_camera`` of the window matrix over the
    region's pixels, and the inverse view matrix as the camera → world transform. In camera view
    the window matrix already holds the camera frame, its zoom and its offset.

    The clip is the region's ``(clip_start, clip_end)``: the camera's clip in camera view, the
    View3D's clip otherwise (:func:`sync.camera.view_clip`). The core's rays start on the near
    plane ``clip_start`` and end at ``clip_end``, for perspective and orthographic alike.

    One exception: an orthographic view that is not a camera view clips at Blender's symmetric
    ``[-clip_end/2, clip_end/2]`` around the view point (Cycles copies it, ``camera.cpp:977-980``).
    Its near plane lies behind the view point, which the core's clip refuses, so the camera →
    world origin is moved along the view axis onto that near plane, and the clip becomes
    ``(0, clip_end)``. A move along the viewing direction does not change an orthographic image,
    only where its rays start.

    Args:
        window_matrix: ``RegionView3D.window_matrix``, (4, 4).
        view_matrix: ``RegionView3D.view_matrix``, (4, 4), world → camera.
        width: the region width in pixels, at least 1.
        height: the region height in pixels, at least 1.
        clip_start: the region's near clip, in scene units.
        clip_end: the region's far clip, in scene units.
        camera_view: whether the region is a camera view (keyword only).

    Returns:
        ``(kind, raster_to_camera, camera_to_world, fit, clip)``: the kind
        (:func:`projection_kind`), the C-contiguous (4, 4) float64 matrices ``set_camera_*``
        takes, the fit, and the clip ``set_camera_*`` takes. The region is the image and has
        square pixels, so the fit is :func:`camera_fit`'s ``AUTO`` rule on it.

    Raises:
        ValueError: for a projection that is neither kind, or an empty region.
    """
    projection = np.asarray(window_matrix, dtype=np.float64)
    kind = projection_kind(projection)
    raster = raster_to_camera(projection, width, height)
    camera_to_world = np.linalg.inv(np.asarray(view_matrix, dtype=np.float64))
    clip = (float(clip_start), float(clip_end))
    if kind == KIND_ORTHOGRAPHIC and not camera_view:
        near = np.linalg.inv(projection) @ NDC_NEAR_CENTRE
        to_near_plane = np.identity(4)
        to_near_plane[2, 3] = near[2] / near[3]
        camera_to_world = camera_to_world @ to_near_plane
        clip = (0.0, float(clip_end))
    fit = camera_fit(SENSOR_FIT_AUTO, width, height, 1.0, 1.0)
    return kind, raster, np.ascontiguousarray(camera_to_world), fit, clip
