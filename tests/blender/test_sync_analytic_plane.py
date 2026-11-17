# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The analytic plane object (V1X-EXACT-03, SPEC §5, §6): a mesh object with ``shape`` PLANE.

These tests need ``bpy``: the object, its normal, offset, location and material are Blender's own
data, set through the bpy API as an artist's panel would set them. The core is a recording stand-in,
so each test reads what the sync asked it for: the normal, offset and material of ``add_plane``, and
whether any ``add_mesh`` or ``add_sphere`` call happened.

The plane is ``n.p + d = 0``. A typed normal of length 1 is passed as it is; any other normal is
divided by its length, and ``d`` by the same length, so the plane is the same set of points.
"""

from __future__ import annotations

from types import ModuleType

import bmesh
import bpy
import pytest

from painterly import sync

# The six planes of the reference scene (SPEC §9, rows 3-8): normal and d, as the table types them.
SPEC_9_PLANES = (
    ((-1.0, 0.0, 0.0), 2.5),
    ((0.0, 0.0, 1.0), 5.5),
    ((0.0, 1.0, 0.0), 2.75),
    ((0.0, -1.0, 0.0), 2.75),
    ((1.0, 0.0, 0.0), 3.0),
    ((0.0, 0.0, -1.0), 0.5),
)


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records the calls the geometry sync makes."""

    def __init__(self) -> None:
        self.materials: list[dict[str, object]] = []
        self.planes: list[dict[str, object]] = []
        self.spheres: list[dict[str, object]] = []
        self.meshes: list[dict[str, object]] = []
        self.objects: list[dict[str, object]] = []

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.materials.append({"lobes": lobes, "emission": emission})
        return len(self.materials) - 1

    def add_plane(self, normal, d, material, object_id=-1) -> int:
        self.planes.append({"normal": normal, "d": d, "material": material, "object_id": object_id})
        return len(self.planes) - 1

    def add_sphere(
        self, center, radius, material, intersection="ghost", object_id=-1, spot=None
    ) -> int:
        self.spheres.append({"center": center, "radius": radius, "material": material})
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
        **kwargs,
    ) -> int:
        self.objects.append({"mesh": mesh, "object_id": object_id})
        return len(self.objects) - 1


def _depsgraph():
    """The evaluated dependency graph of the window's scene, after any change to it."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def _cube_mesh(name: str) -> bpy.types.Mesh:
    """A cube's mesh data, built with bmesh so no operator writes into the window's scene."""
    mesh = bpy.data.meshes.new(f"{name} mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


@pytest.fixture()
def plane_scene(addon: ModuleType):
    """A fresh scene as the window's scene, emptied again after the test.

    Yields:
        ``(new_object, material)``: ``new_object(name, data)`` links a new object into the scene
        and ``material`` is a material the test can assign to a slot.
    """
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("EXACT-03 plane")
    window.scene = scene
    before = {name: set(getattr(bpy.data, name)) for name in ("objects", "meshes", "materials")}
    try:
        camera_data = bpy.data.cameras.new("EXACT-03 camera")
        camera = bpy.data.objects.new("EXACT-03 camera", camera_data)
        scene.collection.objects.link(camera)
        scene.camera = camera
        material = bpy.data.materials.new("EXACT-03 material")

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


def _plane_object(
    new_object,
    material,
    normal=(0.0, 0.0, 1.0),
    offset: float = 0.0,
    name: str = "EXACT-03 plane",
) -> bpy.types.Object:
    """A cube object with ``shape`` PLANE, the typed normal and offset, and one material slot."""
    obj = new_object(name, _cube_mesh(name))
    obj.data.materials.append(material)
    obj.painterly.shape = "PLANE"
    obj.painterly.plane_normal = normal
    obj.painterly.plane_offset = offset
    return obj


def _material_index(material) -> int:
    """A mapper that gives the plane's material index 5, and every other material 0."""
    # Compared by name: an evaluated object's slot hands out its own Python wrapper of the material.
    return lambda mat: 5 if mat is not None and mat.name == material.name else 0


def _sync(scene_core: RecordingScene, material) -> None:
    sync.sync_geometry(
        scene_core, _depsgraph(), _material_index(material), sync.geometry.SyncStats()
    )


@pytest.mark.parametrize(("normal", "offset"), SPEC_9_PLANES)
def test_the_six_spec_9_planes_reach_the_core_exactly(plane_scene, normal, offset) -> None:
    """Each of SPEC §9's planes (rows 3-8) is passed to ``add_plane`` bit for bit: unit normals
    are not touched, and the offset is the typed value."""
    new_object, material = plane_scene
    _plane_object(new_object, material, normal=normal, offset=offset)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    (plane,) = scene_core.planes
    assert plane["normal"] == normal
    assert plane["d"] == offset
    assert plane["material"] == 5


def test_a_plane_object_adds_no_mesh_and_no_triangles(plane_scene) -> None:
    """No ``add_mesh``, no ``add_sphere`` and no core object for the plane's cube."""
    new_object, material = plane_scene
    _plane_object(new_object, material)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    assert len(scene_core.planes) == 1
    assert scene_core.meshes == []
    assert scene_core.spheres == []
    assert scene_core.objects == []


def test_the_plane_takes_its_object_id_by_name_and_counts_as_an_object(plane_scene) -> None:
    """The plane is object id 0 in a scene with one object, and the stats count it."""
    new_object, material = plane_scene
    _plane_object(new_object, material)
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, _depsgraph(), _material_index(material), stats)

    assert scene_core.planes[0]["object_id"] == 0
    assert stats.object_ids == {next(iter(stats.object_ids)): 0}


def test_the_zero_normal_is_an_error_that_names_the_object(plane_scene) -> None:
    new_object, material = plane_scene
    _plane_object(new_object, material, normal=(0.0, 0.0, 0.0), name="EXACT-03 zero")

    with pytest.raises(ValueError, match="EXACT-03 zero.*non-zero normal"):
        _sync(RecordingScene(), material)


def test_a_plane_without_a_material_slot_is_an_error_that_names_the_object(plane_scene) -> None:
    new_object, material = plane_scene
    obj = _plane_object(new_object, material, name="EXACT-03 slotless")
    obj.data.materials.clear()

    with pytest.raises(ValueError, match="EXACT-03 slotless.*no material slot"):
        _sync(RecordingScene(), material)


def test_a_normal_of_length_two_is_normalised_and_the_offset_is_scaled(plane_scene) -> None:
    """(0, 0, 2) with d 3.0 is the plane z = -1.5 (2z + 3 = 0): the unit normal (0, 0, 1) and
    d 1.5. The offset is divided by the length, not kept as typed (SPEC §5)."""
    new_object, material = plane_scene
    _plane_object(new_object, material, normal=(0.0, 0.0, 2.0), offset=3.0)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    (plane,) = scene_core.planes
    assert plane["normal"] == (0.0, 0.0, 1.0)
    assert plane["d"] == 1.5


def test_a_non_unit_normal_is_divided_by_its_length_exactly(plane_scene) -> None:
    """(0.3, 0.4, 0) has length 0.5 in double, so it becomes (0.6, 0.8, 0) and d 0.5 becomes 1.0.

    The division is in double, and the expected values are the exact doubles 0.6 and 0.8.
    """
    new_object, material = plane_scene
    _plane_object(new_object, material, normal=(0.3, 0.4, 0.0), offset=0.5)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    (plane,) = scene_core.planes
    assert plane["normal"] == (0.6, 0.8, 0.0)
    assert plane["d"] == 1.0


def test_a_unit_normal_is_passed_as_it_is_not_renormalised(plane_scene) -> None:
    """(0.6, 0.8, 0) has length exactly 1.0 in double, so it is passed through unchanged, and so
    is its offset. Dividing it by its length in float32 would change its bits."""
    new_object, material = plane_scene
    _plane_object(new_object, material, normal=(0.6, 0.8, 0.0), offset=1.45)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    (plane,) = scene_core.planes
    assert plane["normal"] == (0.6, 0.8, 0.0)
    assert plane["d"] == 1.45


def test_the_offset_is_the_decimal_reading_not_float32(plane_scene) -> None:
    """A typed 1.45 is stored as float32 by Blender; the decimal reading (EXACT-01) gives the
    double 1.45, not the float32's 1.4500000476837158."""
    new_object, material = plane_scene
    _plane_object(new_object, material, offset=1.45)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    assert scene_core.planes[0]["d"] == 1.45


def test_the_location_and_rotation_are_ignored(plane_scene) -> None:
    """The plane is given by normal and offset alone: a location and a rotation change nothing."""
    new_object, material = plane_scene
    obj = _plane_object(new_object, material, normal=(0.0, 1.0, 0.0), offset=2.75)
    obj.location = (3.0, -4.0, 5.5)
    obj.rotation_euler = (0.3, 0.7, -1.1)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    (plane,) = scene_core.planes
    assert plane["normal"] == (0.0, 1.0, 0.0)
    assert plane["d"] == 2.75


def test_the_material_is_the_first_slot(plane_scene) -> None:
    """The plane takes the material of its first slot, as a sphere does."""
    new_object, material = plane_scene
    other = bpy.data.materials.new("EXACT-03 other")
    obj = _plane_object(new_object, material)
    obj.data.materials.append(other)
    scene_core = RecordingScene()

    _sync(scene_core, material)

    assert scene_core.planes[0]["material"] == 5
    bpy.data.materials.remove(other)


def test_the_default_shape_is_a_mesh_that_adds_triangles(plane_scene) -> None:
    """A mesh object whose shape is the default MESH is synced as triangles, not as a plane."""
    new_object, material = plane_scene
    obj = new_object("EXACT-03 mesh", _cube_mesh("EXACT-03 mesh"))
    obj.data.materials.append(material)
    assert obj.painterly.shape == "MESH"
    scene_core = RecordingScene()

    _sync(scene_core, material)

    assert scene_core.planes == []
    assert len(scene_core.meshes) == 1
    assert len(scene_core.meshes[0]["triangles"]) > 0
