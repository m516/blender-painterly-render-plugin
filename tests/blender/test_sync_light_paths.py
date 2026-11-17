# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The add-on's sync of Cycles' Light Paths knobs (V1X-LIGHTPATHS; SPEC §6 "Filter Glossy and
Caustics", §8 Path row).

``session.light_path_knobs`` writes the core's ``filter_glossy``, ``caustics_reflective`` and
``caustics_refractive`` from ``scene.cycles`` (``blur_glossy`` and the two toggles) in ``bounce =
cycles``, and passes Cycles' defaults otherwise, so smallpaint mode and reference mode render as
before. ``integrator_knobs`` is the one function that F12 and the viewport share, so both get the
same values.
"""

from __future__ import annotations

from types import ModuleType, SimpleNamespace

import _painterly
import bpy
import pytest

from painterly import session

DEFAULTS = {"filter_glossy": 1.0, "caustics_reflective": True, "caustics_refractive": True}
LIGHT_PATH_NAMES = ("filter_glossy", "caustics_reflective", "caustics_refractive")


@pytest.fixture()
def settings(addon: ModuleType):
    """``scene.painterly`` and ``scene.cycles`` at their defaults, before and after each test."""
    scene = bpy.context.scene
    group = scene.painterly
    saved = {name: getattr(group, name) for name in ("bounce", "reference_scene")}
    cycles_saved = {
        name: getattr(scene.cycles, name)
        for name in ("blur_glossy", "caustics_reflective", "caustics_refractive")
    }
    scene.cycles.blur_glossy = 1.0
    scene.cycles.caustics_reflective = True
    scene.cycles.caustics_refractive = True
    yield group
    for name, value in saved.items():
        setattr(group, name, value)
    for name, value in cycles_saved.items():
        setattr(scene.cycles, name, value)


def test_bounce_cycles_reads_the_scene_cycles_light_paths(settings) -> None:
    """In bounce = cycles the three values are Cycles' own, from ``scene.cycles``."""
    scene = bpy.context.scene
    settings.bounce = "cycles"
    scene.cycles.blur_glossy = 0.25
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = True
    knobs = session.integrator_knobs(settings, scene)
    assert knobs["filter_glossy"] == pytest.approx(0.25)
    assert knobs["caustics_reflective"] is False
    assert knobs["caustics_refractive"] is True


def test_bounce_smallpaint_passes_the_defaults_whatever_the_scene_says(settings) -> None:
    """smallpaint mode keeps the defaults, so its look is the one it had before V1X-LIGHTPATHS."""
    scene = bpy.context.scene
    settings.bounce = "smallpaint"
    scene.cycles.blur_glossy = 0.25
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False
    knobs = session.integrator_knobs(settings, scene)
    assert {name: knobs[name] for name in LIGHT_PATH_NAMES} == DEFAULTS


def test_reference_mode_passes_the_defaults_in_bounce_cycles(settings) -> None:
    """The reference scene is smallpaint's, so reference mode gives the defaults in any bounce."""
    scene = bpy.context.scene
    settings.bounce = "cycles"
    settings.reference_scene = True
    scene.cycles.blur_glossy = 0.25
    scene.cycles.caustics_refractive = False
    knobs = session.integrator_knobs(settings, scene)
    assert {name: knobs[name] for name in LIGHT_PATH_NAMES} == DEFAULTS


def test_a_scene_without_the_cycles_settings_gets_the_defaults(settings) -> None:
    """Without a Cycles add-on, or a scene without the attribute, Blender's default is used."""
    settings.bounce = "cycles"
    assert session.light_path_knobs(settings, SimpleNamespace(cycles=None)) == DEFAULTS
    assert session.light_path_knobs(settings, SimpleNamespace()) == DEFAULTS
    partial = SimpleNamespace(cycles=SimpleNamespace(blur_glossy=0.5))
    assert session.light_path_knobs(settings, partial) == {
        "filter_glossy": 0.5,
        "caustics_reflective": True,
        "caustics_refractive": True,
    }


def test_the_core_receives_the_light_path_values(settings) -> None:
    """The three values set on a core Scene come back from get_integrator."""
    scene = bpy.context.scene
    settings.bounce = "cycles"
    scene.cycles.blur_glossy = 0.5
    scene.cycles.caustics_refractive = False
    core = _painterly.Scene()
    core.set_integrator(**session.integrator_knobs(settings, scene))
    values = core.get_integrator()
    assert values["filter_glossy"] == pytest.approx(0.5)
    assert values["caustics_reflective"] is True
    assert values["caustics_refractive"] is False


def test_the_path_panel_draws_the_cycles_properties_and_not_the_copies(addon: ModuleType) -> None:
    """The Path panel shows the Cycles settings; the core copies are written by the sync."""
    from painterly import properties, ui

    for name in ("filter_glossy", "caustics_reflective", "caustics_refractive"):
        assert name in properties.SOCKET_GROUPS["Path"]
    assert ui.HIDDEN_LIGHT_PATH_SOCKETS == LIGHT_PATH_NAMES
    assert [name for name, _ in ui.CYCLES_LIGHT_PATH_PROPERTIES] == [
        "blur_glossy",
        "caustics_reflective",
        "caustics_refractive",
    ]
