# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The analytic sphere object (V1X-EXACT-02, SPEC §5, §6): a mesh object with ``shape`` SPHERE.

These tests need ``bpy``: the object, its location, radius and material are Blender's own data, set
through the bpy API as an artist's panel would set them. The core is a recording stand-in, so each
test reads what the sync asked it for: the centre, radius, intersection and material of
``add_sphere``, and whether any ``add_mesh`` call happened.

The expected centre is the typed decimal itself (1.45, -0.75, -4.4), which the decimal reading of
EXACT-01 must return exactly, so the comparisons are ``==`` on doubles, not tolerances.
"""

from __future__ import annotations

from types import ModuleType

import bmesh
import bpy
import pytest

from painterly import sync

# The sphere's location and radius: the values the reference scene's sphere is typed with (SPEC §9).
SPHERE_LOCATION = (1.45, -0.75, -4.4)
SPHERE_RADIUS = 1.05

# The uv sphere's segments and rings. Any mesh works: the sync must ignore it.
UV_SEGMENTS = 16
UV_RINGS = 8


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records the calls the geometry sync makes."""

    def __init__(self) -> None:
        self.materials: list[dict[str, object]] = []
        self.spheres: list[dict[str, object]] = []
        self.meshes: list[dict[str, object]] = []
        self.objects: list[dict[str, object]] = []

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.materials.append({"lobes": lobes, "emission": emission})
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
            }
        )
        return len(self.spheres) - 1

    def add_mesh(
        self,
        vertices,
        triangles,
        tri_material,
        corner_normals=None,
        corner_uvs=None,
        generated=None,
        attributes=None,
        tri_smooth=None,
    ) -> int:
        self.meshes.append({"triangles": triangles, "tri_material": tri_material})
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
        return len(self.objects) - 1


def _depsgraph():
    """The evaluated dependency graph of the window's scene, after any change to it."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def _uv_sphere_mesh(name: str) -> bpy.types.Mesh:
    """A UV sphere's mesh data, built with bmesh so no operator writes into the window's scene."""
    mesh = bpy.data.meshes.new(f"{name} mesh")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=UV_SEGMENTS, v_segments=UV_RINGS, radius=1.0)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


@pytest.fixture()
def sphere_scene(addon: ModuleType):
    """A fresh scene as the window's scene, emptied again after the test.

    Yields:
        ``(new_object, material)``: ``new_object(name, data)`` links a new object into the scene
        and ``material`` is a material the test can assign to a slot.
    """
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("EXACT-02 sphere")
    window.scene = scene
    before = {name: set(getattr(bpy.data, name)) for name in ("objects", "meshes", "materials")}
    try:
        camera_data = bpy.data.cameras.new("EXACT-02 camera")
        camera = bpy.data.objects.new("EXACT-02 camera", camera_data)
        scene.collection.objects.link(camera)
        scene.camera = camera
        material = bpy.data.materials.new("EXACT-02 material")

        def new_object(name: str, data=None) -> bpy.types.Object:
            obj = bpy.data.objects.new(name, data)
            scene.collection.objects.link(obj)
            return obj

        yield new_object, material
    finally:
        window.scene = previous
        bpy.data.scenes.remove(scene)
        for name, created in before.items():
            collection = getattr(bpy.data, name)
            for block in [b for b in collection if b not in created and b.users == 0]:
                collection.remove(block)


def _sphere_object(new_object, material, name: str = "EXACT-02 sphere") -> bpy.types.Object:
    """A UV sphere object with ``shape`` SPHERE, the card's location and radius, and one slot."""
    obj = new_object(name, _uv_sphere_mesh(name))
    obj.data.materials.append(material)
    obj.location = SPHERE_LOCATION
    obj.painterly.shape = "SPHERE"
    obj.painterly.sphere_radius = SPHERE_RADIUS
    return obj


def _material_index(material) -> int:
    """A mapper that gives the sphere's material index 5, and every other material 0."""
    # Compared by name: an evaluated object's slot hands out its own Python wrapper of the material.
    return lambda mat: 5 if mat is not None and mat.name == material.name else 0


def test_the_centre_is_the_typed_location_and_the_radius_the_typed_radius(sphere_scene) -> None:
    """The card's sphere: the centre is the decimal location, the radius the decimal radius.

    ``SPHERE_LOCATION`` is typed in float32 by Blender; the decimal reading (EXACT-01) returns the
    doubles 1.45, -0.75, -4.4 and 1.05 exactly, so the recorded values equal the literals.
    """
    new_object, material = sphere_scene
    _sphere_object(new_object, material)
    scene_core = RecordingScene()

    sync.sync_geometry(
        scene_core, _depsgraph(), _material_index(material), sync.geometry.SyncStats()
    )

    (sphere,) = scene_core.spheres
    assert sphere["center"] == (1.45, -0.75, -4.4)
    assert sphere["radius"] == 1.05


def test_a_sphere_object_adds_no_mesh_and_no_triangles(sphere_scene) -> None:
    """No ``add_mesh``, no triangles, and no core object for the sphere's mesh; the stats agree."""
    new_object, material = sphere_scene
    _sphere_object(new_object, material)
    stats = sync.geometry.SyncStats()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, _depsgraph(), _material_index(material), stats)

    assert scene_core.meshes == []
    assert scene_core.objects == []
    assert stats.meshes == 0
    assert stats.triangles == 0
    assert stats.objects == 1


def test_the_ghost_flag_picks_the_ghost_or_the_exact_test(sphere_scene) -> None:
    """``ghost`` on (the default) is the ghost test; off is the exact test."""
    new_object, material = sphere_scene
    obj = _sphere_object(new_object, material)
    assert obj.painterly.ghost is True
    scene_core = RecordingScene()
    sync.sync_geometry(
        scene_core, _depsgraph(), _material_index(material), sync.geometry.SyncStats()
    )
    assert scene_core.spheres[0]["intersection"] == "ghost"

    obj.painterly.ghost = False
    scene_core = RecordingScene()
    sync.sync_geometry(
        scene_core, _depsgraph(), _material_index(material), sync.geometry.SyncStats()
    )
    assert scene_core.spheres[0]["intersection"] == "exact"


def test_the_material_is_the_first_slot_and_the_object_id_is_by_name(sphere_scene) -> None:
    """The sphere takes the material of its first slot, and the id of its object's name.

    A mesh object synced before it takes id 0, so the sphere takes id 1; the stats key both by name.
    """
    new_object, material = sphere_scene
    cube = new_object("EXACT-02 cube", _uv_sphere_mesh("EXACT-02 cube"))
    _sphere_object(new_object, material)
    stats = sync.geometry.SyncStats()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, _depsgraph(), _material_index(material), stats)

    assert stats.object_ids["EXACT-02 cube"] == 0
    assert stats.object_ids["EXACT-02 sphere"] == 1
    assert scene_core.spheres[0]["object_id"] == 1
    assert scene_core.spheres[0]["material"] == 5
    assert cube.name in stats.object_ids


def test_the_scale_is_ignored_and_the_radius_is_the_typed_value(sphere_scene) -> None:
    """A scale of 2 does not change the radius (the panel says so)."""
    new_object, material = sphere_scene
    obj = _sphere_object(new_object, material)
    obj.scale = (2.0, 2.0, 2.0)
    scene_core = RecordingScene()

    sync.sync_geometry(
        scene_core, _depsgraph(), _material_index(material), sync.geometry.SyncStats()
    )

    assert scene_core.spheres[0]["radius"] == 1.05


def test_a_parent_is_an_error_that_names_the_object(sphere_scene) -> None:
    new_object, material = sphere_scene
    parent = new_object("EXACT-02 parent")
    obj = _sphere_object(new_object, material)
    obj.parent = parent

    with pytest.raises(ValueError, match="EXACT-02 sphere.*must have no parent or constraint"):
        sync.sync_geometry(
            RecordingScene(), _depsgraph(), _material_index(material), sync.geometry.SyncStats()
        )


def test_a_constraint_is_an_error_that_names_the_object(sphere_scene) -> None:
    new_object, material = sphere_scene
    obj = _sphere_object(new_object, material)
    obj.constraints.new("COPY_LOCATION")

    with pytest.raises(ValueError, match="EXACT-02 sphere.*must have no parent or constraint"):
        sync.sync_geometry(
            RecordingScene(), _depsgraph(), _material_index(material), sync.geometry.SyncStats()
        )


def test_a_sphere_without_a_material_slot_is_an_error(sphere_scene) -> None:
    new_object, _material = sphere_scene
    obj = new_object("EXACT-02 bare", _uv_sphere_mesh("EXACT-02 bare"))
    obj.painterly.shape = "SPHERE"
    obj.painterly.sphere_radius = SPHERE_RADIUS

    with pytest.raises(ValueError, match="EXACT-02 bare.*has no material slot"):
        sync.sync_geometry(RecordingScene(), _depsgraph(), lambda mat: 0, sync.geometry.SyncStats())


def test_a_radius_that_is_not_above_zero_is_an_error(sphere_scene) -> None:
    new_object, material = sphere_scene
    obj = _sphere_object(new_object, material)
    obj.painterly.sphere_radius = 0.0

    with pytest.raises(ValueError, match="EXACT-02 sphere.*radius above 0"):
        sync.sync_geometry(
            RecordingScene(), _depsgraph(), _material_index(material), sync.geometry.SyncStats()
        )


def test_the_default_shape_is_a_mesh_that_adds_triangles(sphere_scene) -> None:
    """A mesh object whose shape is the default MESH is synced as triangles, as before."""
    new_object, material = sphere_scene
    obj = new_object("EXACT-02 mesh", _uv_sphere_mesh("EXACT-02 mesh"))
    obj.data.materials.append(material)
    assert obj.painterly.shape == "MESH"
    scene_core = RecordingScene()

    sync.sync_geometry(
        scene_core, _depsgraph(), _material_index(material), sync.geometry.SyncStats()
    )

    assert scene_core.spheres == []
    assert len(scene_core.meshes) == 1
    assert len(scene_core.meshes[0]["triangles"]) > 0
