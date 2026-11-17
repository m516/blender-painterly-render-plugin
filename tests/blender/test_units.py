# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ``units`` property and the blender-units light conversion (M5-FIX-UNITS, SPEC §6 and §8).

In ``blender`` units each light's power becomes Cycles' radiance for its type. These tests derive
each type's expected radiance from Cycles' formula (``intern/cycles/scene/light.cpp`` and
``kernel/light/area.h``, cited in :mod:`painterly.sync.light`), with literal inputs, and check the
sync against it. They also cover the default and the reference forcing of the units, the
zero-divisor skip with its one warning, and the operator that sets smallpaint units.

These tests need ``bpy``. The core is a recording stand-in (``_painterly.Scene`` has no getters).
The one tolerance is ``rel=1e-12``, on an analytic identity computed in float64 (CLAUDE.md rule 2).
"""

from __future__ import annotations

import math
import warnings
from pathlib import Path
from types import ModuleType, SimpleNamespace

import bpy
import pytest
from painterly.sync import light as light_sync
from painterly.sync.geometry import SyncStats

from painterly import operators, presets, properties, session

# The settings of a blender-units sync. The emission scale is 2, a power of two, so the emission is
# exact before the conversion.
BLENDER = SimpleNamespace(
    emission_scale=2.0,
    ghost_lights=True,
    area_light_segments=8,
    units="blender",
    reference_scene=False,
)

# Blender's own units give a light's colour and power literal values: a colour of (1.0, 0.5, 0.25),
# a power of 120 W, and exposure 0. With emission_scale 2 the strength is 240.
COLOUR = (1.0, 0.5, 0.25)
ENERGY = 120.0
STRENGTH = 240.0

# The relative bound of every comparison below. Each expected value is an analytic identity of
# Cycles' formula, evaluated in float64 by a few multiplications and one division, with inputs that
# are exact in float32 (1, 0.5, 0.25, 120, 2, 0.5, 2 and 4). A few float64 roundings give a relative
# error of at most a few times 2^-53, about 1e-15, so 1e-12 is about a thousand times that bound.
ANALYTIC_RTOL = 1e-12


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records the emitters and suns the light sync adds."""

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
            {"radius": radius, "material": material, "object_id": object_id, "spot": spot}
        )
        return len(self.spheres) - 1

    def add_mesh(self, vertices, triangles, tri_material, corner_normals=None) -> int:
        self.meshes.append({"vertices": vertices, "triangles": triangles})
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
        self.objects.append({"mesh": mesh, "object_id": object_id})
        return object_id

    def add_sun(self, direction, angle, radiance) -> int:
        self.suns.append({"angle": angle, "radiance": radiance})
        return len(self.suns) - 1


@pytest.fixture()
def light_scene(addon: ModuleType):
    """A fresh scene made the window's scene, with a camera; the datablocks made are removed."""
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("M5-FIX-UNITS lights")
    window.scene = scene
    names = ("objects", "meshes", "lights", "cameras", "materials")
    before = {name: set(getattr(bpy.data, name)) for name in names}
    try:
        camera = bpy.data.objects.new("M5-FIX-UNITS camera", bpy.data.cameras.new("M5-FIX-UNITS"))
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


def _sync(settings=BLENDER) -> tuple[RecordingScene, SyncStats]:
    """Run the light sync on the window's scene, from a fresh depsgraph."""
    bpy.context.view_layer.update()
    scene_core = RecordingScene()
    stats = SyncStats()
    light_sync.sync_lights(scene_core, bpy.context.evaluated_depsgraph_get(), settings, stats)
    return scene_core, stats


def _emitter_emission(scene_core: RecordingScene) -> tuple[float, float, float]:
    """The emission of the one emitter a scene holds (a point, spot or area light)."""
    (emitter,) = scene_core.materials
    return emitter["emission"]


def _assert_radiance(actual, expected) -> None:
    """Each channel of ``actual`` is ``expected`` to :data:`ANALYTIC_RTOL`."""
    assert len(actual) == len(expected) == 3
    for got, want in zip(actual, expected, strict=True):
        assert got == pytest.approx(want, rel=ANALYTIC_RTOL, abs=0.0)


# --- The property: default and forcing (SPEC §6) -------------------------------------------------


@pytest.fixture()
def settings(addon: ModuleType):
    """``scene.painterly``, with ``units`` unset to its default before and after each test."""
    group = bpy.context.scene.painterly
    group.property_unset("units")
    group.property_unset("reference_scene")
    yield group
    group.property_unset("units")
    group.property_unset("reference_scene")


def test_units_defaults_to_blender(settings) -> None:
    """A Blender scene is read in Blender's own units unless the user chooses (SPEC §6)."""
    assert settings.units == "blender"
    assert settings.bl_rna.properties["units"].default == "blender"
    identifiers = [item.identifier for item in settings.bl_rna.properties["units"].enum_items]
    assert identifiers == ["blender", "smallpaint"]


def test_reference_scene_forces_smallpaint_units(settings) -> None:
    """Reference mode is smallpaint's own scene, so it forces smallpaint units (SPEC §9)."""
    settings.units = "blender"
    assert properties.effective_units(settings) == "blender"

    settings.reference_scene = True
    assert settings.units == "blender"
    assert properties.effective_units(settings) == "smallpaint"


# --- Each light type's radiance, from Cycles' formula (SPEC §6, scene/light.cpp) -----------------


def test_a_point_light_has_the_radiance_of_its_power_over_the_sphere(
    light_scene, addon: ModuleType
) -> None:
    """A sphere of radius r and power P has radiance ``P · c / (4π² r²)`` (Cycles' ``PointLight``).

    With r = 0.5, 4π r² is π, so the radiance of the 240 strength is ``240 / π²`` times the colour.
    The literal ``240 / π²`` is written out for the red channel.
    """
    _light(
        light_scene,
        "M5-FIX-UNITS point",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.5,
    )

    scene_core, _ = _sync()

    (sphere,) = scene_core.spheres
    assert sphere["radius"] == 0.5
    literal_red = 240.0 / math.pi**2
    assert _emitter_emission(scene_core)[0] == pytest.approx(
        literal_red, rel=ANALYTIC_RTOL, abs=0.0
    )
    _assert_radiance(
        _emitter_emission(scene_core),
        tuple(channel * STRENGTH / (4.0 * math.pi * 0.5**2 * math.pi) for channel in COLOUR),
    )


def test_a_spot_light_has_the_point_light_radiance(light_scene, addon: ModuleType) -> None:
    """A spot is a ``PointLight`` in Cycles (``scene/light.h:109``): same radiance, plus a cone."""
    _light(
        light_scene,
        "M5-FIX-UNITS spot",
        "SPOT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.5,
        spot_size=math.radians(60.0),
        spot_blend=0.0,
    )

    scene_core, _ = _sync()

    (sphere,) = scene_core.spheres
    assert sphere["spot"] is not None
    _assert_radiance(
        _emitter_emission(scene_core),
        tuple(channel * STRENGTH / (4.0 * math.pi * 0.5**2 * math.pi) for channel in COLOUR),
    )


@pytest.mark.parametrize(
    ("shape", "size", "size_y", "area"),
    [
        # A square of side 2 has area 4 (scene/light.cpp:224, the product of the two axis lengths).
        pytest.param("SQUARE", 2.0, 2.0, 4.0, id="square"),
        # A rectangle of 2 by 4 has area 8, its size_y being the second side.
        pytest.param("RECTANGLE", 2.0, 4.0, 8.0, id="rectangle"),
        # A disk of diameter 2 has area π · 1² = π: the ellipse's π/4 of the 2 by 2 square.
        pytest.param("DISK", 2.0, 2.0, math.pi, id="disk"),
        # An ellipse of 2 by 4 has area π/4 · 8 = 2π (scene/light.cpp:225).
        pytest.param("ELLIPSE", 2.0, 4.0, 2.0 * math.pi, id="ellipse"),
    ],
)
def test_an_area_light_has_the_radiance_of_its_power_over_the_area(
    light_scene, addon: ModuleType, shape: str, size: float, size_y: float, area: float
) -> None:
    """An area light of power P and area A has radiance ``P · c / (π A)``
    (``kernel/light/area.h:313``).

    The expected value uses the literal area of each shape, from the sizes above.
    """
    _light(
        light_scene,
        "M5-FIX-UNITS area",
        "AREA",
        color=COLOUR,
        energy=ENERGY,
        shape=shape,
        size=size,
        size_y=size_y,
    )

    scene_core, _ = _sync()

    _assert_radiance(
        _emitter_emission(scene_core),
        tuple(channel * STRENGTH / (math.pi * area) for channel in COLOUR),
    )


def test_an_area_light_takes_the_area_of_its_transformed_axes(
    light_scene, addon: ModuleType
) -> None:
    """Cycles measures the area with the object's transform (``scene/light.cpp:224``, the axes are
    the unnormalized columns). A square of side 2 scaled by (2, 1, 1) has area 2 · 2 · 1 · 2 = 8.
    """
    lamp = _light(
        light_scene,
        "M5-FIX-UNITS scaled area",
        "AREA",
        color=COLOUR,
        energy=ENERGY,
        shape="SQUARE",
        size=2.0,
    )
    lamp.scale = (2.0, 1.0, 1.0)

    scene_core, _ = _sync()

    _assert_radiance(
        _emitter_emission(scene_core),
        tuple(channel * STRENGTH / (math.pi * 8.0) for channel in COLOUR),
    )


#: The sun of the blender-units tests has an angular diameter of 0.5 rad, so its half angle is
#: 0.25 rad. Its radiance is ``240 / (π sin²(0.25))`` times the colour, computed in float64 and
#: written out below. The colour (1, 0.5, 0.25) and the 0.5 rad angle are exact in float32
#: (CLAUDE.md rule 2).
SUN_ANGLE = 0.5
SUN_RADIANCE = (1248.096249419908, 624.048124709954, 312.024062354977)


def test_a_sun_in_blender_units_has_the_radiance_of_its_irradiance(
    light_scene, addon: ModuleType
) -> None:
    """A sun of power E (strength 240) has radiance ``E / (π sin²(angle / 2))`` (SPEC §6).

    The literal values are ``240 / (π sin²(0.25))`` times the colour's channels, so the test
    checks the conversion against numbers worked out by hand, not against its own formula.
    """
    _light(light_scene, "M5-FIX-UNITS sun", "SUN", color=COLOUR, energy=ENERGY, angle=SUN_ANGLE)

    scene_core, _ = _sync()

    (entry,) = scene_core.suns
    _assert_radiance(entry["radiance"], SUN_RADIANCE)
    assert entry["angle"] == SUN_ANGLE


def test_the_sun_conversion_delivers_the_strength_as_irradiance(
    light_scene, addon: ModuleType
) -> None:
    """The derivation's identity: a uniform cone of radiance L and half angle θ delivers
    ``L π sin²θ`` at normal incidence (SPEC §6), so the converted sun delivers the strength 240."""
    _light(light_scene, "M5-FIX-UNITS sun", "SUN", color=COLOUR, energy=ENERGY, angle=SUN_ANGLE)

    scene_core, _ = _sync()

    (entry,) = scene_core.suns
    half_angle = float(entry["angle"]) / 2.0
    _assert_radiance(
        tuple(channel * math.pi * math.sin(half_angle) ** 2 for channel in entry["radiance"]),
        tuple(channel * STRENGTH for channel in COLOUR),
    )


def test_an_unnormalized_sun_has_its_strength_as_radiance(light_scene, addon: ModuleType) -> None:
    """A sun with ``normalize`` off has ``eval_fac = 1`` (``scene/light.cpp:316``): no conversion.

    Its radiance is the strength itself.
    """
    lamp = _light(light_scene, "M5-FIX-UNITS sun", "SUN", color=COLOUR, energy=ENERGY, angle=0.5)
    lamp.data.normalize = False

    scene_core, _ = _sync()

    (entry,) = scene_core.suns
    _assert_radiance(entry["radiance"], tuple(channel * STRENGTH for channel in COLOUR))


def test_a_sun_of_angle_zero_is_skipped_with_one_warning(light_scene, addon: ModuleType) -> None:
    """Angle 0 has a cone of zero solid angle, so the conversion divides by zero: the sun is skipped
    and warns once (SPEC §6)."""
    _light(light_scene, "M5-FIX-UNITS flat sun", "SUN", color=COLOUR, energy=ENERGY, angle=0.0)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene_core, _ = _sync()

    assert scene_core.suns == []
    messages = _painterly_warnings(caught)
    assert len(messages) == 1
    assert "M5-FIX-UNITS flat sun" in messages[0]


def test_a_sun_in_smallpaint_units_keeps_the_unconverted_radiance(
    light_scene, addon: ModuleType
) -> None:
    """In smallpaint units a sun keeps today's mapping: colour · energy · 2^exposure ·
    emission_scale, with no conversion (SPEC §6)."""
    _light(light_scene, "M5-FIX-UNITS sun", "SUN", color=COLOUR, energy=ENERGY, angle=0.5)
    smallpaint = SimpleNamespace(**{**vars(BLENDER), "units": "smallpaint"})

    scene_core, _ = _sync(smallpaint)

    (entry,) = scene_core.suns
    _assert_radiance(entry["radiance"], tuple(channel * STRENGTH for channel in COLOUR))


def test_an_unnormalized_point_light_has_radiance_over_pi_only(
    light_scene, addon: ModuleType
) -> None:
    """A light with ``normalize`` off has ``invarea = 1`` (``scene/light.cpp:142``), so its radiance
    is the strength over π alone (``scene/light.cpp:145``), whatever its radius.
    """
    lamp = _light(
        light_scene,
        "M5-FIX-UNITS unnormalized",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.5,
    )
    lamp.data.normalize = False

    scene_core, _ = _sync()

    _assert_radiance(
        _emitter_emission(scene_core),
        tuple(channel * STRENGTH / math.pi for channel in COLOUR),
    )


def test_exposure_and_temperature_act_before_the_conversion(light_scene, addon: ModuleType) -> None:
    """The conversion is applied after the colour, temperature and ``2^exposure`` terms (SPEC §6).

    With exposure 1 the strength doubles to 480, and with ``use_temperature`` each channel is first
    multiplied by Blender's ``temperature_color``, which the test reads from the light.
    """
    lamp = _light(
        light_scene,
        "M5-FIX-UNITS exposed",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        exposure=1.0,
        use_temperature=True,
        temperature=3000.0,
        shadow_soft_size=0.5,
    )
    factor = tuple(float(channel) for channel in lamp.data.temperature_color)

    scene_core, _ = _sync()

    _assert_radiance(
        _emitter_emission(scene_core),
        tuple(
            channel * f * (2.0 * STRENGTH) / (4.0 * math.pi * 0.5**2 * math.pi)
            for channel, f in zip(COLOUR, factor, strict=True)
        ),
    )


def test_smallpaint_units_keep_the_unconverted_mapping(light_scene, addon: ModuleType) -> None:
    """The same light in smallpaint units is the strength itself, 240, with no conversion."""
    _light(
        light_scene,
        "M5-FIX-UNITS smallpaint",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.5,
    )
    smallpaint = SimpleNamespace(**{**vars(BLENDER), "units": "smallpaint"})

    scene_core, _ = _sync(smallpaint)

    assert _emitter_emission(scene_core) == (240.0, 120.0, 60.0)


# --- The zero-divisor skip and its one warning ---------------------------------------------------


def _painterly_warnings(caught) -> list[str]:
    """The messages of the Painterly warnings that were raised."""
    return [str(w.message) for w in caught if "Painterly" in str(w.message)]


def test_a_point_light_of_radius_zero_is_skipped_with_one_warning(
    light_scene, addon: ModuleType
) -> None:
    """Radius 0 has area 0, so the conversion divides by zero: the light is skipped, takes no id,
    and warns once (SPEC §6)."""
    _light(
        light_scene, "M5-FIX-UNITS dead", "POINT", color=COLOUR, energy=ENERGY, shadow_soft_size=0.0
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene_core, stats = _sync()

    assert scene_core.spheres == [] and scene_core.materials == []
    assert stats.object_ids == {} and stats.objects == 0
    messages = _painterly_warnings(caught)
    assert len(messages) == 1
    assert "M5-FIX-UNITS dead" in messages[0]


def test_a_skipped_light_does_not_take_an_object_id(light_scene, addon: ModuleType) -> None:
    """A dead light before a live one leaves the live light the id 0; the ids stay consecutive."""
    _light(
        light_scene,
        "M5-FIX-UNITS dead first",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.0,
    )
    live = _light(
        light_scene, "M5-FIX-UNITS live", "POINT", color=COLOUR, energy=ENERGY, shadow_soft_size=0.5
    )

    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        scene_core, stats = _sync()

    assert len(scene_core.spheres) == 1
    assert scene_core.spheres[0]["object_id"] == 0
    assert stats.object_ids == {live.name: 0}


def test_each_skipped_light_warns_once(light_scene, addon: ModuleType) -> None:
    """Two dead lights are two problems, each with one warning, and a sync warns about each once."""
    _light(
        light_scene,
        "M5-FIX-UNITS dead a",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.0,
    )
    _light(
        light_scene,
        "M5-FIX-UNITS dead b",
        "POINT",
        color=COLOUR,
        energy=ENERGY,
        shadow_soft_size=0.0,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _sync()

    messages = _painterly_warnings(caught)
    assert len(messages) == 2
    assert any("dead a" in message for message in messages)
    assert any("dead b" in message for message in messages)


def test_an_area_light_of_zero_area_is_skipped(light_scene, addon: ModuleType) -> None:
    """A square of size 0 has area 0 and is skipped with one warning."""
    _light(
        light_scene,
        "M5-FIX-UNITS flat",
        "AREA",
        color=COLOUR,
        energy=ENERGY,
        shape="SQUARE",
        size=0.0,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene_core, stats = _sync()

    assert scene_core.meshes == [] and stats.objects == 0
    assert len(_painterly_warnings(caught)) == 1


# --- The operator sets smallpaint units ----------------------------------------------------------


class RecordingOperatorContext:
    """The operator's ``self``: records the reports it makes."""

    def __init__(self) -> None:
        self.reports: list[tuple[set[str], str]] = []

    def report(self, level: set[str], message: str) -> None:
        self.reports.append((level, message))


@pytest.fixture()
def restored_display_settings(addon: ModuleType):
    """The display settings of the scene, restored after the test, since the operator sets them."""
    scene = bpy.context.scene
    saved = {
        (entry.owner, entry.name): getattr(getattr(scene, entry.owner), entry.name)
        for entry in operators.DISPLAY_SETTINGS
    }
    yield saved
    for (owner, name), value in saved.items():
        setattr(getattr(scene, owner), name, value)


def test_the_display_settings_operator_sets_smallpaint_units(
    addon: ModuleType, settings, restored_display_settings
) -> None:
    """The operator also sets smallpaint units, because Display Referred reproduces smallpaint's
    bytes only in smallpaint units (SPEC §8), and it names the change in its report."""
    settings.units = "blender"
    operator = RecordingOperatorContext()

    assert operators.PAINTERLY_OT_apply_display_settings.execute(operator, bpy.context) == {
        "FINISHED"
    }

    assert settings.units == "smallpaint"
    assert "units" in operator.reports[0][1]


def test_the_shipped_preset_sets_smallpaint_units_from_blender(addon: ModuleType, settings) -> None:
    """Applying the shipped preset from a blender-units scene leaves smallpaint units (SPEC §6).

    The preset file is executed directly, as ``test_properties.py`` does; the preset panel's
    ``reset_cb`` is not involved.
    """
    settings.units = "blender"
    assert "painterly.units" in presets.PAINTERLY_OT_render_preset_add.preset_values
    path = Path(presets.PRESET_PATH) / "presets" / presets.PRESET_SUBDIR / "Smallpaint_Reference.py"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"bpy": bpy})

    assert settings.units == "smallpaint"


# --- The emission gain of blender units (SPEC §6, §8) ---------------------------------------------


class RecordingRenderEngine:
    """A ``bpy.types.RenderEngine`` stand-in: it records the reports and refuses a Render Result."""

    def __init__(self) -> None:
        self.reports: list[tuple[set[str], str]] = []

    def report(self, kinds, message: str) -> None:
        self.reports.append((set(kinds), message))

    def begin_result(self, *args, **kwargs):
        raise AssertionError("the render began a Render Result after the emission gain was refused")


@pytest.mark.parametrize("gain", [0.0, -1.0], ids=["zero", "negative"])
def test_blender_units_with_a_gain_that_is_not_positive_report_and_render_nothing(
    light_scene, addon: ModuleType, settings, gain: float
) -> None:
    """Blender units divide the sums by ``emission_gain``, so a gain of 0 or less has no image: one
    ERROR report through ``engine.report``, no Render Result, and no session (SPEC §6, §8)."""
    settings.emission_gain = gain
    engine = RecordingRenderEngine()
    try:
        session.render(engine, bpy.context.evaluated_depsgraph_get())
    finally:
        settings.property_unset("emission_gain")

    assert len(engine.reports) == 1
    kinds, message = engine.reports[0]
    assert kinds == {"ERROR"}
    assert "emission gain" in message
    assert not hasattr(engine, "session")
