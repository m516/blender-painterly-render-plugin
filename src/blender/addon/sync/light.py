# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's light instances → the core's ghost spheres, emissive quads and suns (T5.3, SPEC §6).

Iterates ``Depsgraph.object_instances`` as :mod:`sync.geometry` does, and syncs the ``LIGHT``
instances that are visible for the render:

- **Point** and **spot** lights are ghost spheres (SPEC §5): a sphere of radius
  ``shadow_soft_size`` with a diffuse lobe of weight 0 and the emission of :func:`light_emission`
  (``color · energy · 2^exposure · emission_scale``, with the temperature). A spot adds its cone.
  The sphere is a ghost unless the scene's ``ghost_lights`` or the light's own ``ghost`` is off.
- **Area** lights are emissive quads (or fans, for a disk or an ellipse). They are not ghosts.
  A quad emits from both faces, because the core adds emission on every hit and has no sidedness
  (``_painterly.pyi``).
- **Sun** lights are ``add_sun`` directions, with no object id.

Point, spot and area lights take the object ids that :mod:`sync.geometry` left off, so a light's id
never repeats a geometry id (``len(stats.object_ids)``, the counter of T5.2).
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

import numpy as np

from .geometry import SyncStats, _visible, object_key
from .material import NO_WEIGHT

if TYPE_CHECKING:
    from _painterly import Scene

# Blender's ``Object.type`` of a light instance.
TYPE_LIGHT = "LIGHT"

# Blender's ``Light.type`` identifiers (Blender v5.2.2, ``DNA_light_types.h``).
LIGHT_POINT = "POINT"
LIGHT_SUN = "SUN"
LIGHT_SPOT = "SPOT"
LIGHT_AREA = "AREA"

# Blender's ``AreaLight.shape`` identifiers.
SHAPE_SQUARE = "SQUARE"
SHAPE_RECTANGLE = "RECTANGLE"
SHAPE_DISK = "DISK"
SHAPE_ELLIPSE = "ELLIPSE"

# Half of a size. A shape centred on its origin reaches half its size each way (mathematical
# definition), and a spot's cone of ``spot_size`` is ``spot_size / 2`` from its axis (the cone's
# half angle, also a definition).
HALF = 0.5

# The fewest sides a polygon can have; a disk with fewer than this is not a polygon.
MIN_AREA_LIGHT_SEGMENTS = 3

# The material every emitter has: a diffuse lobe of weight 0, so it reflects nothing and only emits.
EMITTER_LOBE = "diffuse"


def light_emission(light, emission_scale: float) -> tuple[float, float, float]:
    """The emission of a light, ``color · energy · 2^exposure · emission_scale`` (SPEC §6).

    The colour is Blender's ``color``, multiplied channel by channel by ``temperature_color`` when
    ``use_temperature`` is set; the power is ``energy`` (a sun's ``strength``) times ``2^exposure``.
    This is Cycles' own sync (``intern/cycles/blender/light.cpp:50-58``), and it applies to every
    light type, the sun included.

    Args:
        light: a ``bpy.types.Light``; its ``energy`` is in watts.
        emission_scale: the scene's ``emission_scale`` knob (1.0 keeps smallpaint's units).

    Returns:
        The RGB emission, in smallpaint emission units.
    """
    colour = [float(channel) for channel in light.color]
    if light.use_temperature:
        colour = [
            channel * float(temperature)
            for channel, temperature in zip(colour, light.temperature_color, strict=True)
        ]
    strength = float(light.energy) * 2.0 ** float(light.exposure) * emission_scale
    return tuple(channel * strength for channel in colour)


def _column_z(matrix: np.ndarray) -> tuple[float, float, float]:
    """The +Z axis of a 4×4 world matrix (its third column, not normalized)."""
    return tuple(float(channel) for channel in matrix[:3, 2])


def _emitter_material(scene_core: Scene, emission: tuple[float, float, float]) -> int:
    """Add the material of one emitter: a diffuse lobe of weight 0 with ``emission``."""
    return scene_core.add_material(lobes=[(EMITTER_LOBE, NO_WEIGHT, 0.0)], emission=emission)


def _add_ghost_sphere(
    scene_core: Scene,
    light,
    matrix: np.ndarray,
    settings,
    object_id: int,
    spot: tuple[tuple[float, float, float], float, float] | None,
) -> None:
    """Add the ghost sphere of a point or spot light.

    Args:
        scene_core: the core scene.
        light: the ``bpy.types.Light``, for its radius, colour and ``painterly.ghost``.
        matrix: the instance's world matrix (float64, 4×4).
        settings: ``scene.painterly``; its ``ghost_lights`` and ``emission_scale`` are read.
        object_id: the core object id of the sphere.
        spot: ``(axis, cos_half_angle, blend)`` for a spot, or ``None`` for a point light.
    """
    centre = tuple(float(channel) for channel in matrix[:3, 3])
    emission = light_emission(light, settings.emission_scale)
    material = _emitter_material(scene_core, emission)
    ghost = bool(settings.ghost_lights and light.painterly.ghost)
    scene_core.add_sphere(
        centre,
        float(light.shadow_soft_size),
        material,
        intersection="ghost" if ghost else "exact",
        object_id=object_id,
        spot=spot,
    )


def _spot_cone(light, matrix: np.ndarray) -> tuple[tuple[float, float, float], float, float]:
    """A spot's cone: its axis, cos of the half angle, and its blend.

    The axis is −Z of the world matrix, normalized here because the core takes a unit vector
    (``_painterly.pyi``). Blender's ``spot_size`` is the full cone angle in radians.
    """
    axis = -matrix[:3, 2]
    axis = axis / np.linalg.norm(axis)
    return (
        tuple(float(channel) for channel in axis),
        math.cos(float(light.spot_size) * HALF),
        float(light.spot_blend),
    )


def area_light_mesh(
    shape: str, size: float, size_y: float, segments: int
) -> tuple[np.ndarray, np.ndarray]:
    """The emissive polygon of an area light, in its own space (the XY plane, normal +Z).

    A square or rectangle is two triangles. A disk or ellipse is a fan of ``segments`` triangles
    around its centre, so it has ``segments + 1`` vertices.

    Args:
        shape: ``AreaLight.shape``.
        size: ``AreaLight.size`` in metres; the width, or the diameter of a disk.
        size_y: ``AreaLight.size_y`` in metres; the height of a rectangle or ellipse.
        segments: the number of sides of a disk or ellipse (the ``area_light_segments`` knob).

    Returns:
        ``(vertices, triangles)``: the (V, 3) float32 vertices and the (T, 3) uint32 indices.

    Raises:
        ValueError: if ``segments`` is below :data:`MIN_AREA_LIGHT_SEGMENTS`.
        NotImplementedError: for a shape the core has no equivalent for.
    """
    if shape in (SHAPE_SQUARE, SHAPE_RECTANGLE):
        half_x = HALF * size
        half_y = HALF * (size if shape == SHAPE_SQUARE else size_y)
        vertices = np.array(
            [
                [-half_x, -half_y, 0.0],
                [half_x, -half_y, 0.0],
                [half_x, half_y, 0.0],
                [-half_x, half_y, 0.0],
            ],
            dtype=np.float32,
        )
        triangles = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)
        return vertices, triangles
    if shape in (SHAPE_DISK, SHAPE_ELLIPSE):
        if segments < MIN_AREA_LIGHT_SEGMENTS:
            raise ValueError(
                f"Painterly: a disk or ellipse area light needs at least "
                f"{MIN_AREA_LIGHT_SEGMENTS} segments, not {segments}"
            )
        half_x = HALF * size
        half_y = half_x if shape == SHAPE_DISK else HALF * size_y
        # The rim of the polygon: ``segments`` points at equal angles, a full turn being 2π.
        angles = np.arange(segments, dtype=np.float64) * (math.tau / segments)
        rim = np.stack(
            [half_x * np.cos(angles), half_y * np.sin(angles), np.zeros(segments)], axis=1
        )
        vertices = np.vstack([np.zeros((1, 3)), rim]).astype(np.float32)
        index = np.arange(segments, dtype=np.uint32)
        triangles = np.stack(
            [
                np.zeros(segments, dtype=np.uint32),
                index + 1,
                (index + 1) % segments + 1,
            ],
            axis=1,
        )
        return vertices, triangles
    raise NotImplementedError(f"Painterly: the area light shape {shape!r} is not supported")


def _add_area_light(scene_core: Scene, light, matrix: np.ndarray, settings, object_id: int) -> int:
    """Add the emissive polygon of an area light at its world matrix.

    Returns:
        The number of triangles added, for the stats.
    """
    vertices, triangles = area_light_mesh(
        light.shape, float(light.size), float(light.size_y), settings.area_light_segments
    )
    material = _emitter_material(scene_core, light_emission(light, settings.emission_scale))
    tri_material = np.full(len(triangles), material, dtype=np.int32)
    mesh = scene_core.add_mesh(vertices, triangles, tri_material)
    scene_core.add_object(mesh, np.ascontiguousarray(matrix, dtype=np.float32), object_id=object_id)
    return len(triangles)


def sync_lights(scene_core: Scene, depsgraph, settings, stats: SyncStats) -> None:
    """Add the visible lights of ``depsgraph`` to ``scene_core``, and record them in ``stats``.

    Point, spot and area lights take the next object id, ``len(stats.object_ids)``, and are
    recorded under their :func:`sync.geometry.object_key`; a sun has no id. The counts and wall
    time go to ``stats`` too: a point, spot or area light is one object, and an area light is one
    mesh of its triangles, so ``stats.objects`` still equals ``len(stats.object_ids)``.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.
        settings: ``scene.painterly``; reads ``emission_scale``, ``ghost_lights`` and
            ``area_light_segments``.
        stats: the :class:`SyncStats` of the sync. Its ``object_ids`` give the next id.

    Returns:
        None.

    Raises:
        ValueError: if a light's object key was already synced.
        NotImplementedError: for a light type the core has no equivalent for.
    """
    start = time.perf_counter()
    for inst in depsgraph.object_instances:
        obj = inst.object
        if obj.type != TYPE_LIGHT or not _visible(inst, depsgraph):
            continue
        light = obj.data
        # Copied while the entry is valid, as sync.geometry does.
        matrix = np.array(inst.matrix_world, dtype=np.float64)

        if light.type == LIGHT_SUN:
            scene_core.add_sun(
                direction=_column_z(matrix),
                angle=float(light.angle),
                radiance=light_emission(light, settings.emission_scale),
            )
            continue

        key = object_key(inst)
        if key in stats.object_ids:
            raise ValueError(f"Painterly: the object key {key!r} was synced twice")
        object_id = len(stats.object_ids)
        if light.type == LIGHT_POINT:
            _add_ghost_sphere(scene_core, light, matrix, settings, object_id, spot=None)
        elif light.type == LIGHT_SPOT:
            _add_ghost_sphere(
                scene_core, light, matrix, settings, object_id, spot=_spot_cone(light, matrix)
            )
        elif light.type == LIGHT_AREA:
            triangles = _add_area_light(scene_core, light, matrix, settings, object_id)
            stats.meshes += 1
            stats.triangles += triangles
        else:
            raise NotImplementedError(f"Painterly: the light type {light.type!r} is not supported")
        stats.object_ids[key] = object_id
        stats.objects += 1
    stats.seconds += time.perf_counter() - start
