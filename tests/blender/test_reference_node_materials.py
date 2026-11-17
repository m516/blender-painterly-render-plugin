# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The reference scene's node materials agree with its constant materials (B11, step 6).

``tools/make_reference_scene.py`` authors SPEC §9's surface materials as node graphs: a Principled
BSDF for the mirror and the glass sphere, and a Diffuse BSDF for the seven diffuse objects. The
light stays a point light, and its ghost sphere is a constant emitter (SPEC §5). Seven tests pin
that the node path (B8's export, through the SVM) and the constant path (M5's mapping, T5.3) give
the same scene, and that the Emission node reproduces the constant light (three more tests pin the
missing-scene gate described below):

- three export tests build each kind of surface material in memory and pin its exported node
  (the Cycles type, the parameters, the count of defaults, the lobe-relevant defaults and the link);
- three ``build_scene`` tests open ``build/scenes/smallpaint_reference.blend`` and check the two
  paths: the renders are bit-identical, the node path has no fallback warning, and the constant path
  warns once for each of the nine materials;
- one test builds SPEC §9 without Blender, once with the constant light and once with an Emission
  node in its place, and checks that the two renders are bit-identical.

Every comparison is exact: ``==`` on tuples, dicts and lists, and ``tobytes()`` equality on the
images, so no tolerance appears anywhere. The float32 values the tests compare are the values the
sockets store (B11 step 4), and both sides of each comparison read those same values.

What these tests cannot show: they prove that the two material paths of the reference scene agree
with each other. They do not prove that either equals Cycles' own shading of the same graph; that
is B4's per-lobe work and, for the images, B9's golden harness (BRIEF.md:237-255). The statistical
test ``tests/blender_it/test_reference_blend.py`` decides the look against the oracle, and it says
nothing about a node outside the three of this file.

The three build_scene tests need the scene file. When it is missing they fail, with the reason "run
`make reference-blend`", if ``PAINTERLY_REQUIRE_REFERENCE_BLEND`` is set (``make test-blender`` sets
it and depends on ``reference-blend``, TQ.7 TESTS-1), and skip with that reason otherwise, so
``make test`` does not fetch Blender. The export tests build their materials with
``tools/make_reference_scene.py``'s own functions, loaded by path, so a change to the generator
fails them too. The Blender tests need ``bpy`` (``make env-blender``), and ``conftest.py`` skips the
whole file without it.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

import _painterly
import bpy
import pytest
from painterly.sync import material as material_module
from painterly.sync import reference
from painterly.sync.geometry import SyncStats
from painterly.sync.shader.export import export_graph
from painterly.sync.shader.flatten import flatten_tree
from painterly.sync.shader.node_table import PainterlyUnknownNode

from painterly import sync

REPO_ROOT = Path(__file__).resolve().parents[2]
# `make reference-blend` writes the scene here (tools/make_reference_scene.py).
BLEND_PATH = REPO_ROOT / "build" / "scenes" / "smallpaint_reference.blend"
# `make test-blender` sets this: a missing scene then fails the B11 tests instead of skipping them.
REQUIRE_BLEND_ENV = "PAINTERLY_REQUIRE_REFERENCE_BLEND"

# The image side and the passes of the exact comparison (BRIEF.md:174): 100 px, 4 passes, and one
# thread, because Session(core, 1) is one sequence (SPEC §3).
SIZE = 100
PASSES = 4
THREADS = 1
BATCH = 1

# The light of SPEC §9 is smallpaint's emission 120 in each channel (reference.LIGHT_EMISSION).
EMISSION_STRENGTH = 120.0
EMISSION_COLOUR = (1.0, 1.0, 1.0)

# The fallback warnings of the constant path: one per material of the nine SPEC §9 surfaces, in the
# names the generator gives them (``<object name>.material``, make_reference_scene.py). The tenth
# object is the light, which takes no material from MaterialTable.
FALLBACK_SUFFIX = (
    "' uses constant values instead of its node graph: replace the node with a supported one "
    "(see docs/install.md)"
)
MATERIAL_NAMES = (
    "sp_00_middle_sphere.material",
    "sp_01_right_sphere.material",
    "sp_02_left_sphere.material",
    "sp_03_bottom_plane.material",
    "sp_04_back_plane.material",
    "sp_05_left_plane.material",
    "sp_06_right_plane.material",
    "sp_07_ceiling_plane.material",
    "sp_08_front_plane.material",
)

# The export tests' expected values (B11 step 6). Principled defaults are counted (30); the Diffuse
# node has three defaults.
PRINCIPLED_DEFAULT_COUNT = 30
DIFFUSE_DEFAULT_COUNT = 3
PRINCIPLED_PARAMS = {"distribution": "multi_ggx", "subsurface_method": "random_walk"}
SURFACE_LINK = [(0, "BSDF", -1, "Surface")]


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, so that the package (which imports ``bpy``) is not run."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no module spec for {path}"
    assert spec.loader is not None, f"no loader for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The generator that authors the reference scene: its material functions build the export tests'
# materials, so a change to the generator changes what these tests export.
generator = _load_by_path("make_reference_scene", REPO_ROOT / "tools" / "make_reference_scene.py")


def _surface_material(kind: str):
    """A material of one SPEC §9 surface kind, built by the generator's own material functions.

    The mirror and the glass are ``make_material`` with ``Metallic`` 1 (mirror) or
    ``Transmission Weight`` 1 with ``IOR`` 1.5 (glass), both on the unit tint, so ``Base Color`` is
    (1, 1, 1) and ``Roughness`` 0. The diffuse objects are ``make_diffuse_material`` with the blue
    sphere's ``cl/10`` colour (SPEC §9), ``Roughness`` 0. Each node's BSDF output feeds the Material
    Output's Surface.
    """
    name = f"b11 {kind}"
    if kind == "diffuse":
        return generator.make_diffuse_material(bpy, name, (0.4, 0.4, 1.2))
    if kind == "mirror":
        return generator.make_material(bpy, name, generator.UNIT_TINT, metallic=generator.PURE)
    return generator.make_material(
        bpy,
        name,
        generator.UNIT_TINT,
        transmission=generator.PURE,
        ior=reference.GLASS_IOR,
    )


def _export_of(material):
    """The exported ``(nodes, links)`` of a material's node tree, and the material removed after."""
    try:
        return export_graph(flatten_tree(material.node_tree))
    finally:
        bpy.data.materials.remove(material)


def test_the_mirror_material_exports_one_principled_node() -> None:
    """The mirror is one Principled node: Metallic 1 and the unit Base Color give one lobe."""
    nodes, links = _export_of(_surface_material("mirror"))

    ((cycles_type, parameters, defaults),) = nodes
    assert cycles_type == "principled_bsdf"
    assert parameters == PRINCIPLED_PARAMS
    assert len(defaults) == PRINCIPLED_DEFAULT_COUNT
    assert defaults["Base Color"] == (1.0, 1.0, 1.0)
    assert defaults["Metallic"] == 1.0
    assert defaults["Roughness"] == 0.0
    assert defaults["IOR"] == 1.5
    assert defaults["Alpha"] == 1.0
    assert defaults["Thin Wall"] == 0
    assert defaults["Specular IOR Level"] == 0.5
    assert defaults["Transmission Weight"] == 0.0
    assert links == SURFACE_LINK


def test_the_glass_material_exports_one_principled_node() -> None:
    """The glass is one Principled node: Transmission Weight 1 and IOR 1.5 give one glass lobe."""
    nodes, links = _export_of(_surface_material("glass"))

    ((cycles_type, parameters, defaults),) = nodes
    assert cycles_type == "principled_bsdf"
    assert parameters == PRINCIPLED_PARAMS
    assert len(defaults) == PRINCIPLED_DEFAULT_COUNT
    assert defaults["Base Color"] == (1.0, 1.0, 1.0)
    assert defaults["Metallic"] == 0.0
    assert defaults["Roughness"] == 0.0
    assert defaults["IOR"] == 1.5
    assert defaults["Alpha"] == 1.0
    assert defaults["Thin Wall"] == 0
    assert defaults["Specular IOR Level"] == 0.5
    assert defaults["Transmission Weight"] == 1.0
    assert links == SURFACE_LINK


def test_the_diffuse_material_exports_one_diffuse_node() -> None:
    """The diffuse objects are one Diffuse BSDF, not a Principled one: no specular layer."""
    nodes, links = _export_of(_surface_material("diffuse"))

    ((cycles_type, parameters, defaults),) = nodes
    assert cycles_type == "diffuse_bsdf"
    assert parameters == {}
    assert len(defaults) == DIFFUSE_DEFAULT_COUNT
    assert defaults["Color"] == (0.4000000059604645, 0.4000000059604645, 1.2000000476837158)
    assert defaults["Roughness"] == 0.0
    assert links == SURFACE_LINK


def _require_blend(path: Path) -> None:
    """Return if ``path`` exists; otherwise fail if ``REQUIRE_BLEND_ENV`` is set, else skip."""
    if not path.exists():
        message = f"run `make reference-blend` ({path} is missing)"
        if os.environ.get(REQUIRE_BLEND_ENV):
            pytest.fail(message)
        pytest.skip(message)


def test_a_missing_blend_fails_when_the_blend_is_required(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(REQUIRE_BLEND_ENV, "1")
    with pytest.raises(pytest.fail.Exception, match="make reference-blend"):
        _require_blend(tmp_path / "missing.blend")


def test_a_missing_blend_skips_when_the_blend_is_not_required(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv(REQUIRE_BLEND_ENV, raising=False)
    with pytest.raises(pytest.skip.Exception, match="make reference-blend"):
        _require_blend(tmp_path / "missing.blend")


def test_a_present_blend_passes_the_gate(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(REQUIRE_BLEND_ENV, "1")
    present = tmp_path / "present.blend"
    present.write_bytes(b"")
    _require_blend(present)


@pytest.fixture
def reference_blend(addon):
    """Open the generated reference scene and return its settings, or fail without the file.

    The ``addon`` fixture registers the add-on, which defines the PAINTERLY engine and
    ``scene.painterly``, so the file opens with its settings.
    """
    _require_blend(BLEND_PATH)
    bpy.ops.wm.open_mainfile(filepath=str(BLEND_PATH))
    bpy.context.view_layer.update()
    # The generator pins the world to none (B11 ruling 5), so sync_world takes the constant branch.
    assert bpy.context.scene.world is None, "the reference scene has a world"
    return bpy.context.scene.painterly


def _sync(settings, stats: SyncStats):
    """The core scene of the opened reference scene, synced with ``stats``."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    return sync.build_scene(depsgraph, settings, SIZE, SIZE, stats=stats)


def _render(scene_core):
    """The combined sums and the K counts of one render, after it finished."""
    session = _painterly.Session(scene_core, THREADS)
    session.start(PASSES, BATCH)
    assert session.wait() is True, "the core's render did not finish"
    return session.combined(), session.k_consumed()


def _raise_unknown(scene_core, tree, images=None, pass_index=0):
    """A stand-in for ``export_material`` that refuses every graph, forcing the constant path."""
    raise PainterlyUnknownNode("forced", "forced.constant.path")


def test_the_node_material_scene_renders_bit_for_bit_like_the_constant_mapping(
    reference_blend, monkeypatch
) -> None:
    """The node path and the constant path render the same bits: colour sums and K counts.

    Both syncs read the same float32 sockets, and B11 step 5 gives both the same lobes, so the two
    device scenes hold the same material arrays and the renders are the same arithmetic.
    """
    core_node = _sync(reference_blend, SyncStats())
    with monkeypatch.context() as patch:
        patch.setattr(material_module, "export_material", _raise_unknown)
        with pytest.warns(UserWarning, match="uses constant values instead of its node graph"):
            core_constant = _sync(reference_blend, SyncStats())

    combined_node, k_node = _render(core_node)
    combined_constant, k_constant = _render(core_constant)

    assert combined_node.shape == (SIZE, SIZE, 3)
    assert combined_node.any(), "the node path rendered nothing"
    assert combined_constant.any(), "the constant path rendered nothing"
    assert combined_node.tobytes() == combined_constant.tobytes()
    assert k_node.tobytes() == k_constant.tobytes()


def test_the_node_path_reports_no_fallback_warning(reference_blend) -> None:
    """The reference scene's materials all take the node path, so no fallback is reported.

    A missing row or an unsupported node would fall back to the constant mapping with a warning.
    The render would still be exact, so this is what makes the parity a node-material parity.
    """
    stats = SyncStats()
    _sync(reference_blend, stats)

    assert stats.warnings == []


def test_the_constant_path_warns_once_per_material(reference_blend, monkeypatch) -> None:
    """With the node path refused, each of the nine SPEC §9 surface materials warns exactly once.

    The tenth SPEC §9 object is the light, whose material ``sync_lights`` builds and which never
    goes through MaterialTable, so no warning names it. The world is pinned to none (B11 ruling 5),
    so sync_world adds no warning either: every warning is a material's.
    """
    stats = SyncStats()
    with monkeypatch.context() as patch:
        patch.setattr(material_module, "export_material", _raise_unknown)
        with pytest.warns(UserWarning, match="uses constant values instead of its node graph"):
            _sync(reference_blend, stats)

    assert all(message.endswith(FALLBACK_SUFFIX) for message in stats.warnings)
    names = [
        message.removesuffix(FALLBACK_SUFFIX).rsplit("material '", 1)[1]
        for message in stats.warnings
    ]
    assert len(stats.warnings) == len(MATERIAL_NAMES) == 9
    assert sorted(names) == sorted(MATERIAL_NAMES)
    assert len(set(names)) == len(names)


def _populate_reference(scene, light_material) -> None:
    """SPEC §9 built the way ``reference.build_smallpaint_scene`` builds it (reference.py:130-143).

    The walk is the body of ``build_smallpaint_scene``, with one substitution: the light's material
    comes from ``light_material(scene)``, so the two scenes of the light test differ in object 9
    only. The ghost policy is "all" (every sphere is a ghost, reference.py:124-128).
    """
    for object_id, (kind, geometry, values, colour, material_kind) in enumerate(
        reference.REFERENCE_SCENE
    ):
        if material_kind == "light":
            material = light_material(scene)
        else:
            material = reference.material_of(scene, material_kind, colour, reference.GLASS_IOR)
        if kind == "sphere":
            centre, (radius,) = geometry, values
            scene.add_sphere(centre, radius, material, "ghost", object_id)
        else:
            normal, (offset,) = geometry, values
            scene.add_plane(normal, offset, material, object_id)
    scene.set_camera_smallpaint(SIZE, SIZE)
    scene.set_integrator(**reference.apply_reference_knobs())


def _constant_light(scene) -> int:
    """The constant light of reference.material_of's "light" branch (reference.py:99-105)."""
    return scene.add_material(
        lobes=[("diffuse", (0.0, 0.0, 0.0), 0.0)], emission=reference.LIGHT_EMISSION
    )


def _emission_light(scene) -> int:
    """The light as an Emission node material: Color 1 and Strength 120 (B11 step 6, test 7)."""
    nodes = [("emission", {}, {"Color": EMISSION_COLOUR, "Strength": EMISSION_STRENGTH})]
    links = [(0, "Emission", -1, "Surface")]
    return scene.add_node_material(scene.add_shader(nodes, links))


def test_the_light_is_an_emission_node_material_with_the_constant_light_lobe_list() -> None:
    """An Emission node of colour 1 and strength 120 renders the constant light, bit for bit.

    The node's emission is Color × Strength = (120, 120, 120) and it allocates no closure, so the
    collector's zero-closure fallback gives one black diffuse lobe (collect.h:205-210), which is the
    constant light's material. Strength 120 rather than 0 matters: a zero Emission folds away.
    """
    constant = _painterly.Scene()
    _populate_reference(constant, _constant_light)
    node = _painterly.Scene()
    _populate_reference(node, _emission_light)

    combined_constant, k_constant = _render(constant)
    combined_node, k_node = _render(node)

    assert combined_constant.any(), "the constant scene rendered nothing"
    assert combined_node.tobytes() == combined_constant.tobytes()
    assert k_node.tobytes() == k_constant.tobytes()
