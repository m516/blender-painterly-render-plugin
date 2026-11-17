# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's scene camera → the core camera (T5.1, SPEC §7).

Mirrors Cycles' ``intern/cycles/blender/camera.cpp``: Blender's camera object is turned into the
core's camera by two matrices and a sensor fit.

- ``calc_matrix_camera`` gives ``P``, the camera-space → clip-space projection. The raster →
  camera matrix the core takes is :func:`sync.camera_math.raster_to_camera`'s composition of
  ``inverse(P)`` with the raster → NDC map, so the core's kernel computes the same image-plane
  point Blender's own renderer would.
- ``matrix_world.normalized()`` gives the camera's rotation and translation in world space, with
  its scale divided out.

The core adds the integrator's ``jitter`` socket (a fraction of the fitted image side, SPEC §7)
itself, so this module passes no jitter; it passes the fitted side as ``fit``.

The spiral frame of SPEC §1 is the core's too: it is computed from the integrator's
``spiral_frame``/``spiral_rotation`` sockets and the camera. ``spiral_frame == "object"`` needs
the object's rotation, which is the one thing the add-on must hand over, so
:func:`sync_camera` calls ``set_spiral_object`` with it.

The pure math lives in :mod:`sync.camera_math`, which has no ``bpy``; this module needs it.
"""

from __future__ import annotations

import numpy as np

from . import camera_math
from .decimal import decimal_vector

# The integrator socket value that makes the core read the object's rotation (SPEC §1).
SPIRAL_FRAME_OBJECT = "object"

# Blender's ``Camera.type`` identifiers this sync supports (Blender v5.2.2, ``DNA_camera_types.h``).
CAMERA_TYPE_PERSPECTIVE = "PERSP"
CAMERA_TYPE_ORTHOGRAPHIC = "ORTHO"
# Blender's ``RegionView3D.view_perspective`` identifier of a camera view.
VIEW_PERSPECTIVE_CAMERA = "CAMERA"


def _evaluated_camera(depsgraph):
    """The scene camera of the frame ``depsgraph`` holds, as evaluated by it.

    Args:
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.

    Returns:
        The evaluated camera ``Object``.

    Raises:
        ValueError: if the scene has no camera.
    """
    camera_object = depsgraph.scene.camera
    if camera_object is None:
        raise ValueError("Painterly: the scene has no camera; add one before rendering")
    return camera_object.evaluated_get(depsgraph)


def _camera_matrices(camera_object, depsgraph, render, width: int, height: int):
    """Blender's two camera matrices, as the float64 C-contiguous arrays the core takes.

    Args:
        camera_object: the evaluated camera ``Object``.
        depsgraph: Blender's evaluated dependency graph, which ``calc_matrix_camera`` reads.
        render: ``scene.render``, for the pixel aspect ratios.
        width: the image width in pixels.
        height: the image height in pixels.

    Returns:
        ``(raster_to_camera, camera_to_world)``: the (4, 4) raster → camera matrix of
        :func:`sync.camera_math.raster_to_camera`, and the (4, 4) world transform of the camera
        with its scale divided out. Both are C-contiguous float64: ``set_camera_*`` accepts no
        other layout or dtype (``_painterly.pyi``).
    """
    projection = np.array(
        camera_object.calc_matrix_camera(
            depsgraph,
            x=width,
            y=height,
            scale_x=render.pixel_aspect_x,
            scale_y=render.pixel_aspect_y,
        ),
        dtype=np.float64,
    )
    # Blender hands matrices out in Fortran order, and the binding requires C order.
    camera_to_world = np.ascontiguousarray(
        np.array(camera_object.matrix_world.normalized(), dtype=np.float64)
    )
    return camera_math.raster_to_camera(projection, width, height), camera_to_world


def smallpaint_camera_matrix(camera_object) -> np.ndarray:
    """The camera object's world matrix as the core's smallpaint camera takes it (SPEC §7).

    Blender ignores a camera object's scale, so the rotation is the matrix's 3x3 part with each of
    its three columns divided by that column's length. The columns are normalised here in float64
    rather than with ``Matrix.normalized()``, which works in float32: a unit column's length is
    exactly 1.0 (for example the identity's columns), and dividing by 1.0 leaves it unchanged. A
    scaled column is divided by its scale, so a camera scaled by (2, 2, 2) or (1, 3, 0.5) passes
    the rotation of the unscaled camera. The translation is read through
    :func:`sync.decimal.decimal_vector`, so a location typed as 1.45 reaches the core as the double
    1.45 and not as the float32 nearest to it (V1X-EXACT-01).

    Args:
        camera_object: the evaluated camera ``Object`` (``matrix_world``).

    Returns:
        The (4, 4) C-contiguous float64 matrix with the row-major 3x4 affine in its first three
        rows; the core reads the rotation and the translation of that affine.

    Raises:
        ValueError: if a scale component is zero, so its column has no direction.
    """
    matrix = camera_object.matrix_world
    camera_to_world = np.eye(4, dtype=np.float64)
    for row in range(3):
        for col in range(3):
            camera_to_world[row, col] = float(matrix[row][col])
    for col in range(3):
        length = float(np.linalg.norm(camera_to_world[:3, col]))
        if length == 0.0:
            raise ValueError(
                "Painterly: the camera object has a zero scale, so its rotation is undefined; "
                "set a non-zero Scale in the object's transform"
            )
        camera_to_world[:3, col] /= length
    camera_to_world[:3, 3] = decimal_vector(matrix.translation)
    return np.ascontiguousarray(camera_to_world)


def spiral_object_rotation(settings) -> np.ndarray:
    """The rotation ``R_obj`` of the spiral object (SPEC §1).

    Args:
        settings: ``scene.painterly``, the add-on's render settings.

    Returns:
        The (3, 3) C-contiguous float64 rotation of ``settings.spiral_object``'s world matrix,
        orthonormalised the way Blender does it: from the matrix's quaternion, so a scaled object
        still gives a rotation. The core never orthonormalises it (``scene.h``).

    Raises:
        ValueError: if no spiral object is set, which is a render that cannot be made correct.
    """
    spiral_object = settings.spiral_object
    if spiral_object is None:
        raise ValueError(
            "Painterly: spiral_frame is 'object' but no spiral object is set; "
            "choose an object in the Spiral Object field"
        )
    # mathutils' to_matrix() hands the 3x3 out in Fortran order; the binding requires C order.
    return np.ascontiguousarray(
        np.array(spiral_object.matrix_world.to_quaternion().to_matrix(), dtype=np.float64)
    )


def sync_camera(scene_core, depsgraph, settings, width: int, height: int) -> None:
    """Set the core scene's camera, and the spiral object's rotation when it is needed.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.
        settings: ``scene.painterly``, the add-on's render settings.
        width: the image width in pixels.
        height: the image height in pixels.

    Raises:
        NotImplementedError: for a panoramic camera, which the core has no camera type for.
        ValueError: if the scene has no camera, or ``spiral_frame`` is ``"object"`` with no
            spiral object set.
    """
    render = depsgraph.scene.render
    camera_object = _evaluated_camera(depsgraph)
    if camera_object.data.painterly.smallpaint_camera:
        # V1X-EXACT-05 (SPEC §7): the smallpaint camera ignores the lens, sensor, shift and clip,
        # and its rays follow the camera object. Its camcr() needs a square image.
        if width != height:
            raise ValueError(
                f"Painterly: the smallpaint camera needs a square image, but the render is "
                f"{width}x{height} px: set Resolution X and Y to the same value in Output "
                "Properties, or turn off Smallpaint Camera in the camera's data properties"
            )
        scene_core.set_camera_smallpaint(width, height, smallpaint_camera_matrix(camera_object))
        _sync_spiral_object(scene_core, settings)
        return

    raster_to_camera, camera_to_world = _camera_matrices(
        camera_object, depsgraph, render, width, height
    )
    fit = camera_math.camera_fit(
        camera_object.data.sensor_fit,
        width,
        height,
        render.pixel_aspect_x,
        render.pixel_aspect_y,
    )

    # SPEC §7 (R8): the camera's clip, as Blender's Camera.clip_start and clip_end.
    clip = (camera_object.data.clip_start, camera_object.data.clip_end)
    camera_type = camera_object.data.type
    if camera_type == CAMERA_TYPE_PERSPECTIVE:
        scene_core.set_camera_perspective(
            width, height, raster_to_camera, camera_to_world, fit=fit, clip=clip
        )
    elif camera_type == CAMERA_TYPE_ORTHOGRAPHIC:
        scene_core.set_camera_orthographic(
            width, height, raster_to_camera, camera_to_world, fit=fit, clip=clip
        )
    elif camera_type == "PANO":
        raise NotImplementedError(
            "Painterly: panoramic cameras are not supported; the core has perspective and "
            "orthographic cameras only (SPEC §7)"
        )
    else:
        raise NotImplementedError(
            f"Painterly: camera type {camera_type!r} is not supported; the core has perspective "
            "and orthographic cameras only (SPEC §7)"
        )

    _sync_spiral_object(scene_core, settings)


def _sync_spiral_object(scene_core, settings) -> None:
    """Hand the core the spiral object's rotation when ``spiral_frame`` is ``"object"``.

    SPEC §1: the core computes the spiral frame from the integrator sockets and the camera; the
    object's rotation is the one input it cannot see.

    Raises:
        ValueError: if ``spiral_frame`` is ``"object"`` with no spiral object set.
    """
    if settings.spiral_frame == SPIRAL_FRAME_OBJECT:
        scene_core.set_spiral_object(spiral_object_rotation(settings))


def view_clip(space_data, scene, region_data) -> tuple[tuple[float, float], bool]:
    """The clip (clip_start, clip_end) of a 3D viewport region, and whether it is camera view.

    Blender draws a camera view with the camera's clip and any other view with the View3D's clip
    (Cycles reads them in ``blender/camera.cpp:920-1000``). In camera view the camera is the
    View3D's own camera, or the scene camera when the view has none.

    Args:
        space_data: the ``SpaceView3D`` of the region (``clip_start``, ``clip_end``, ``camera``).
        scene: the ``Scene`` the region shows (``camera``).
        region_data: the region's ``RegionView3D`` (``view_perspective``).

    Returns:
        ``((clip_start, clip_end), camera_view)``.

    Raises:
        ValueError: in camera view with no camera to take the clip from.
    """
    if region_data.view_perspective == VIEW_PERSPECTIVE_CAMERA:
        camera_object = getattr(space_data, "camera", None) or scene.camera
        if camera_object is None:
            raise ValueError("Painterly: the view is a camera view but the scene has no camera")
        return (camera_object.data.clip_start, camera_object.data.clip_end), True
    return (space_data.clip_start, space_data.clip_end), False


def sync_view_camera(scene_core, settings, width: int, height: int, region_data) -> None:
    """Set the core scene's camera from a 3D viewport region (V1X-VIEWPORT).

    The camera is the one Blender draws the region with (:func:`camera_math.view_camera`), so it
    needs no scene camera; in camera view the region's window matrix holds the camera's frame.
    The clip comes from ``region_data.clip`` (SPEC §7, R8; :func:`view_clip`), and
    ``region_data.camera_view`` says whether the region is a camera view.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        settings: ``scene.painterly``, the add-on's render settings.
        width: the region width in pixels.
        height: the region height in pixels.
        region_data: the region's ``RegionView3D`` (``window_matrix``, ``view_matrix``), or any
            object with those two (4, 4) matrices, ``clip`` (clip_start, clip_end) and
            ``camera_view``.

    Raises:
        ValueError: for a projection that is neither perspective nor orthographic, a clip that
            the core refuses, or ``spiral_frame`` ``"object"`` with no spiral object set.
    """
    clip_start, clip_end = region_data.clip
    kind, raster, camera_to_world, fit, clip = camera_math.view_camera(
        np.array(region_data.window_matrix, dtype=np.float64),
        np.array(region_data.view_matrix, dtype=np.float64),
        width,
        height,
        clip_start,
        clip_end,
        camera_view=region_data.camera_view,
    )
    if kind == camera_math.KIND_PERSPECTIVE:
        scene_core.set_camera_perspective(
            width, height, raster, camera_to_world, fit=fit, clip=clip
        )
    else:
        scene_core.set_camera_orthographic(
            width, height, raster, camera_to_world, fit=fit, clip=clip
        )
    _sync_spiral_object(scene_core, settings)
