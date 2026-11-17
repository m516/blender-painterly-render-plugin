# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""V1X-EXACT-07: the node forms of the authoring rule reach the core as ``reference.material_of``.

Proposal ``docs/proposals/exact-reference-in-blender.md`` (G6, G7) authors the SPEC §9 materials
through Blender's interface: a Glossy BSDF (GGX, Roughness 0, Color white) for the mirror, a Glass
BSDF (GGX, Roughness 0, Color white, IOR 1.5) for the glass, and a Diffuse BSDF with Color ``cl``
for the diffuse objects. This file builds each form with the bpy API, runs it through
:class:`~painterly.sync.material.MaterialTable` (the path :func:`sync.build_scene` takes), and
compares what the sync hands the core with the lobe that ``reference.material_of`` gives.

The core is a recording stand-in (``_painterly.Scene`` has no getters), so the node form is read
from the ``add_shader`` call, and the oracle lobe from ``material_of`` called on a second stand-in.
A node form is the same lobe when every compared value has the same float64 bytes; ``==`` on
``-0.0`` and ``0.0`` is not used, because it would hide a sign difference.

Cases (a), (c) and (e) must match for the proposal to hold and are asserted. Cases (b) and (d),
Principled BSDF with Metallic 1 and with Transmission 1, are informational: their values are
measured and printed, because the proposal does not depend on them.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

import bpy
import numpy as np
import pytest
from painterly.sync import colour as colour_module
from painterly.sync import light as light_sync
from painterly.sync.geometry import SyncStats
from painterly.sync.material import CYCLES_TARGET, MaterialTable

REPO_ROOT = Path(__file__).resolve().parents[2]
REFERENCE_PATH = REPO_ROOT / "src" / "blender" / "addon" / "sync" / "reference.py"

# The core node each oracle lobe kind is exported as (node_table.py rows, B6 names).
LOBE_NODE = {"mirror": "glossy_bsdf", "glass": "glass_bsdf", "diffuse": "diffuse_bsdf"}
SURFACE_LINK = [(0, "BSDF", -1, "Surface")]
# The mirror and glass lobes carry no roughness; the authoring rule sets Roughness 0 (proposal §3).
EXPECTED_ROUGHNESS = 0.0
# SPEC §9's diffuse colours, smallpaint's cl (the proposal's G6 rule: Color = cl, Diffuse Gain 0.1).
DIFFUSE_COLOURS = [(4.0, 4.0, 12.0), (6.0, 6.0, 6.0), (10.0, 2.0, 2.0), (2.0, 10.0, 2.0)]
GLASS_IOR = 1.5


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Import a module by file path, so the package ``__init__`` (which imports bpy) is not run."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"no module spec for {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The oracle: reference.py is bpy-free, and material_of is the function the reference scene uses.
reference = _load_by_path("exact07_reference", REFERENCE_PATH)


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that logs each material and shader call."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.count = 0

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.calls.append(("add_material", list(lobes), tuple(emission)))
        self.count += 1
        return self.count - 1

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.calls.append(("add_shader", list(nodes), list(links)))
        self.count += 1
        return self.count - 1

    def add_node_material(self, shader: int) -> int:
        self.calls.append(("add_node_material", shader))
        self.count += 1
        return self.count - 1

    def add_sphere(self, centre, radius, material, intersection="ghost", object_id=-1, spot=None):
        self.calls.append(("add_sphere", tuple(centre), radius, material, intersection, object_id))
        return 0

    def set_background_shader(self, shader: int) -> None:
        self.calls.append(("set_background_shader", shader))

    def set_background(self, radiance) -> None:
        self.calls.append(("set_background", tuple(radiance)))


def _bits(value) -> bytes | None:
    """The float64 bytes of a value, so ``0.0`` and ``-0.0`` differ; ``None`` if missing."""
    if value is None:
        return None
    return np.asarray(value, dtype=np.float64).tobytes()


def _oracle_lobe(kind_colour_ior: tuple) -> tuple:
    """The lobe ``reference.material_of`` adds for one (kind, colour, ior) of SPEC §9."""
    kind, colour, ior = kind_colour_ior
    scene = RecordingScene()
    reference.material_of(scene, kind, colour, ior)
    (call,) = scene.calls
    (lobe,) = call[1]
    return lobe


def _node_form(material) -> tuple[list, list, list]:
    """Run ``material`` through the sync's :class:`MaterialTable`; the nodes, links and warnings.

    The material takes the node path (its tree exports), so its shader call holds the nodes.
    """
    scene = RecordingScene()
    messages: list[str] = []
    table = MaterialTable(scene, warn=messages.append, stats=SyncStats())
    table.material_index_of(material)
    shaders = [call for call in scene.calls if call[0] == "add_shader"]
    assert [call[0] for call in scene.calls] == ["add_shader", "add_node_material"], scene.calls
    (_, nodes, links) = shaders[0]
    return nodes, links, messages


def _mismatches(nodes, links, lobe) -> list[str]:
    """Each way the node form differs from the oracle lobe, with the values; empty when it matches.

    Each line names the node, the socket, the core's value and the oracle's value, as the card asks.
    """
    kind, weight, ior = lobe
    node_type = LOBE_NODE[kind]
    if len(nodes) != 1:
        return [f"nodes: core has {len(nodes)} nodes, oracle needs one {node_type}"]
    ((name, parameters, defaults),) = nodes
    problems: list[str] = []
    if name != node_type:
        problems.append(f"node: core {name!r}, oracle {node_type!r}")
    if links != SURFACE_LINK:
        problems.append(f"link: core {links}, oracle {SURFACE_LINK}")
    colour = defaults.get("Color")
    if _bits(colour) != _bits(weight):
        problems.append(f"{node_type} Color: core {colour!r}, oracle {weight!r}")
    if kind in ("mirror", "glass"):
        roughness = defaults.get("Roughness")
        if _bits(roughness) != _bits(EXPECTED_ROUGHNESS):
            problems.append(
                f"{node_type} Roughness: core {roughness!r}, oracle {EXPECTED_ROUGHNESS!r}"
            )
        if parameters.get("distribution") != "ggx":
            core = parameters.get("distribution")
            problems.append(
                f"{node_type} distribution: core {core!r}, oracle 'ggx' (Cycles NodeEnum)"
            )
    if kind == "glass":
        core_ior = defaults.get("IOR")
        if _bits(core_ior) != _bits(ior):
            problems.append(f"{node_type} IOR: core {core_ior!r}, oracle {ior!r}")
    return problems


def _shader_material(name: str, node_type: str, inputs: dict, **attributes) -> bpy.types.Material:
    """A material whose Cycles output's Surface is a new ``node_type`` node, set as the UI would."""
    material = bpy.data.materials.new(name)
    tree = material.node_tree
    tree.nodes.remove(tree.nodes["Principled BSDF"])
    node = tree.nodes.new(node_type)
    for attribute, value in attributes.items():
        setattr(node, attribute, value)
    for socket_name, value in inputs.items():
        node.inputs[socket_name].default_value = value
    output = tree.get_output_node(CYCLES_TARGET)
    tree.links.new(node.outputs[0], output.inputs["Surface"])
    return material


def _mirror(name: str, colour=(1.0, 1.0, 1.0), roughness=0.0) -> bpy.types.Material:
    """Glossy BSDF, GGX, the given Color and Roughness (the authoring rule's mirror)."""
    return _shader_material(
        name,
        "ShaderNodeBsdfGlossy",
        {"Color": (*colour, 1.0), "Roughness": roughness},
        distribution="GGX",
    )


def _glass(name: str, colour=(1.0, 1.0, 1.0), ior=GLASS_IOR) -> bpy.types.Material:
    """Glass BSDF, GGX, Roughness 0, the given Color and IOR (the authoring rule's glass)."""
    return _shader_material(
        name,
        "ShaderNodeBsdfGlass",
        {"Color": (*colour, 1.0), "Roughness": 0.0, "IOR": ior},
        distribution="GGX",
    )


def _diffuse(name: str, colour) -> bpy.types.Material:
    """Diffuse BSDF with Color ``colour`` (the authoring rule's diffuse, cl)."""
    return _shader_material(name, "ShaderNodeBsdfDiffuse", {"Color": (*colour, 1.0)})


@pytest.fixture()
def probe_scene(addon: ModuleType):
    """A fresh scene made the window's scene, with a camera; its datablocks are removed after."""
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("EXACT-07 probe")
    window.scene = scene
    names = ("objects", "meshes", "lights", "cameras", "materials", "worlds")
    before = {name: set(getattr(bpy.data, name)) for name in names}
    try:
        camera = bpy.data.objects.new("EXACT-07 camera", bpy.data.cameras.new("EXACT-07 camera"))
        scene.collection.objects.link(camera)
        scene.camera = camera
        yield scene
    finally:
        window.scene = previous
        bpy.data.scenes.remove(scene)
        for name in names:
            collection = getattr(bpy.data, name)
            for block in [b for b in collection if b not in before[name] and b.users == 0]:
                collection.remove(block)


def test_the_glossy_mirror_form_is_the_oracle_mirror_lobe(probe_scene) -> None:
    """(a) Glossy BSDF, GGX, Roughness 0, Color white: the same lobe as material_of("mirror")."""
    nodes, links, messages = _node_form(_mirror("EXACT-07 mirror"))

    assert messages == []
    assert _mismatches(nodes, links, _oracle_lobe(("mirror", (1.0, 1.0, 1.0), 0.0))) == []


@pytest.mark.parametrize("colour", DIFFUSE_COLOURS, ids=lambda c: "cl" + "-".join(map(str, c)))
def test_the_diffuse_form_is_the_oracle_diffuse_lobe(probe_scene, colour) -> None:
    """(e) Diffuse BSDF with Color cl: the same lobe as material_of("diffuse", cl)."""
    nodes, links, messages = _node_form(_diffuse(f"EXACT-07 diffuse {colour}", colour))

    assert messages == []
    lobe = _oracle_lobe(("diffuse", colour, 0.0))
    assert _mismatches(nodes, links, lobe) == []
    # cl is exact in float32, so the core's float32 Color is cl itself, not an approximation of it.
    assert _bits(tuple(float(np.float32(c)) for c in colour)) == _bits(colour)


def test_the_glass_form_is_the_oracle_glass_lobe(probe_scene) -> None:
    """(c) Glass BSDF, GGX, Roughness 0, Color white, IOR 1.5: material_of("glass") and its IOR."""
    nodes, links, messages = _node_form(_glass("EXACT-07 glass"))

    assert messages == []
    assert _mismatches(nodes, links, _oracle_lobe(("glass", (1.0, 1.0, 1.0), GLASS_IOR))) == []


def test_a_mirror_with_colour_099_fails_the_comparison(probe_scene) -> None:
    """Mutant input: Color (0.99, 1, 1) must not match the oracle mirror; the report names it."""
    nodes, links, _ = _node_form(_mirror("EXACT-07 mutant colour", colour=(0.99, 1.0, 1.0)))

    problems = _mismatches(nodes, links, _oracle_lobe(("mirror", (1.0, 1.0, 1.0), 0.0)))
    assert len(problems) == 1
    assert "glossy_bsdf Color" in problems[0]
    assert "0.99" in problems[0]


def test_a_mirror_with_roughness_005_fails_the_comparison(probe_scene) -> None:
    """Mutant input: Roughness 0.05 must not match the oracle mirror, which has none."""
    nodes, links, _ = _node_form(_mirror("EXACT-07 mutant roughness", roughness=0.05))

    problems = _mismatches(nodes, links, _oracle_lobe(("mirror", (1.0, 1.0, 1.0), 0.0)))
    assert len(problems) == 1
    assert "Roughness" in problems[0]


def test_the_principled_metallic_form_is_measured(probe_scene) -> None:
    """(b) Informational: a Principled BSDF with Metallic 1 and Roughness 0, Base Color white."""
    material = bpy.data.materials.new("EXACT-07 principled metal")
    node = material.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    node.inputs["Metallic"].default_value = 1.0
    node.inputs["Roughness"].default_value = 0.0
    nodes, links, messages = _node_form(material)

    (name, parameters, defaults) = nodes[0]
    print(f"\n(b) principled metal: node={name} params={parameters} links={links}")
    print(
        f"(b) Base Color={defaults['Base Color']} Metallic={defaults['Metallic']} "
        f"Roughness={defaults['Roughness']} IOR={defaults['IOR']} warnings={messages}"
    )
    assert name == "principled_bsdf"
    assert links == SURFACE_LINK


def test_the_principled_transmission_form_is_measured(probe_scene) -> None:
    """(d) Informational: a Principled BSDF with Transmission Weight 1 and IOR 1.5."""
    material = bpy.data.materials.new("EXACT-07 principled glass")
    node = material.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    node.inputs["Metallic"].default_value = 0.0
    node.inputs["Roughness"].default_value = 0.0
    node.inputs["Transmission Weight"].default_value = 1.0
    node.inputs["IOR"].default_value = GLASS_IOR
    nodes, links, messages = _node_form(material)

    (name, parameters, defaults) = nodes[0]
    print(f"\n(d) principled glass: node={name} params={parameters} links={links}")
    print(
        f"(d) Base Color={defaults['Base Color']} "
        f"Transmission Weight={defaults['Transmission Weight']} "
        f"IOR={defaults['IOR']} warnings={messages}"
    )
    assert name == "principled_bsdf"
    assert links == SURFACE_LINK


def test_a_120_watt_lamp_emits_the_oracle_light_emission(probe_scene, addon: ModuleType) -> None:
    """The lamp, 120 W radius 0.5 in smallpaint units, emits (120, 120, 120)."""
    light = bpy.data.lights.new("EXACT-07 lamp", "POINT")
    light.energy = 120.0
    light.shadow_soft_size = 0.5
    obj = bpy.data.objects.new("EXACT-07 lamp", light)
    probe_scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    settings = SimpleNamespace(
        emission_scale=1.0,
        ghost_lights=True,
        area_light_segments=8,
        units="smallpaint",
        reference_scene=False,
    )

    scene = RecordingScene()
    light_sync.sync_lights(scene, bpy.context.evaluated_depsgraph_get(), settings, SyncStats())

    emitters = [call for call in scene.calls if call[0] == "add_material"]
    assert len(emitters) == 1
    (_, lobes, emission) = emitters[0]
    assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    assert _bits(emission) == _bits(reference.LIGHT_EMISSION)


def test_the_default_working_space_rows_are_the_textbook_identity() -> None:
    """Step 3, without OCIO: a configuration with no scene_linear role gives the textbook rows.

    The project venv has no PyOpenColorIO, so the sync keeps the core's textbook rows. The rows
    with a real Linear Rec.709 configuration are not measured here (see the commit message).
    """

    class NoRoleConfig:
        def hasRole(self, name: str) -> bool:
            return False

    xyz_to_rgb, rec709_to_rgb = colour_module.colour_rows(NoRoleConfig())

    assert _bits(xyz_to_rgb) == _bits(colour_module.XYZ_TO_REC709)
    assert _bits(rec709_to_rgb) == _bits(np.eye(3, dtype=np.float32))
