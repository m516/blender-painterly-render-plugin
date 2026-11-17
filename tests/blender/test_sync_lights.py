"""The Blender-scene light sync (T5.3, SPEC §6): exposure, temperature, the ghost gate, the shapes.

These tests need ``bpy`` (``make env-blender``): the lights they check are Blender's own datablocks,
built here with the bpy API, and the temperature factor is read from Blender's
``temperature_color``.
The core is a recording stand-in (``_painterly.Scene`` has no getters), so each test reads what the
sync asked the core for.

The expected emissions are literals with their provenance in a comment. The one tolerance is for
the polygon's vertices, which are float64 values rounded once to float32, and its bound is derived
where it is used.
"""

from __future__ import annotations

import math
from types import ModuleType, SimpleNamespace

import bpy
import numpy as np
import pytest
from painterly.sync import light as light_sync
from painterly.sync.geometry import SyncStats

# The settings the lights read, as plain values. The emission scale is 2, a power of two, so every
# literal below is exact. The units are smallpaint's: these literals are smallpaint's mapping, which
# the blender-units conversion (tests/blender/test_units.py) does not change.
SETTINGS = SimpleNamespace(
    emission_scale=2.0,
    ghost_lights=True,
    area_light_segments=8,
    units="smallpaint",
    reference_scene=False,
)

# A light of colour (1.0, 0.5, 0.25) and power 120 W, with exposure 0 and no temperature, has the
# emission (1.0, 0.5, 0.25) · 120 · 2^0 · 2.0 = (240.0, 120.0, 60.0).
COLOUR = (1.0, 0.5, 0.25)
ENERGY = 120.0
BASE_EMISSION = (240.0, 120.0, 60.0)

# Blender's Light.type identifiers of the four kinds the sync emits (DNA_light_types.h).
LIGHT_KINDS = ("POINT", "SPOT", "AREA", "SUN")

# IEEE binary32 with round to nearest: u = 2^-24, a definition of the format (CLAUDE.md rule 2's
# float32 round-off). A float64 value rounded once to float32 is within u times its magnitude.
FLOAT32_UNIT_ROUNDOFF = 2.0**-24

# The vertices of a unit disk at 45° steps, from cos 45° = sin 45° = √½ and the four axis points.
SQRT_HALF = math.sqrt(0.5)
UNIT_DISK_EIGHT = np.array(
    [
        (1.0, 0.0),
        (SQRT_HALF, SQRT_HALF),
        (0.0, 1.0),
        (-SQRT_HALF, SQRT_HALF),
        (-1.0, 0.0),
        (-SQRT_HALF, -SQRT_HALF),
        (0.0, -1.0),
        (SQRT_HALF, -SQRT_HALF),
    ]
)


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records the calls the light sync makes."""

    def __init__(self) -> None:
        self.materials: list[dict[str, object]] = []
        self.spheres: list[dict[str, object]] = []
        self.meshes: list[dict[str, object]] = []
        self.objects: list[dict[str, object]] = []
        self.suns: list[dict[str, object]] = []

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.materials.append({"lobes": list(lobes), "emission": emission})
        return len(self.materials) - 1

    def add_sphere(
        self, center, radius, material, intersection="ghost", object_id=-1, spot=None
    ) -> int:
        self.spheres.append(
            {
                "center": center,
                "radius": radius,
                "material": material,
                "intersection": intersection,
                "object_id": object_id,
                "spot": spot,
            }
        )
        return len(self.spheres) - 1

    def add_mesh(self, vertices, triangles, tri_material, corner_normals=None) -> int:
        self.meshes.append(
            {"vertices": vertices, "triangles": triangles, "tri_material": tri_material}
        )
        return len(self.meshes) - 1

    def add_object(
        self,
        mesh,
        object_to_world,
        object_id=-1,
        color=(0.0, 0.0, 0.0),
        alpha=0.0,
        pass_index=0,
        random_id=0,
    ) -> int:
        self.objects.append(
            {"mesh": mesh, "object_to_world": object_to_world, "object_id": object_id}
        )
        return object_id

    def add_sun(self, direction, angle, radiance) -> int:
        self.suns.append({"direction": direction, "angle": angle, "radiance": radiance})
        return len(self.suns) - 1


def _depsgraph():
    """The evaluated dependency graph of the window's scene, after any change to it."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


@pytest.fixture()
def light_scene(addon: ModuleType):
    """A fresh scene made the window's scene, with a camera; the datablocks made are removed after.

    Yields:
        A namespace with ``scene`` and ``new_object(name, data)``, which links a new object into the
        scene's collection.
    """
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("TQ6c lights")
    window.scene = scene
    names = ("objects", "meshes", "lights", "cameras", "materials", "worlds")
    before = {name: set(getattr(bpy.data, name)) for name in names}
    try:
        camera = bpy.data.objects.new("TQ6c camera", bpy.data.cameras.new("TQ6c camera"))
        scene.collection.objects.link(camera)
        scene.camera = camera

        def new_object(name: str, data) -> bpy.types.Object:
            obj = bpy.data.objects.new(name, data)
            scene.collection.objects.link(obj)
            return obj

        yield SimpleNamespace(scene=scene, new_object=new_object)
    finally:
        window.scene = previous
        bpy.data.scenes.remove(scene)
        for name in names:
            collection = getattr(bpy.data, name)
            for block in [b for b in collection if b not in before[name] and b.users == 0]:
                collection.remove(block)


def _light(fixture, name: str, kind: str, **values) -> bpy.types.Object:
    """A new light object of type ``kind``, with the given values set on its light datablock."""
    data = bpy.data.lights.new(name, kind)
    for attribute, value in values.items():
        setattr(data, attribute, value)
    return fixture.new_object(name, data)


def _sync_lights(settings=SETTINGS, stats: SyncStats | None = None):
    """Run :func:`sync.light.sync_lights` on the window's scene, from a fresh depsgraph."""
    scene_core = RecordingScene()
    stats = SyncStats() if stats is None else stats
    light_sync.sync_lights(scene_core, _depsgraph(), settings, stats)
    return scene_core, stats


def _emission(scene_core: RecordingScene) -> tuple[float, float, float]:
    """The emission of the one light a scene holds: a sun's radiance or an emitter's emission."""
    if scene_core.suns:
        (entry,) = scene_core.suns
        return entry["radiance"]
    (emitter,) = scene_core.materials
    return emitter["emission"]


# --- Exposure (A5) -------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", LIGHT_KINDS)
@pytest.mark.parametrize(
    ("exposure", "expected"),
    [
        # 2^1 = 2: one stop doubles the base emission, (480, 240, 120).
        pytest.param(1.0, (480.0, 240.0, 120.0), id="one-stop-up"),
        # 2^-2 = 1/4: two stops down, (60, 30, 15).
        pytest.param(-2.0, (60.0, 30.0, 15.0), id="two-stops-down"),
    ],
)
def test_exposure_scales_the_power_by_two_to_the_exposure(
    light_scene, addon: ModuleType, kind: str, exposure: float, expected
) -> None:
    """Every light type takes ``2^exposure`` into its emission, the sun included (SPEC §6)."""
    _light(light_scene, "TQ6c exposed", kind, color=COLOUR, energy=ENERGY, exposure=exposure)

    scene_core, _ = _sync_lights()

    assert _emission(scene_core) == expected


@pytest.mark.parametrize("kind", LIGHT_KINDS)
def test_an_exposure_of_zero_keeps_the_base_emission(
    light_scene, addon: ModuleType, kind: str
) -> None:
    """With exposure 0 the emission is colour · energy · emission_scale, as before (SPEC §6)."""
    _light(light_scene, "TQ6c base", kind, color=COLOUR, energy=ENERGY)

    scene_core, _ = _sync_lights()

    assert _emission(scene_core) == BASE_EMISSION


# --- Temperature (A5) ----------------------------------------------------------------------------


@pytest.mark.parametrize("kind", LIGHT_KINDS)
def test_a_3000_kelvin_light_multiplies_by_blenders_temperature_colour(
    light_scene, addon: ModuleType, kind: str
) -> None:
    """With ``use_temperature``, each channel is multiplied by Blender's own ``temperature_color``.

    The factor is read from the light, not written here. The product is taken channel by channel
    and then multiplied by the strength 120 · 2^0 · 2.0 = 240, the same order the sync uses, so the
    comparison is exact.
    """
    lamp = _light(
        light_scene,
        "TQ6c temperature",
        kind,
        color=COLOUR,
        energy=ENERGY,
        use_temperature=True,
        temperature=3000.0,
    )

    scene_core, _ = _sync_lights()

    factor = tuple(float(channel) for channel in lamp.data.temperature_color)
    # A 3000 K light is not white, so the factor really changes the colour.
    assert factor != (1.0, 1.0, 1.0)
    strength = 240.0
    expected = tuple(channel * f * strength for channel, f in zip(COLOUR, factor, strict=True))
    assert _emission(scene_core) == expected


@pytest.mark.parametrize("kind", LIGHT_KINDS)
def test_the_temperature_is_ignored_unless_use_temperature_is_set(
    light_scene, addon: ModuleType, kind: str
) -> None:
    """A set temperature with ``use_temperature`` off leaves the colour as it is (SPEC §6)."""
    _light(
        light_scene,
        "TQ6c no temperature",
        kind,
        color=COLOUR,
        energy=ENERGY,
        use_temperature=False,
        temperature=3000.0,
    )

    scene_core, _ = _sync_lights()

    assert _emission(scene_core) == BASE_EMISSION


# --- The scene's Ghost Lights gate (L8) ----------------------------------------------------------


def test_the_scene_ghost_lights_switch_gates_a_ghost_light(light_scene, addon: ModuleType) -> None:
    """Ghost Lights on the scene makes a ghost light a ghost; off makes it exact, on the same light.

    The scene's settings are the real ``scene.painterly``, and the depsgraph is taken again after
    each change, so the sync reads the switch's current value and the light's current data.
    """
    lamp = _light(light_scene, "TQ6c ghost", "POINT", shadow_soft_size=0.25)
    lamp.data.painterly.ghost = True
    settings = light_scene.scene.painterly

    settings.ghost_lights = True
    scene_core, _ = _sync_lights(settings)
    assert [sphere["intersection"] for sphere in scene_core.spheres] == ["ghost"]

    settings.ghost_lights = False
    scene_core, _ = _sync_lights(settings)
    assert [sphere["intersection"] for sphere in scene_core.spheres] == ["exact"]


# --- Typed lamp ghosts (V1X-EXACT-04, SPEC §6) ----------------------------------------------------

# A lamp at (-1.9, 0, -3), as a user types it: under smallpaint units its ghost sphere is read as
# the doubles of those decimals (decimal_value), so the centre is exactly (-1.9, 0.0, -3.0).
TYPED_LOCATION = (-1.9, 0.0, -3.0)


def _typed_lamp_sphere(light_scene, addon: ModuleType, units: str, radius: float, **flags):
    """The ghost sphere the sync adds for a point lamp at :data:`TYPED_LOCATION` under ``units``."""
    lamp = _light(light_scene, "EXACT-04 lamp", "POINT", shadow_soft_size=radius)
    lamp.location = TYPED_LOCATION
    settings = SimpleNamespace(**{**vars(SETTINGS), "units": units, **flags})
    scene_core, _ = _sync_lights(settings)
    (sphere,) = scene_core.spheres
    return sphere


# The typed radius 0.6 is the one a float32 reading would show: float32(0.6) is 0.6000000238...,
# so this value is the one that catches a radius left as float32 under smallpaint units.
@pytest.mark.parametrize("radius", [0.5, 0.6])
def test_a_smallpaint_lamp_ghost_is_read_as_typed(light_scene, addon: ModuleType, radius) -> None:
    """Under smallpaint units the centre is (-1.9, 0.0, -3.0), the radius the typed decimal."""
    sphere = _typed_lamp_sphere(light_scene, addon, "smallpaint", radius)
    assert sphere["center"] == (-1.9, 0.0, -3.0)
    assert sphere["radius"] == radius


def test_a_blender_units_lamp_ghost_keeps_the_float32_reading(
    light_scene, addon: ModuleType
) -> None:
    """Under blender units the lamp keeps its float32 values, so no Blender-units golden moves."""
    sphere = _typed_lamp_sphere(light_scene, addon, "blender", 0.6)
    # float32 values, as Blender stores them: the double of the float32 nearest each typed decimal.
    assert sphere["center"] == tuple(float(np.float32(x)) for x in TYPED_LOCATION)
    assert sphere["radius"] == float(np.float32(0.6))
    assert sphere["radius"] != 0.6


def test_reference_scene_reads_the_lamp_as_typed_in_blender_units(
    light_scene, addon: ModuleType
) -> None:
    """Reference mode forces smallpaint units (SPEC §9), so its lamp ghost is read as typed."""
    sphere = _typed_lamp_sphere(light_scene, addon, "blender", 0.6, reference_scene=True)
    assert sphere["center"] == (-1.9, 0.0, -3.0)
    assert sphere["radius"] == 0.6


# --- Area light shapes (L2, L3, L4, L5, L6) ------------------------------------------------------


def _corners(vertices: np.ndarray) -> set[tuple[float, float, float]]:
    """The vertices as a set of float tuples, for comparing a polygon with its literal corners."""
    return {tuple(float(c) for c in vertex) for vertex in vertices.tolist()}


def test_a_rectangle_is_size_wide_and_size_y_high() -> None:
    """A 2 m × 4 m rectangle has corners at x = ±1 and y = ±2 (its half sizes, SPEC §6)."""
    vertices, _ = light_sync.area_light_mesh("RECTANGLE", 2.0, 4.0, 8)

    assert _corners(vertices) == {
        (-1.0, -2.0, 0.0),
        (1.0, -2.0, 0.0),
        (1.0, 2.0, 0.0),
        (-1.0, 2.0, 0.0),
    }


def test_an_ellipse_is_size_wide_and_size_y_high() -> None:
    """A 2 m × 4 m ellipse reaches x = ±1 and y = ±2 on its rim (its half sizes).

    With eight sides the rim has a point on each axis (angles 0, π/2, π, 3π/2), so the extremes are
    the half sizes themselves. Each is a float64 value rounded once to float32, so its relative
    error is at most u = 2^-24.
    """
    vertices, _ = light_sync.area_light_mesh("ELLIPSE", 2.0, 4.0, 8)

    np.testing.assert_allclose(vertices[:, 0].max(), 1.0, rtol=FLOAT32_UNIT_ROUNDOFF, atol=0.0)
    np.testing.assert_allclose(vertices[:, 1].max(), 2.0, rtol=FLOAT32_UNIT_ROUNDOFF, atol=0.0)
    np.testing.assert_allclose(vertices[:, 1].min(), -2.0, rtol=FLOAT32_UNIT_ROUNDOFF, atol=0.0)


def test_a_disk_rim_is_a_radius_of_half_its_diameter_at_eight_angles() -> None:
    """A disk of diameter 2 has its rim on the unit circle at the eight 45° steps.

    The literal points are :data:`UNIT_DISK_EIGHT`. Each coordinate is a float64 value rounded once
    to float32, so its absolute error is at most u · 1 = u, since every coordinate is at most 1 in
    magnitude.
    """
    vertices, _ = light_sync.area_light_mesh("DISK", 2.0, 2.0, 8)

    assert np.all(vertices[0] == 0.0)
    np.testing.assert_allclose(
        vertices[1:, :2].astype(np.float64),
        UNIT_DISK_EIGHT,
        rtol=0.0,
        atol=FLOAT32_UNIT_ROUNDOFF,
    )
    assert np.all(vertices[1:, 2] == 0.0)


def test_a_disk_fan_closes_its_full_turn() -> None:
    """Eight rim points make eight triangles, the last joining rim point 8 back to rim point 1."""
    _, triangles = light_sync.area_light_mesh("DISK", 2.0, 2.0, 8)

    assert triangles.tolist() == [
        [0, 1, 2],
        [0, 2, 3],
        [0, 3, 4],
        [0, 4, 5],
        [0, 5, 6],
        [0, 6, 7],
        [0, 7, 8],
        [0, 8, 1],
    ]


def test_a_square_is_two_triangles_that_cover_it() -> None:
    """A 2 m square is the triangles (−1,−1),(1,−1),(1,1) and (−1,−1),(1,1),(−1,1), in that set."""
    vertices, triangles = light_sync.area_light_mesh("SQUARE", 2.0, 2.0, 8)

    assert triangles.shape == (2, 3)
    corner_triangles = {
        frozenset(tuple(float(c) for c in vertices[index]) for index in triangle)
        for triangle in triangles.tolist()
    }
    assert corner_triangles == {
        frozenset({(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0)}),
        frozenset({(-1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)}),
    }


# --- Hidden lights (L1) --------------------------------------------------------------------------


@pytest.mark.parametrize("hide", ["hide_render", "hide_viewport"])
def test_a_hidden_light_is_not_synced(light_scene, addon: ModuleType, hide: str) -> None:
    """A light hidden for the render (or in the viewport) is skipped; the visible one takes id 0."""
    hidden = _light(light_scene, "TQ6c hidden", "POINT", shadow_soft_size=0.25)
    setattr(hidden, hide, True)
    visible = _light(light_scene, "TQ6c visible", "POINT", shadow_soft_size=0.25)

    scene_core, stats = _sync_lights()

    assert len(scene_core.spheres) == 1
    assert scene_core.spheres[0]["object_id"] == 0
    assert stats.object_ids == {visible.name: 0}
    assert stats.objects == 1


def test_the_light_sync_sees_nothing_in_an_empty_scene(light_scene, addon: ModuleType) -> None:
    """With no lights the sync adds nothing, and records no id or count (a control for L1)."""
    scene_core, stats = _sync_lights()

    assert scene_core.spheres == [] and scene_core.meshes == [] and scene_core.suns == []
    assert stats.object_ids == {}
    assert stats.objects == 0
