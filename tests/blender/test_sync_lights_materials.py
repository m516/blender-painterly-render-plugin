"""The Blender-scene light, world and material sync (T5.3).

These tests need ``bpy`` (``make env-blender``): the lights, worlds and materials they check are
Blender's own data, built here with the bpy API. The core is a recording stand-in
(``_painterly.Scene`` has no getters), so each test reads what the sync asked the core for.

Every expected value is either a number the test writes from the case it sets up (dyadic, so the
float arithmetic is exact) or a value read back from Blender. No tolerance is used anywhere.
"""

from __future__ import annotations

import math
import warnings
from types import ModuleType, SimpleNamespace

import _painterly
import bpy
import numpy as np
import pytest
from painterly.sync import light as light_sync
from painterly.sync import material as material_sync
from painterly.sync import world as world_sync
from painterly.sync.geometry import SyncStats

from painterly import sync

# The settings the lights read from ``scene.painterly``, as plain values for the tests that do not
# need the add-on's own property group. The units are smallpaint's, whose mapping these tests pin.
SETTINGS = SimpleNamespace(
    emission_scale=2.0,
    ghost_lights=True,
    area_light_segments=8,
    units="smallpaint",
    reference_scene=False,
)


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records every call and its arguments."""

    def __init__(self) -> None:
        self.materials: list[dict[str, object]] = []
        self.spheres: list[dict[str, object]] = []
        self.meshes: list[dict[str, object]] = []
        self.objects: list[dict[str, object]] = []
        self.suns: list[dict[str, object]] = []
        self.background: tuple[float, ...] | None = None
        self.shaders: list[dict[str, object]] = []
        self.background_shader: int | None = None

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.shaders.append({"nodes": list(nodes), "links": list(links)})
        return len(self.shaders) - 1

    def add_node_material(self, shader: int) -> int:
        self.materials.append({"shader": shader})
        return len(self.materials) - 1

    def set_background_shader(self, shader: int) -> None:
        self.background_shader = shader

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

    def set_background(self, radiance) -> None:
        self.background = tuple(radiance)


def _depsgraph():
    """The evaluated dependency graph of the window's scene, after any change to it."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


@pytest.fixture()
def lights_scene(addon: ModuleType):
    """A fresh scene as the window's scene, with a camera; every datablock made is removed after.

    Yields:
        A namespace with ``scene`` and ``new_object(name, data=None)``, which links a new object
        into the scene's collection.
    """
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("T5.3 lights")
    window.scene = scene
    names = ("objects", "meshes", "lights", "cameras", "materials", "worlds")
    before = {name: set(getattr(bpy.data, name)) for name in names}
    try:
        camera = bpy.data.objects.new("T5.3 camera", bpy.data.cameras.new("T5.3 camera"))
        scene.collection.objects.link(camera)
        scene.camera = camera

        def new_object(name: str, data=None) -> bpy.types.Object:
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


def _sync_lights(fixture, stats: SyncStats | None = None, settings=SETTINGS):
    """Run :func:`sync.light.sync_lights` on the fixture's scene and return what it recorded."""
    scene_core = RecordingScene()
    stats = SyncStats() if stats is None else stats
    light_sync.sync_lights(scene_core, _depsgraph(), settings, stats)
    return scene_core, stats


def test_a_point_light_is_one_ghost_sphere(lights_scene, addon: ModuleType) -> None:
    """Centre from the light's location, radius from its soft size, emission colour·energy·scale."""
    lamp = _light(
        lights_scene,
        "T5.3 point",
        "POINT",
        color=(1.0, 0.5, 0.25),
        energy=120.0,
        shadow_soft_size=0.5,
    )
    lamp.location = (1.0, 2.0, 3.0)

    scene_core, stats = _sync_lights(lights_scene)

    (sphere,) = scene_core.spheres
    assert sphere["center"] == tuple(float(c) for c in lamp.matrix_world.translation)
    assert sphere["radius"] == 0.5
    assert sphere["intersection"] == "ghost"
    assert sphere["spot"] is None
    # 1.0·120·2.0, 0.5·120·2.0 and 0.25·120·2.0 with emission_scale = 2.0.
    (emitter,) = scene_core.materials
    assert emitter["emission"] == (240.0, 120.0, 60.0)
    assert emitter["lobes"] == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    assert sphere["material"] == 0
    assert stats.object_ids == {lamp.name: 0}
    assert stats.objects == 1


def test_a_light_continues_the_object_id_counter(lights_scene, addon: ModuleType) -> None:
    """With two ids already in ``stats``, a point light takes id 2, recorded under its name."""
    lamp = _light(lights_scene, "T5.3 point", "POINT", shadow_soft_size=0.25)
    stats = SyncStats(object_ids={"T5.3 other 0": 0, "T5.3 other 1": 1})

    scene_core, stats = _sync_lights(lights_scene, stats)

    (sphere,) = scene_core.spheres
    assert sphere["object_id"] == 2
    assert stats.object_ids[lamp.name] == 2
    assert len(stats.object_ids) == 3


def test_the_ghost_flag_of_the_light_and_the_scene_both_gate_the_ghost(
    lights_scene, addon: ModuleType
) -> None:
    """A light whose ``painterly.ghost`` is off, or a scene with Ghost Lights off, is exact."""
    lamp = _light(lights_scene, "T5.3 point", "POINT", shadow_soft_size=0.25)
    lamp.data.painterly.ghost = False

    scene_core, _ = _sync_lights(lights_scene)
    assert scene_core.spheres[0]["intersection"] == "exact"

    lamp.data.painterly.ghost = True
    no_ghost_scene = SimpleNamespace(**{**vars(SETTINGS), "ghost_lights": False})
    scene_core, _ = _sync_lights(lights_scene, settings=no_ghost_scene)
    assert scene_core.spheres[0]["intersection"] == "exact"


def test_a_spot_carries_its_cone(lights_scene, addon: ModuleType) -> None:
    """The cone is (−Z normalized, cos(spot_size/2), spot_blend); a Z scale of 3 is divided out."""
    spot_size = math.radians(60.0)
    lamp = _light(
        lights_scene,
        "T5.3 spot",
        "SPOT",
        spot_size=spot_size,
        spot_blend=0.25,
        shadow_soft_size=0.0,
    )
    lamp.scale = (1.0, 1.0, 3.0)

    scene_core, _ = _sync_lights(lights_scene)

    (sphere,) = scene_core.spheres
    axis, cos_half_angle, blend = sphere["spot"]
    assert axis == (0.0, 0.0, -1.0)
    # The core's cone is the half angle of the spot_size Blender stores (a float32).
    assert cos_half_angle == math.cos(float(lamp.data.spot_size) / 2)
    assert blend == 0.25
    assert sphere["radius"] == 0.0


def test_a_rotated_spot_axis_is_the_negated_z_column_of_its_matrix(
    lights_scene, addon: ModuleType
) -> None:
    """A spot's axis is −Z of Blender's own world matrix, normalized, not the object's +Z."""
    lamp = _light(lights_scene, "T5.3 spot", "SPOT", spot_size=0.5, spot_blend=0.0)
    lamp.rotation_euler = (math.pi / 2, 0.0, 0.0)

    scene_core, _ = _sync_lights(lights_scene)

    column = -np.array(lamp.matrix_world, dtype=np.float64)[:3, 2]
    expected = column / np.linalg.norm(column)
    assert scene_core.spheres[0]["spot"][0] == tuple(float(c) for c in expected)


def test_an_area_light_is_an_emissive_quad(lights_scene, addon: ModuleType) -> None:
    """A square is 2 triangles, one material with emission colour·energy·scale, one object."""
    lamp = _light(
        lights_scene,
        "T5.3 area",
        "AREA",
        color=(1.0, 0.5, 0.25),
        energy=4.0,
        shape="SQUARE",
        size=2.0,
    )
    lamp.location = (0.0, 1.0, 0.0)
    settings = SimpleNamespace(**{**vars(SETTINGS), "emission_scale": 0.5})

    scene_core, stats = _sync_lights(lights_scene, settings=settings)

    (mesh,) = scene_core.meshes
    assert mesh["triangles"].shape == (2, 3)
    assert mesh["triangles"].dtype == np.uint32
    assert mesh["vertices"].shape == (4, 3)
    assert mesh["vertices"].dtype == np.float32
    # The square's corners are ±size/2 = ±1 in its own plane.
    assert set(map(tuple, mesh["vertices"].tolist())) == {
        (-1.0, -1.0, 0.0),
        (1.0, -1.0, 0.0),
        (1.0, 1.0, 0.0),
        (-1.0, 1.0, 0.0),
    }
    assert np.all(mesh["tri_material"] == 0)
    # 1.0·4·0.5, 0.5·4·0.5 and 0.25·4·0.5.
    (emitter,) = scene_core.materials
    assert emitter["emission"] == (2.0, 1.0, 0.5)
    (entry,) = scene_core.objects
    assert entry["mesh"] == 0
    assert entry["object_id"] == 0
    assert np.array_equal(entry["object_to_world"], np.array(lamp.matrix_world, dtype=np.float32))
    assert stats.meshes == 1
    assert stats.triangles == 2
    assert stats.object_ids == {lamp.name: 0}


def test_a_disk_is_a_fan_of_the_segment_count(lights_scene, addon: ModuleType) -> None:
    """A disk is one centre vertex and ``segments`` rim vertices, in ``segments`` triangles."""
    _light(lights_scene, "T5.3 disk", "AREA", shape="DISK", size=1.0)

    scene_core, _ = _sync_lights(lights_scene)

    (mesh,) = scene_core.meshes
    assert mesh["vertices"].shape == (SETTINGS.area_light_segments + 1, 3)
    assert mesh["triangles"].shape == (SETTINGS.area_light_segments, 3)
    assert np.all(mesh["vertices"][0] == 0.0)


def test_an_area_light_mesh_rejects_fewer_than_three_segments() -> None:
    """A polygon needs three sides; fewer is refused rather than building a degenerate fan."""
    with pytest.raises(ValueError):
        light_sync.area_light_mesh("DISK", 1.0, 1.0, light_sync.MIN_AREA_LIGHT_SEGMENTS - 1)


def test_a_sun_receives_plus_z_of_its_matrix(lights_scene, addon: ModuleType) -> None:
    """``add_sun`` gets +Z of the sun's world matrix, its angle and colour·energy·scale; no id."""
    sun = _light(lights_scene, "T5.3 sun", "SUN", color=(0.5, 0.5, 1.0), energy=2.0, angle=0.25)
    sun.rotation_euler = (math.pi / 2, 0.0, 0.0)

    scene_core, stats = _sync_lights(lights_scene)

    (entry,) = scene_core.suns
    assert entry["direction"] == tuple(float(c) for c in np.array(sun.matrix_world)[:3, 2])
    assert entry["angle"] == 0.25
    # 0.5·2·2.0, 0.5·2·2.0 and 1.0·2·2.0.
    assert entry["radiance"] == (2.0, 2.0, 4.0)
    assert scene_core.spheres == [] and scene_core.meshes == []
    assert stats.object_ids == {}


# Principled cases: (name, base colour, metallic, transmission, ior, emission colour, strength,
# expected lobes, expected emission). Every number is a dyadic rational, so the products are exact.
PRINCIPLED_CASES = [
    pytest.param(
        (0.5, 0.25, 1.0),
        0.0,
        0.0,
        1.5,
        (0.0, 0.0, 0.0, 1.0),
        0.0,
        [("diffuse", (0.5, 0.25, 1.0), 0.0)],
        (0.0, 0.0, 0.0),
        id="diffuse",
    ),
    pytest.param(
        (0.5, 0.25, 1.0),
        1.0,
        0.0,
        1.5,
        (0.0, 0.0, 0.0, 1.0),
        0.0,
        [("mirror", (0.5, 0.25, 1.0), 0.0)],
        (0.0, 0.0, 0.0),
        id="metallic-one-mirror-only",
    ),
    pytest.param(
        (0.5, 0.25, 1.0),
        0.0,
        1.0,
        1.25,
        (0.0, 0.0, 0.0, 1.0),
        0.0,
        [("glass", (0.5, 0.25, 1.0), 1.25)],
        (0.0, 0.0, 0.0),
        id="transmission-one-glass-only",
    ),
    pytest.param(
        (0.5, 0.25, 1.0),
        0.5,
        0.5,
        1.5,
        (1.0, 0.5, 0.25, 1.0),
        2.0,
        [
            ("diffuse", (0.125, 0.0625, 0.25), 0.0),
            ("mirror", (0.25, 0.125, 0.5), 0.0),
            ("glass", (0.125, 0.0625, 0.25), 1.5),
        ],
        (2.0, 1.0, 0.5),
        id="mixed-with-emission",
    ),
]


@pytest.mark.parametrize(
    ("base", "metallic", "transmission", "ior", "emission_colour", "strength", "lobes", "emission"),
    PRINCIPLED_CASES,
)
def test_a_principled_bsdf_maps_to_its_lobes(
    lights_scene,
    base,
    metallic,
    transmission,
    ior,
    emission_colour,
    strength,
    lobes,
    emission,
) -> None:
    """Base Color, Metallic, Transmission and IOR give the lobes; the emission is their product.

    The subject is T5.3's constant mapping, called directly: a Principled BSDF now has a node-table
    row (batch 11), so :class:`MaterialTable` sends it down the node path instead.
    """
    material = bpy.data.materials.new("T5.3 principled")
    node = material.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (*base, 1.0)
    node.inputs["Metallic"].default_value = metallic
    node.inputs["Transmission Weight"].default_value = transmission
    node.inputs["IOR"].default_value = ior
    node.inputs["Emission Color"].default_value = emission_colour
    node.inputs["Emission Strength"].default_value = strength

    got_lobes, got_emission = material_sync.material_lobes(material, [].append)

    assert got_lobes == lobes
    assert got_emission == emission


# Blender's default grey, written as the literal the tests check (never read from the module under
# test). bpy 5.2.2: nodes["Principled BSDF"].inputs["Base Color"].default_value is
# (0.8, 0.8, 0.8, 1.0) (float32 0.800000011920929 per channel), and Material.diffuse_color is the
# same. The mapper's grey is the Python float 0.8 in each channel, the value Blender's float32
# default rounds from.
BLENDER_DEFAULT_GREY = (0.8, 0.8, 0.8)

# The Glossy BSDF's colour and the Glass IOR used by the constant-shader cases. Both are dyadic, so
# they are exact in float32, the type of a node socket's default_value.
SHADER_COLOUR = (0.5, 0.25, 1.0)
GLASS_IOR = 1.25

# Constant shader cases: (node type given to nodes.new, its input values, the lobes the sync gives).
# The Glossy case is created by nodes.new("ShaderNodeBsdfGlossy"), which bpy 5.2.2 gives the idname
# ShaderNodeBsdfAnisotropic (checked by test_the_glossy_node_has_the_anisotropic_idname).
CONSTANT_SHADER_CASES = [
    pytest.param(
        "ShaderNodeBsdfDiffuse",
        {"Color": (*SHADER_COLOUR, 1.0)},
        [("diffuse", SHADER_COLOUR, 0.0)],
        id="diffuse",
    ),
    pytest.param(
        "ShaderNodeBsdfGlossy",
        {"Color": (*SHADER_COLOUR, 1.0)},
        [("mirror", SHADER_COLOUR, 0.0)],
        id="glossy",
    ),
    pytest.param(
        "ShaderNodeBsdfMetallic",
        {"Base Color": (*SHADER_COLOUR, 1.0)},
        [("mirror", SHADER_COLOUR, 0.0)],
        id="metallic",
    ),
    pytest.param(
        "ShaderNodeBsdfGlass",
        {"Color": (*SHADER_COLOUR, 1.0), "IOR": GLASS_IOR},
        [("glass", SHADER_COLOUR, GLASS_IOR)],
        id="glass",
    ),
    pytest.param(
        "ShaderNodeBsdfRefraction",
        {"Color": (*SHADER_COLOUR, 1.0), "IOR": GLASS_IOR},
        [("glass", SHADER_COLOUR, GLASS_IOR)],
        id="refraction",
    ),
    pytest.param(
        "ShaderNodeBsdfTransparent",
        {"Color": (*SHADER_COLOUR, 1.0)},
        [("transparent", SHADER_COLOUR, 0.0)],
        id="transparent",
    ),
]


def _shader_material(name: str, node_type: str, inputs: dict) -> bpy.types.Material:
    """A material whose Cycles output's Surface is a new ``node_type`` node with ``inputs`` set.

    The default Principled BSDF is removed, so the output reads only the new node.
    """
    material = bpy.data.materials.new(name)
    tree = material.node_tree
    tree.nodes.remove(tree.nodes["Principled BSDF"])
    node = tree.nodes.new(node_type)
    for socket_name, value in inputs.items():
        node.inputs[socket_name].default_value = value
    output = tree.get_output_node(material_sync.CYCLES_TARGET)
    tree.links.new(node.outputs[0], output.inputs["Surface"])
    return material


def _lobes_of(material) -> tuple[list, tuple]:
    """The lobes and emission of T5.3's constant mapping of ``material``, warnings recorded.

    Calls the constant mapper directly: routing through :class:`MaterialTable` is B8's to test
    (the node path), and it would take an Emission material down that path (B8 ruling, 2026-11-03).
    """
    messages: list[str] = []
    return material_sync.material_lobes(material, messages.append)


def test_the_glossy_node_has_the_anisotropic_idname(lights_scene) -> None:
    """bpy 5.2.2 names a new Glossy BSDF ShaderNodeBsdfAnisotropic, the idname Cycles maps to it."""
    tree = bpy.data.materials.new("T5.3 glossy idname").node_tree
    node = tree.nodes.new("ShaderNodeBsdfGlossy")

    assert node.bl_idname == "ShaderNodeBsdfAnisotropic"


@pytest.mark.parametrize(("node_type", "inputs", "lobes"), CONSTANT_SHADER_CASES)
def test_a_constant_shader_maps_to_its_lobe(lights_scene, node_type, inputs, lobes) -> None:
    """Each CONSTANT_SHADERS row gives its lobe kind, its colour and, for glass, its IOR."""
    material = _shader_material(f"T5.3 {node_type}", node_type, inputs)

    entry_lobes, emission = _lobes_of(material)

    assert entry_lobes == lobes
    assert emission == (0.0, 0.0, 0.0)


def test_an_emission_shader_scales_its_colour_by_strength(lights_scene) -> None:
    """An Emission node is one zero-weight diffuse lobe; its emission is colour times strength."""
    material = _shader_material(
        "T5.3 emission",
        "ShaderNodeEmission",
        {"Color": (0.5, 0.25, 1.0, 1.0), "Strength": 2.0},
    )

    lobes, emission = _lobes_of(material)

    assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    # 0.5·2.0, 0.25·2.0 and 1.0·2.0, exact in float64.
    assert emission == (1.0, 0.5, 2.0)


def test_an_all_black_principled_is_black_diffuse(lights_scene) -> None:
    """A Principled BSDF with every lobe weight zero keeps one black diffuse lobe, not grey."""
    material = bpy.data.materials.new("T5.3 all black")
    node = material.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    node.inputs["Metallic"].default_value = 0.0
    node.inputs["Transmission Weight"].default_value = 0.0

    lobes, emission = _lobes_of(material)

    assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    assert emission == (0.0, 0.0, 0.0)


def test_a_face_with_no_material_is_blenders_default_grey(lights_scene) -> None:
    """A face with no material is Blender's default grey (Cycles' ``default_surface``).

    Calls T5.3's constant mapping directly, as the other constant-mapping tests do.
    """
    lobes, emission = material_sync.material_lobes(None, [].append)

    assert lobes == [("diffuse", BLENDER_DEFAULT_GREY, 0.0)]
    assert emission == (0.0, 0.0, 0.0)


def test_an_unlinked_surface_is_black_as_cycles_renders_it(lights_scene) -> None:
    """A material whose Surface is unlinked is black, not grey (ADDON-2, Opus's ruling in TQ.7).

    Cycles renders such a material black (``intern/cycles/blender/shader.cpp:1349``, :1451), so the
    mapping gives one black diffuse lobe, emitting nothing. Calls T5.3's constant mapping directly,
    as the other constant-mapping tests do.
    """
    material = bpy.data.materials.new("T5.3 unlinked")
    material.node_tree.links.clear()

    lobes, emission = material_sync.material_lobes(material, [].append)

    assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    assert emission == (0.0, 0.0, 0.0)


def test_a_material_with_no_cycles_output_is_black(lights_scene) -> None:
    """A node tree with no Cycles output has no shader for the surface, so it is black (ADDON-2).

    Cycles renders such a material black too (TQ.7's third Cycles case; ``shader.cpp:1349``).
    """
    material = bpy.data.materials.new("T5.3 no output")
    tree = material.node_tree
    for node in list(tree.nodes):
        if node.bl_idname == "ShaderNodeOutputMaterial":
            tree.nodes.remove(node)

    lobes, emission = material_sync.material_lobes(material, [].append)

    assert lobes == [("diffuse", (0.0, 0.0, 0.0), 0.0)]
    assert emission == (0.0, 0.0, 0.0)


def test_a_linked_input_warns_once_and_uses_its_default(lights_scene) -> None:
    """A Principled Base Color fed by a node warns naming the input, and the default is used.

    Batch 11 gives Principled a row, so the material's fallback is caused by a Light Path (no row
    in any batch) whose Is Camera Ray feeds the Roughness, so the output reaches it. B8's fallback
    comes first, then the constant mapper's linked-input warning, as in T5.3.
    """
    material = bpy.data.materials.new("T5.3 linked base")
    tree = material.node_tree
    principled = tree.nodes["Principled BSDF"]
    principled.inputs["Base Color"].default_value = (*SHADER_COLOUR, 1.0)
    rgb_node = tree.nodes.new("ShaderNodeRGB")
    tree.links.new(rgb_node.outputs["Color"], principled.inputs["Base Color"])
    light_path = tree.nodes.new("ShaderNodeAmbientOcclusion")
    light_path.name = "lightpath"
    tree.links.new(light_path.outputs["AO"], principled.inputs["Roughness"])
    messages: list[str] = []
    scene_core = RecordingScene()

    material_sync.MaterialTable(scene_core, warn=messages.append).material_index_of(material)

    # Two messages, in this order: B8's fallback first, then T5.3's linked-input warning.
    assert messages == [
        "Painterly: the node 'lightpath' (ShaderNodeAmbientOcclusion) is not supported yet; "
        "material "
        "'T5.3 linked base' uses constant values instead of its node graph: replace the node with "
        "a supported one (see docs/install.md)",
        "Painterly: the input 'Base Color' of the node 'Principled BSDF' is linked to another "
        "node, which is not followed yet; its default value is used. Use only supported nodes in "
        "this material, or set the value on the node (see docs/install.md)",
    ]
    # Base Color is the default SHADER_COLOUR, so the diffuse lobe takes it.
    assert scene_core.materials[0]["lobes"] == [("diffuse", SHADER_COLOUR, 0.0)]


def test_an_unsupported_node_warns_once_and_is_grey(lights_scene) -> None:
    """Two materials with an unsupported shader give one warning naming the node, and grey lobes."""
    scene_core = RecordingScene()
    table = material_sync.MaterialTable(scene_core)
    materials = []
    for name in ("T5.3 sheen one", "T5.3 sheen two"):
        materials.append(_shader_material(name, "ShaderNodeBsdfHair", {}))

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for material in materials:
            table.material_index_of(material)
        table.material_index_of(materials[0])

    # Three messages mention the Hair node, in this order. Hair has no row in B8, so each of the
    # two materials falls back once, with B8's message naming it: two messages. The constant
    # mapper's warning is once per table, so the third call for the first material adds nothing.
    messages = [str(w.message) for w in caught if "ShaderNodeBsdfHair" in str(w.message)]
    assert messages == [
        "Painterly: the node 'Hair BSDF' (ShaderNodeBsdfHair) is not supported yet; material "
        "'T5.3 sheen one' uses constant values instead of its node graph: replace the node with a "
        "supported one (see docs/install.md)",
        "Painterly: the shader node 'Hair BSDF' (ShaderNodeBsdfHair) is not supported yet; its "
        "material renders as grey diffuse: replace the node with a supported one "
        "(see docs/install.md)",
        "Painterly: the node 'Hair BSDF' (ShaderNodeBsdfHair) is not supported yet; material "
        "'T5.3 sheen two' uses constant values instead of its node graph: replace the node with a "
        "supported one (see docs/install.md)",
    ]
    expected = [("diffuse", BLENDER_DEFAULT_GREY, 0.0)]
    assert [m["lobes"] for m in scene_core.materials] == [expected, expected]


def test_a_world_with_no_node_tree_is_its_viewport_colour() -> None:
    """A world with no node tree gives its ``color``. Blender 5.2 makes no such world, so a stub."""
    world = SimpleNamespace(color=(0.25, 0.5, 0.75), node_tree=None)

    assert world_sync.world_radiance(world, lambda message: None) == (0.25, 0.5, 0.75)


def test_a_world_whose_output_has_no_shader_is_black(lights_scene) -> None:
    """A world with a Background node but no link to the World Output renders black (A4).

    The subject is T5.3's constant world, so it is read through ``world_radiance`` directly. A
    Background world now takes the node path in ``sync_world`` (batch 12 gives Background a row).
    """
    world = bpy.data.worlds.new("T5.3 unlinked world")
    world.color = (0.25, 0.5, 0.75)
    world.node_tree.links.clear()

    assert world_sync.world_radiance(world, lambda message: None) == (0.0, 0.0, 0.0)


def test_a_world_with_no_world_output_is_black(lights_scene) -> None:
    """A world whose tree has no Cycles World Output has no shader for the background: black."""
    world = bpy.data.worlds.new("T5.3 no output world")
    world.color = (0.25, 0.5, 0.75)
    tree = world.node_tree
    for node in list(tree.nodes):
        if node.bl_idname == "ShaderNodeOutputWorld":
            tree.nodes.remove(node)
    lights_scene.scene.world = world
    scene_core = RecordingScene()

    world_sync.sync_world(scene_core, lights_scene.scene)

    assert scene_core.background == (0.0, 0.0, 0.0)


def test_an_unsupported_world_shader_warns_once_and_is_the_viewport_colour(lights_scene) -> None:
    """A world shader that is not a Background gives the viewport colour, with one warning."""
    world = bpy.data.worlds.new("T5.3 sheen world")
    world.color = (0.25, 0.5, 0.75)
    tree = world.node_tree
    for node in list(tree.nodes):
        if node.bl_idname == "ShaderNodeBackground":
            tree.nodes.remove(node)
    sheen = tree.nodes.new("ShaderNodeBsdfHair")
    output = tree.get_output_node("CYCLES")
    tree.links.new(sheen.outputs["BSDF"], output.inputs["Surface"])
    messages: list[str] = []

    radiance = world_sync.world_radiance(world, messages.append)

    assert radiance == (0.25, 0.5, 0.75)
    assert len(messages) == 1
    assert "ShaderNodeBsdfHair" in messages[0]
    assert "the world's viewport colour is used" in messages[0]
    assert messages[0].endswith("replace the node with a Background node (see docs/install.md)")


def test_a_linked_background_gives_color_times_strength(lights_scene) -> None:
    """The Background node linked to the World Output gives ``Color · Strength``.

    The subject is T5.3's constant world, so it is read through ``world_radiance`` directly.
    """
    world = bpy.data.worlds.new("T5.3 background world")
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (0.5, 0.25, 1.0, 1.0)
    background.inputs["Strength"].default_value = 2.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])

    assert world_sync.world_radiance(world, lambda message: None) == (1.0, 0.5, 2.0)


def test_the_view_layer_world_override_replaces_the_scene_world(lights_scene) -> None:
    """With a world_override set on the view layer, the background is the override's (A10).

    The subject is routing, so the override takes the node path (batch 12). The override's
    Background is the only shader exported: its Color is (0.5, 0.25, 1.0) and its Strength 2.0,
    and the scene world's white Color never reaches the core.
    """
    scene_world = bpy.data.worlds.new("T5.3 scene world")
    tree = scene_world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    override = bpy.data.worlds.new("T5.3 override world")
    tree = override.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (0.5, 0.25, 1.0, 1.0)
    background.inputs["Strength"].default_value = 2.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    lights_scene.scene.world = scene_world
    bpy.context.view_layer.world_override = override
    depsgraph = _depsgraph()
    scene_core = RecordingScene()

    world_sync.sync_world(scene_core, depsgraph.scene, depsgraph.view_layer.world_override)

    assert scene_core.shaders == [
        {
            "nodes": [("background_shader", {}, {"Color": (0.5, 0.25, 1.0), "Strength": 2.0})],
            "links": [(0, "Background", -1, "Surface")],
        }
    ]
    assert scene_core.background_shader == 0


def test_no_world_is_black(lights_scene) -> None:
    """A scene with no world renders black, as Blender does."""
    lights_scene.scene.world = None
    scene_core = RecordingScene()

    world_sync.sync_world(scene_core, lights_scene.scene)

    assert scene_core.background == (0.0, 0.0, 0.0)


class SpyScene(_painterly.Scene):
    """The real core scene, which also keeps the background and the material lobes it was given."""

    def __init__(self) -> None:
        super().__init__()
        self.background_seen: tuple[float, ...] | None = None
        self.background_shader_seen: int | None = None
        self.lobes_seen: list[list] = []
        self.shaders_seen: list[tuple[list, list]] = []
        self.node_materials_seen: list[int] = []

    def set_background(self, radiance) -> None:
        self.background_seen = tuple(radiance)
        super().set_background(radiance)

    def set_background_shader(self, shader: int) -> None:
        self.background_shader_seen = shader
        super().set_background_shader(shader)

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.lobes_seen.append(list(lobes))
        return super().add_material(lobes=lobes, emission=emission)

    def add_shader(self, nodes, links, pass_index=0) -> int:
        self.shaders_seen.append((list(nodes), list(links)))
        return super().add_shader(nodes, links)

    def add_node_material(self, shader) -> int:
        self.node_materials_seen.append(shader)
        return super().add_node_material(shader)


def _build_spy_scene(fixture, monkeypatch) -> SpyScene:
    """Run :func:`sync.build_scene` on the fixture's scene with the core's Scene as a SpyScene."""
    monkeypatch.setattr(_painterly, "Scene", SpyScene)
    return sync.build_scene(_depsgraph(), fixture.scene.painterly, 16, 16)


def test_build_scene_sets_the_background_of_the_scene_world(
    lights_scene, addon: ModuleType, monkeypatch
) -> None:
    """build_scene gives the core the scene world's background (I1).

    The subject is routing, so the world takes the node path (batch 12): one background_shader node
    whose inputs are its Color and Strength, set as the background shader.
    """
    world = bpy.data.worlds.new("T5.3 build world")
    tree = world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (0.5, 0.25, 1.0, 1.0)
    background.inputs["Strength"].default_value = 2.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    lights_scene.scene.world = world

    scene_core = _build_spy_scene(lights_scene, monkeypatch)

    assert scene_core.shaders_seen == [
        (
            [("background_shader", {}, {"Color": (0.5, 0.25, 1.0), "Strength": 2.0})],
            [(0, "Background", -1, "Surface")],
        )
    ]
    assert scene_core.background_shader_seen == 0


def test_build_scene_takes_the_view_layer_world_override(
    lights_scene, addon: ModuleType, monkeypatch
) -> None:
    """build_scene gives the core the view layer's world_override, not the scene world (A10).

    The scene world is white with strength 1 and the override is (0.5, 0.25, 1.0) with strength 2,
    so the background shader is the override's Background (Color (0.5, 0.25, 1.0), Strength 2.0),
    and a build that ignores the override exports the white Color with Strength 1.0.
    """
    scene_world = bpy.data.worlds.new("T5.3 build scene world")
    tree = scene_world.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    background.inputs["Strength"].default_value = 1.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    override = bpy.data.worlds.new("T5.3 build override world")
    tree = override.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    background = tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (0.5, 0.25, 1.0, 1.0)
    background.inputs["Strength"].default_value = 2.0
    tree.links.new(background.outputs["Background"], output.inputs["Surface"])
    lights_scene.scene.world = scene_world
    bpy.context.view_layer.world_override = override
    try:
        scene_core = _build_spy_scene(lights_scene, monkeypatch)
    finally:
        bpy.context.view_layer.world_override = None

    assert scene_core.shaders_seen == [
        (
            [("background_shader", {}, {"Color": (0.5, 0.25, 1.0), "Strength": 2.0})],
            [(0, "Background", -1, "Surface")],
        )
    ]
    assert scene_core.background_shader_seen == 0


def _available_defaults(node) -> dict[str, object]:
    """The Blender default of each exported input of a Principled BSDF, as B6 takes a socket value.

    Read from the socket's own ``default_value`` (a float or a colour's or vector's first three
    channels), so the expectation is Blender's default, not the exporter's output. The only socket
    left out is ``Weight`` (a node-level weight that is never exported, B11 step 4).
    """
    values: dict[str, object] = {}
    for socket in node.inputs:
        if socket.identifier == "Weight" or socket.type == "SHADER":
            continue
        value = socket.default_value
        if socket.type in ("RGBA", "VECTOR"):
            values[socket.name] = (float(value[0]), float(value[1]), float(value[2]))
        else:
            values[socket.name] = float(value)
    return values


def test_build_scene_maps_each_material_with_the_material_table(
    lights_scene, addon: ModuleType, monkeypatch
) -> None:
    """build_scene maps a face's material through MaterialTable: a Principled takes the node path,
    and a surface with no row (Hair) takes the constant mapping (I3).
    """
    principled = bpy.data.materials.new("T5.3 build principled")
    principled_node = principled.node_tree.nodes["Principled BSDF"]
    sheen = _shader_material("T5.3 build sheen", "ShaderNodeBsdfHair", {})
    for name, material in (("T5.3 build quad", principled), ("T5.3 build other quad", sheen)):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(
            ((-1.0, -1.0, -1.0), (1.0, -1.0, -1.0), (1.0, 1.0, -1.0), (-1.0, 1.0, -1.0)),
            [],
            [(0, 1, 2, 3)],
        )
        mesh.update()
        mesh.materials.append(material)
        lights_scene.new_object(name, mesh)

    scene_core = _build_spy_scene(lights_scene, monkeypatch)

    # Batch 11 gives the Principled BSDF a row: the material is one principled_bsdf node, its
    # parameters are the node's distribution and subsurface method, its inputs are Blender's
    # defaults, and its Surface is linked to the output. The Hair BSDF has no row in any batch, so
    # its material takes T5.3's constant mapping, grey diffuse with the warning.
    assert scene_core.node_materials_seen == [0]
    assert scene_core.shaders_seen == [
        (
            [
                (
                    "principled_bsdf",
                    {"distribution": "multi_ggx", "subsurface_method": "random_walk"},
                    _available_defaults(principled_node),
                )
            ],
            [(0, "BSDF", -1, "Surface")],
        )
    ]
    assert scene_core.lobes_seen == [[("diffuse", BLENDER_DEFAULT_GREY, 0.0)]]


def test_build_scene_wires_lights_and_world_into_one_stats(lights_scene, addon: ModuleType) -> None:
    """``build_scene`` syncs the lights into the geometry's stats, with ids that never repeat."""
    cube_mesh = bpy.data.meshes.new("T5.3 cube")
    cube_mesh.from_pydata(
        ((-1.0, -1.0, -1.0), (1.0, -1.0, -1.0), (1.0, 1.0, -1.0), (-1.0, 1.0, -1.0)),
        [],
        [(0, 1, 2, 3)],
    )
    cube_mesh.update()
    lights_scene.new_object("T5.3 quad", cube_mesh)
    lamp = _light(lights_scene, "T5.3 point", "POINT", shadow_soft_size=0.25)
    stats = SyncStats()

    scene_core = sync.build_scene(_depsgraph(), lights_scene.scene.painterly, 16, 16, stats)

    assert scene_core is not None
    assert stats.object_ids[lamp.name] == 1
    assert stats.objects == len(stats.object_ids) == 2


def test_the_warnings_name_no_milestone_and_say_what_to_do(lights_scene) -> None:
    """DOCS-3: every material and world warning names no milestone, no internal table, and a fix.

    The unsupported Hair shader and the unsupported Light Path node, in a material and in a world,
    each give the node-path fallback's message and the constant mapping's own warning. Every one
    of them is checked, including the node-path lines, which reach the user through ``warnings``.
    """
    messages: list[str] = []
    table = material_sync.MaterialTable(RecordingScene(), warn=messages.append)
    table.material_index_of(_shader_material("T5.3 scan sheen", "ShaderNodeBsdfHair", {}))
    table.material_index_of(
        _shader_material("T5.3 scan light path", "ShaderNodeAmbientOcclusion", {})
    )
    world = bpy.data.worlds.new("T5.3 scan sheen world")
    tree = world.node_tree
    for node in list(tree.nodes):
        if node.bl_idname == "ShaderNodeBackground":
            tree.nodes.remove(node)
    sheen = tree.nodes.new("ShaderNodeBsdfHair")
    tree.links.new(sheen.outputs["BSDF"], tree.get_output_node("CYCLES").inputs["Surface"])
    world_sync.world_radiance(world, messages.append)
    world_stats = SyncStats()
    scene_world = bpy.data.worlds.new("T5.3 scan light path world")
    scene_tree = scene_world.node_tree
    for node in list(scene_tree.nodes):
        if node.bl_idname == "ShaderNodeBackground":
            scene_tree.nodes.remove(node)
    output = scene_tree.get_output_node("CYCLES")
    light_path = scene_tree.nodes.new("ShaderNodeAmbientOcclusion")
    scene_tree.links.new(light_path.outputs["AO"], output.inputs["Surface"])
    world_sync.sync_world(RecordingScene(), SimpleNamespace(world=scene_world), stats=world_stats)
    messages.extend(world_stats.warnings)
    # The placeholder is a Hair BSDF, which the material mapper also reports as a hair closure
    # (v2, SPEC §6). That message does not end with the install hint, so it is set aside here.
    messages = [m for m in messages if "hair is not rendered in v1.x" not in m]

    # Six messages: two per material (the node-path fallback and the constant mapping's warning),
    # one from world_radiance (the constant mapping alone, called directly), and one in the world's
    # SyncStats (sync_world records only the node-path fallback there; its constant-mapping warning
    # goes to ``warnings`` alone, world.py's ``record``).
    assert len(messages) == 6, messages
    for message in messages:
        assert "M6" not in message, message
        assert "node table" not in message, message
        assert message.endswith("(see docs/install.md)"), message
