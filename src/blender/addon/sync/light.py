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
- **Sun** lights are ``add_sun`` directions, with no object id. In ``blender`` units a sun's power
  is converted to radiance with Cycles' sun conversion (:func:`sun_radiance_factor`).

In ``blender`` units (SPEC §6) each light's power is first turned into Cycles' radiance for its type
(:func:`radiance_factor`). A light whose conversion divides by zero is skipped with one warning.

Point, spot and area lights take the object ids that :mod:`sync.geometry` left off, so a light's id
never repeats a geometry id (``len(stats.object_ids)``, the counter of T5.2).
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

import numpy as np

from ..properties import UNITS_BLENDER, UNITS_SMALLPAINT, effective_units
from .decimal import decimal_value, decimal_vector
from .geometry import SyncStats, _visible, object_key
from .material import NO_WEIGHT, WarnOnce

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

# The factor 1 / π of Cycles' radiance from a light's invarea (``scene/light.cpp:145``,
# ``area.h:313``, ``M_1_PI_F``). π is the circle constant, a mathematical definition.
ONE_OVER_PI = 1.0 / math.pi

# The area of a unit-radius-scaled sphere is 4π r² (a mathematical definition), in Cycles' order
# ``4.0f * M_PI_F * sqr(radius)`` (``scene/light.cpp:134``).
SPHERE_AREA_COEFFICIENT = 4.0

# The area of an ellipse relative to its bounding rectangle is π/4 (a mathematical definition),
# which Cycles applies to a disk or ellipse area light (``scene/light.cpp:225``, ``M_PI_4_F``).
ELLIPSE_AREA_FRACTION = math.pi / 4.0


def _invarea(area: float, normalize: bool) -> float | None:
    """Cycles' ``invarea``: ``1 / area`` for a normalized light, else 1 (``scene/light.cpp:142``).

    Args:
        area: the light's measure (sphere area or emitting area).
        normalize: Blender's ``Light.normalize``, which Cycles reads as ``set_normalize``
            (``blender/light.cpp:62``).

    Returns:
        The factor, or None when a normalized light's area is 0, which skips the light (SPEC §6).
        Cycles itself substitutes a finite value there (``scene/light.cpp:135``, ``:238``).
    """
    if not normalize:
        return 1.0
    if area == 0.0:
        return None
    return 1.0 / area


def point_radiance_factor(radius: float, normalize: bool) -> float | None:
    """The radiance factor of a point or spot light: its power over the sphere's area.

    Cycles gives a sphere light the area ``4π r²`` (``PointLight::area``,
    ``scene/light.cpp:133-135``) and the evaluation factor ``invarea / π``
    (``scene/light.cpp:142-145``).
    The radiance of the light is its strength (``colour · energy · 2^exposure``,
    ``blender/light.cpp:58``) times that factor, so a normalized sphere of power P and colour c has
    radiance ``P · c / (4π² r²)``. A spot is a ``PointLight`` in Cycles (``scene/light.h:109``) and
    takes the same factor. Its cone attenuation (``kernel/light/spot.h``) is not part of the
    conversion, because SPEC §6 gives a spot the sphere's power.

    Args:
        radius: the sphere's radius in metres, Blender's ``shadow_soft_size`` (Cycles reads it as
            ``b_light.radius``, ``blender/light.cpp:23``; the UI calls it Radius,
            ``blender/addon/ui.py:1637``).
        normalize: Blender's ``Light.normalize``.

    Returns:
        The factor in 1 / (sr · m²) units, or None when the normalized radius is 0.
    """
    invarea = _invarea(SPHERE_AREA_COEFFICIENT * math.pi * radius * radius, normalize)
    return None if invarea is None else invarea * ONE_OVER_PI


def area_radiance_factor(
    shape: str, size: float, size_y: float, matrix: np.ndarray, normalize: bool
) -> float | None:
    """The radiance factor of an area light: its power over the emitting area.

    Cycles' ``AreaLight::area`` (``scene/light.cpp:218-226``) is the length of each transformed axis
    times its size, times π/4 for a disk or ellipse, with the axes taken from the object's transform
    unnormalized. The sizes are ``size`` and ``size`` for a square or disk, ``size`` and ``size_y``
    otherwise (``blender/light.cpp:26-36``). The factor is ``invarea / π``
    (``kernel/light/area.h:313``).

    Args:
        shape: ``AreaLight.shape``.
        size: ``AreaLight.size`` in metres.
        size_y: ``AreaLight.size_y`` in metres.
        matrix: the light object's world matrix (4×4, float64).
        normalize: Blender's ``Light.normalize``.

    Returns:
        The factor in 1 / (sr · m²) units, or None when the normalized area is 0.
    """
    size_v = size if shape in (SHAPE_SQUARE, SHAPE_DISK) else size_y
    area = (
        float(np.linalg.norm(matrix[:3, 0]))
        * abs(size)
        * float(np.linalg.norm(matrix[:3, 1]))
        * abs(size_v)
    )
    if shape in (SHAPE_DISK, SHAPE_ELLIPSE):
        area *= ELLIPSE_AREA_FRACTION
    invarea = _invarea(area, normalize)
    return None if invarea is None else invarea * ONE_OVER_PI


def sun_radiance_factor(angle: float, normalize: bool) -> float | None:
    """The radiance factor of a sun: 1 / (π sin²(angle / 2)), Cycles' sun conversion.

    Derivation. Painterly's sun is a uniform cone of radiance L and half angle θ = angle / 2 (SPEC
    §6). The irradiance it delivers on a surface facing it (normal incidence) is the integral of
    L cos α over the cone, with solid-angle element sin α dα dφ:

        E = ∫₀^{2π} ∫₀^θ L cos α sin α dα dφ = L · π · sin²θ

    So a sun of radiance L = E / (π sin²θ) delivers Blender's irradiance E at normal incidence,
    which is the conversion this function applies. Cycles uses the same factor: its sun's area is
    ``π sin²(angle / 2)`` (``scene/light.cpp:295-297``, with the half angle at ``:304``), and its
    evaluation factor is ``1 / area`` for a normalized light (``scene/light.cpp:316``).

    Args:
        angle: the sun's angular diameter in radians, Blender's ``Light.angle``. Its half is θ.
        normalize: Blender's ``Light.normalize``. When it is off the factor is 1, as in Cycles
            (``scene/light.cpp:316``).

    Returns:
        The factor in 1 / sr units, or None when a normalized sun's ``angle`` is 0 (its area is 0).
    """
    sun_area = math.pi * math.sin(angle * HALF) ** 2
    return _invarea(sun_area, normalize)


def radiance_factor(light, matrix: np.ndarray) -> float | None:
    """The factor that turns a light's strength into Cycles' radiance for its type (SPEC §6).

    Args:
        light: a ``bpy.types.Light`` of a type :func:`sync_lights` syncs.
        matrix: the light object's world matrix (4×4, float64), for an area light's axes.

    Returns:
        The factor, or None when the conversion divides by zero (the light is then skipped).

    Raises:
        NotImplementedError: for a light type the sync has no conversion for.
    """
    if light.type in (LIGHT_POINT, LIGHT_SPOT):
        return point_radiance_factor(float(light.shadow_soft_size), bool(light.normalize))
    if light.type == LIGHT_AREA:
        return area_radiance_factor(
            light.shape, float(light.size), float(light.size_y), matrix, bool(light.normalize)
        )
    if light.type == LIGHT_SUN:
        return sun_radiance_factor(float(light.angle), bool(light.normalize))
    raise NotImplementedError(f"Painterly: the light type {light.type!r} is not supported")


def light_emission(
    light, emission_scale: float, radiance: float = 1.0
) -> tuple[float, float, float]:
    """The emission of a light, ``color · energy · 2^exposure · emission_scale`` (SPEC §6).

    The colour is Blender's ``color``, multiplied channel by channel by ``temperature_color`` when
    ``use_temperature`` is set; the power is ``energy`` (a sun's ``strength``) times ``2^exposure``.
    This is Cycles' own sync (``intern/cycles/blender/light.cpp:50-58``), and it applies to every
    light type, the sun included. In ``blender`` units the result is then multiplied by the type's
    radiance factor (:func:`radiance_factor`).

    Args:
        light: a ``bpy.types.Light``; its ``energy`` is in watts.
        emission_scale: the scene's ``emission_scale`` knob (1.0 keeps smallpaint's units).
        radiance: the radiance factor of the light's type (:func:`radiance_factor`). The default 1.0
            is the identity, which keeps smallpaint's units.

    Returns:
        The RGB emission, in smallpaint emission units (smallpaint) or radiance (blender).
    """
    colour = [float(channel) for channel in light.color]
    if light.use_temperature:
        colour = [
            channel * float(temperature)
            for channel, temperature in zip(colour, light.temperature_color, strict=True)
        ]
    strength = float(light.energy) * 2.0 ** float(light.exposure) * emission_scale
    return tuple(channel * strength * radiance for channel in colour)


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
    emission: tuple[float, float, float],
) -> None:
    """Add the ghost sphere of a point or spot light.

    Args:
        scene_core: the core scene.
        light: the ``bpy.types.Light``, for its radius and ``painterly.ghost``.
        matrix: the instance's world matrix (float64, 4×4).
        settings: ``scene.painterly``; its ``ghost_lights`` is read.
        object_id: the core object id of the sphere.
        spot: ``(axis, cos_half_angle, blend)`` for a spot, or ``None`` for a point light.
        emission: the sphere's emission, from :func:`light_emission`.
    """
    # Under smallpaint units the lamp is read as typed (SPEC §6, decimal_value): its centre and
    # radius are the doubles of the decimals that name their float32s. Blender units keep the
    # float32 reading, so no Blender-units golden moves.
    if effective_units(settings) == UNITS_SMALLPAINT:
        centre = decimal_vector(matrix[:3, 3])
        radius = decimal_value(light.shadow_soft_size)
    else:
        centre = tuple(float(channel) for channel in matrix[:3, 3])
        radius = float(light.shadow_soft_size)
    material = _emitter_material(scene_core, emission)
    ghost = bool(settings.ghost_lights and light.painterly.ghost)
    scene_core.add_sphere(
        centre,
        radius,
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


def _add_area_light(
    scene_core: Scene,
    light,
    matrix: np.ndarray,
    settings,
    object_id: int,
    emission: tuple[float, float, float],
) -> int:
    """Add the emissive polygon of an area light at its world matrix.

    Args:
        emission: the polygon's emission, from :func:`light_emission`.

    Returns:
        The number of triangles added, for the stats.
    """
    vertices, triangles = area_light_mesh(
        light.shape, float(light.size), float(light.size_y), settings.area_light_segments
    )
    material = _emitter_material(scene_core, emission)
    tri_material = np.full(len(triangles), material, dtype=np.int32)
    mesh = scene_core.add_mesh(vertices, triangles, tri_material)
    scene_core.add_object(mesh, np.ascontiguousarray(matrix, dtype=np.float32), object_id=object_id)
    return len(triangles)


def _emission(light, settings, matrix: np.ndarray, warn) -> tuple[float, float, float] | None:
    """The emission of a light in the scene's units, or None when the light is skipped.

    In ``smallpaint`` units this is :func:`light_emission` as it was. In ``blender`` units the
    light's
    radiance factor is applied after the colour, temperature and exposure terms (SPEC §6); a factor
    that divides by zero skips the light, with one warning.

    Args:
        light: the ``bpy.types.Light``.
        settings: ``scene.painterly``; reads ``units`` and ``emission_scale``.
        matrix: the instance's world matrix (float64, 4×4).
        warn: where the skip's warning goes (a :class:`WarnOnce`).
    """
    if settings.units != UNITS_BLENDER:
        return light_emission(light, settings.emission_scale)
    factor = radiance_factor(light, matrix)
    if factor is None:
        warn(
            f"Painterly: the light {light.name!r} has no radius, area or angle to spread its power "
            f"over, so it is skipped"
        )
        return None
    return light_emission(light, settings.emission_scale, factor)


def sync_lights(scene_core: Scene, depsgraph, settings, stats: SyncStats) -> None:
    """Add the visible lights of ``depsgraph`` to ``scene_core``, and record them in ``stats``.

    Point, spot and area lights take the next object id, ``len(stats.object_ids)``, and are
    recorded under their :func:`sync.geometry.object_key`; a sun has no id. The counts and wall
    time go to ``stats`` too: a point, spot or area light is one object, and an area light is one
    mesh of its triangles, so ``stats.objects`` still equals ``len(stats.object_ids)``.

    Args:
        scene_core: the ``_painterly.Scene`` being built.
        depsgraph: Blender's evaluated dependency graph of the frame being rendered.
        settings: ``scene.painterly``; reads ``units``, ``emission_scale``, ``ghost_lights`` and
            ``area_light_segments``.
        stats: the :class:`SyncStats` of the sync. Its ``object_ids`` give the next id.

    Returns:
        None.

    Raises:
        ValueError: if a light's object key was already synced.
        NotImplementedError: for a light type the core has no equivalent for.
    """
    start = time.perf_counter()
    warn = WarnOnce()
    for inst in depsgraph.object_instances:
        obj = inst.object
        if obj.type != TYPE_LIGHT or not _visible(inst, depsgraph):
            continue
        light = obj.data
        # Copied while the entry is valid, as sync.geometry does.
        matrix = np.array(inst.matrix_world, dtype=np.float64)

        if light.type == LIGHT_SUN:
            radiance = _emission(light, settings, matrix, warn)
            if radiance is not None:
                scene_core.add_sun(
                    direction=_column_z(matrix),
                    angle=float(light.angle),
                    radiance=radiance,
                )
            continue

        key = object_key(inst)
        if key in stats.object_ids:
            raise ValueError(f"Painterly: the object key {key!r} was synced twice")
        emission = _emission(light, settings, matrix, warn)
        if emission is None:
            continue
        object_id = len(stats.object_ids)
        if light.type == LIGHT_POINT:
            _add_ghost_sphere(scene_core, light, matrix, settings, object_id, None, emission)
        elif light.type == LIGHT_SPOT:
            _add_ghost_sphere(
                scene_core,
                light,
                matrix,
                settings,
                object_id,
                _spot_cone(light, matrix),
                emission,
            )
        elif light.type == LIGHT_AREA:
            triangles = _add_area_light(scene_core, light, matrix, settings, object_id, emission)
            stats.meshes += 1
            stats.triangles += triangles
        else:
            raise NotImplementedError(f"Painterly: the light type {light.type!r} is not supported")
        stats.object_ids[key] = object_id
        stats.objects += 1
    stats.seconds += time.perf_counter() - start
