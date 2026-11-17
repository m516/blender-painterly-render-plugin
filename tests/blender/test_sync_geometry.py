"""The Blender-scene geometry sync (T5.2): ``Depsgraph.object_instances`` → core meshes.

These tests need ``bpy`` (``make env-blender``), because everything they check is Blender's own
data: the instance iteration, the evaluated meshes, and the arrays ``foreach_get`` reads. The
core scene is a recording stand-in (``_painterly.Scene`` has no getters), except in the two tests
that hand the exported arrays to the real binding, which is the check that the dtypes and shapes
are the ones ``add_mesh``/``add_object`` accept (``_painterly.pyi``).

Every expectation is read from Blender, not written down as a number: the triangle count of an
evaluated mesh, its vertex coordinates, its per-triangle material indices, and its corner normals
gathered through the triangles' loops. The one number the file states is the grid's size, which
is the card's 1M triangles.

The scene under test is a fresh scene made by the ``geometry_scene`` fixture, because the add-on
fixture's session scene holds Blender's default cube and camera; it is removed again afterwards,
with the datablocks the test made.
"""

from __future__ import annotations

import warnings
from types import ModuleType

import _painterly
import bpy
import numpy as np
import pytest
from painterly.sync.geometry import cycles_hash_string, cycles_hash_uint2

from painterly import sync

# A cube's eight corners and six quads, so a test's mesh is Blender's own data, built without an
# operator (which would write into the window's active scene and collection).
CUBE_VERTICES = (
    (-1.0, -1.0, -1.0),
    (1.0, -1.0, -1.0),
    (1.0, 1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, 1.0),
    (1.0, 1.0, 1.0),
    (-1.0, 1.0, 1.0),
)
CUBE_FACES = (
    (0, 1, 2, 3),
    (4, 5, 6, 7),
    (0, 1, 5, 4),
    (1, 2, 6, 5),
    (2, 3, 7, 6),
    (3, 0, 4, 7),
)

# The subdivision levels of the modifier test: the evaluated mesh has more triangles than the base
# plane, and the test compares with the evaluated mesh's own count, not with a number here.
SUBSURF_LEVELS = 2

# The performance test's grid: GRID_COLUMNS × GRID_ROWS quads, two triangles each, which is the
# card's 1M triangles (1000 · 500 · 2).
GRID_COLUMNS = 1000
GRID_ROWS = 500
GRID_TRIANGLES = 2 * GRID_COLUMNS * GRID_ROWS

# The probe of TQ.6 A3: this many linked bevelled curves share one datablock. The old key exported
# each one (200 ``add_mesh`` calls), and the sync now exports the shared mesh once.
CURVE_PROBE_COUNT = 200

# The linked duplicates of the card's curve test: one ``add_mesh`` for all of them.
LINKED_DUPLICATES = 3

# The bevel depth of the test curves, in Blender units; any positive depth makes a bevelled tube.
BEVEL_DEPTH = 0.1

# The collection-instance test's offsets. They are binary fractions, so the instanced object's
# world translation, the instancer's plus the object's own, is exact in float32.
INSTANCER_LOCATION = (3.0, -4.0, 1.0)
INSTANCED_LOCATION = (0.5, 0.0, 0.0)

# The Blender object types that the sync skips with a warning, each with its warning's name.
UNSUPPORTED_NAMES = {"CURVES": "hair", "POINTCLOUD": "point cloud", "VOLUME": "volume"}

# The hair objects of the skip-warning test. Two of them show that the warning names one object
# and is still emitted once per type; the point cloud and the volume are one object each.
HAIR_OBJECTS = 2


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records every call and its arguments."""

    def __init__(self) -> None:
        self.meshes: list[dict[str, object]] = []
        self.objects: list[dict[str, object]] = []
        self.materials: list[dict[str, object]] = []

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        self.materials.append({"lobes": lobes, "emission": emission})
        return len(self.materials) - 1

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
        self.meshes.append(
            {
                "vertices": vertices,
                "triangles": triangles,
                "tri_material": tri_material,
                "corner_normals": corner_normals,
                "corner_uvs": corner_uvs,
                "generated": generated,
                "attributes": attributes,
                "tri_smooth": tri_smooth,
            }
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
            {
                "mesh": mesh,
                "object_to_world": object_to_world,
                "object_id": object_id,
                "color": color,
                "alpha": alpha,
                "pass_index": pass_index,
                "random_id": random_id,
            }
        )
        return object_id


def _depsgraph():
    """The evaluated dependency graph of the current frame, after any change to the scene."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def _instance_names(depsgraph) -> list[str]:
    """The ``Object.name`` of every entry, in ``object_instances`` order."""
    return [inst.object.name for inst in depsgraph.object_instances]


def _evaluated_mesh(obj, depsgraph):
    """The evaluated mesh of ``obj``, with its loop triangles computed."""
    mesh = obj.evaluated_get(depsgraph).data
    mesh.calc_loop_triangles()
    return mesh


@pytest.fixture()
def geometry_scene(addon: ModuleType):
    """A fresh scene as the window's scene, with a camera, emptied again after the test.

    ``bpy.context.evaluated_depsgraph_get()`` evaluates the window's scene, so the fixture makes
    its scene the window's and restores the previous one afterwards. It also removes every
    datablock the test created, so the session's shared ``bpy.data`` does not grow.

    Yields:
        A function ``mesh_object(name, mesh=None, material=None) -> Object`` that links a new
        object into the scene's collection.
    """
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("T5.2 geometry")
    window.scene = scene
    before = {
        name: set(getattr(bpy.data, name))
        for name in (
            "objects",
            "meshes",
            "curves",
            "materials",
            "collections",
            "hair_curves",
            "pointclouds",
            "volumes",
        )
    }
    try:
        camera_data = bpy.data.cameras.new("T5.2 camera")
        camera = bpy.data.objects.new("T5.2 camera", camera_data)
        scene.collection.objects.link(camera)
        scene.camera = camera

        def new_object(name: str, data=None) -> bpy.types.Object:
            obj = bpy.data.objects.new(name, data)
            scene.collection.objects.link(obj)
            return obj

        yield new_object
    finally:
        window.scene = previous
        bpy.data.scenes.remove(scene)
        for name, created in before.items():
            collection = getattr(bpy.data, name)
            for block in [b for b in collection if b not in created and b.users == 0]:
                collection.remove(block)


def _cube_object(new_object, name: str) -> bpy.types.Object:
    """A new object of the test cube mesh, named ``name``."""
    mesh = bpy.data.meshes.new(f"{name} mesh")
    mesh.from_pydata(CUBE_VERTICES, [], CUBE_FACES)
    mesh.update()
    return new_object(name, mesh)


def test_every_foreach_get_reads_its_card_dtype(geometry_scene, monkeypatch) -> None:
    """Each attribute is read with the exact dtype card T5.2 step 4 gives it.

    A wrong dtype takes Blender's slow per-element path without any visible error, so this test
    records the dtype of every read the sync makes, through the one helper they all go through.
    The triangle indices must be uint32 read straight into the array that is delivered.
    """
    _cube_object(geometry_scene, "T5.2 cube")
    depsgraph = _depsgraph()
    recorded: list[tuple[str, np.dtype]] = []
    original = sync.geometry._foreach_get

    def recording(collection, attribute: str, array: np.ndarray) -> None:
        recorded.append((attribute, array.dtype))
        original(collection, attribute, array)

    monkeypatch.setattr(sync.geometry, "_foreach_get", recording)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    expected = {
        "co": np.float32,
        "loops": np.uint32,
        "vertices": np.uint32,
        "material_index": np.int32,
        "use_smooth": np.bool_,
        "vector": np.float32,
    }
    assert sorted(attribute for attribute, _ in recorded) == sorted(expected)
    for attribute, dtype in recorded:
        assert dtype == expected[attribute], attribute
    (exported,) = scene_core.meshes
    assert exported["triangles"].dtype == np.uint32


def test_a_cube_and_two_linked_duplicates_share_one_mesh(geometry_scene) -> None:
    """Three objects of one mesh data are 3 objects and 1 ``add_mesh``, ids 0, 1 and 2.

    The ids are the instance order of ``depsgraph.object_instances``, which the test reads from
    the depsgraph itself.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    first = geometry_scene("T5.2 duplicate 1", cube.data)
    second = geometry_scene("T5.2 duplicate 2", cube.data)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    assert len(scene_core.meshes) == 1
    assert len(scene_core.objects) == 3
    assert stats.objects == 3
    assert stats.meshes == 1
    assert stats.triangles == len(_evaluated_mesh(cube, depsgraph).loop_triangles)
    assert list(stats.object_ids.values()) == [0, 1, 2]
    assert set(stats.object_ids) == {cube.name, first.name, second.name}
    # The instance order of the depsgraph, which is the order the ids follow.
    order = [name for name in _instance_names(depsgraph) if name in stats.object_ids]
    assert [stats.object_ids[name] for name in order] == [0, 1, 2]
    # Every object references the one mesh, and every object id is passed explicitly.
    assert {entry["mesh"] for entry in scene_core.objects} == {0}
    assert [entry["object_id"] for entry in scene_core.objects] == [0, 1, 2]


def test_the_exported_arrays_are_the_core_dtypes_and_shapes(geometry_scene) -> None:
    """``add_mesh`` receives float32 (V,3), uint32 (T,3), int32 (T,) and float32 (T,3,3).

    The dtypes are the ones ``_painterly.pyi`` states; a different one (even a signed integer
    where the core wants unsigned) takes Blender's slow per-element ``foreach_get`` path.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    depsgraph = _depsgraph()
    mesh = _evaluated_mesh(cube, depsgraph)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    vertex_count = len(mesh.vertices)
    triangle_count = len(mesh.loop_triangles)
    expected = {
        "vertices": (np.float32, (vertex_count, 3)),
        "triangles": (np.uint32, (triangle_count, 3)),
        "tri_material": (np.int32, (triangle_count,)),
        "corner_normals": (np.float32, (triangle_count, 3, 3)),
        "tri_smooth": (np.bool_, (triangle_count,)),
    }
    for name, (dtype, shape) in expected.items():
        array = exported[name]
        assert array.dtype == dtype, name
        assert array.shape == shape, name
        assert array.flags["C_CONTIGUOUS"], name


def test_a_smooth_face_and_a_flat_face_export_their_own_flag(geometry_scene) -> None:
    """Only the first face of a cube is smooth: its two triangles are smooth, the other ten flat.

    The truth is Blender's own: each loop triangle takes the ``use_smooth`` of its face
    (``polygon_index``), and a quad face's two triangles get the same value.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    cube.data.attributes["sharp_face"].data[0].value = False
    depsgraph = _depsgraph()
    mesh = _evaluated_mesh(cube, depsgraph)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    expected = [mesh.polygons[tri.polygon_index].use_smooth for tri in mesh.loop_triangles]
    assert exported["tri_smooth"].tolist() == expected
    assert expected.count(True) == 2


def test_an_all_smooth_mesh_exports_all_ones(geometry_scene) -> None:
    """Every face smooth: every triangle is smooth, the array is (T,) bool of ones."""
    cube = _cube_object(geometry_scene, "T5.2 cube")
    for face in cube.data.attributes["sharp_face"].data:
        face.value = False
    depsgraph = _depsgraph()
    triangle_count = len(_evaluated_mesh(cube, depsgraph).loop_triangles)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    assert exported["tri_smooth"].dtype == np.bool_
    assert exported["tri_smooth"].shape == (triangle_count,)
    assert exported["tri_smooth"].all()


def test_the_binding_checks_the_smooth_flag() -> None:
    """``add_mesh``'s ``tri_smooth``: a (T,) bool or uint8 array; a flag needs corner normals.

    A wrong rank or dtype is a TypeError and a wrong length a ValueError (``_painterly.pyi``).
    """
    scene = _painterly.Scene()
    vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32)
    triangles = np.array([[0, 1, 2]], dtype=np.uint32)
    materials = np.zeros(1, dtype=np.int32)
    normals = np.tile(np.array([0, 0, 1], dtype=np.float32), (1, 3, 1))
    with pytest.raises(ValueError):
        scene.add_mesh(vertices, triangles, materials, tri_smooth=np.array([True]))
    with pytest.raises(ValueError):
        scene.add_mesh(vertices, triangles, materials, normals, tri_smooth=np.array([True, False]))
    with pytest.raises(TypeError):
        scene.add_mesh(vertices, triangles, materials, normals, tri_smooth=np.array([1.0]))
    with pytest.raises(TypeError):
        scene.add_mesh(
            vertices, triangles, materials, normals, tri_smooth=np.ones((1, 1), np.uint8)
        )
    assert scene.add_mesh(vertices, triangles, materials, normals, tri_smooth=np.array([True])) == 0
    assert (
        scene.add_mesh(vertices, triangles, materials, normals, tri_smooth=np.array([7], np.uint8))
        == 1
    )


def test_the_exported_vertices_and_triangles_are_the_meshs_own(geometry_scene) -> None:
    """The arrays are the evaluated mesh's ``co`` and ``loop_triangles``, element for element."""
    cube = _cube_object(geometry_scene, "T5.2 cube")
    cube.rotation_euler = (0.3, -0.4, 0.5)
    depsgraph = _depsgraph()
    mesh = _evaluated_mesh(cube, depsgraph)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    vertices = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", vertices)
    indices = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", indices)
    assert np.array_equal(exported["vertices"], vertices.reshape(-1, 3))
    assert np.array_equal(exported["triangles"], indices.astype(np.uint32).reshape(-1, 3))


def test_the_corner_normals_are_gathered_through_the_triangles_loops(geometry_scene) -> None:
    """``corner_normals`` is each triangle corner's per-loop normal, in triangle order."""
    cube = _cube_object(geometry_scene, "T5.2 cube")
    depsgraph = _depsgraph()
    mesh = _evaluated_mesh(cube, depsgraph)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    loops = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("loops", loops)
    normals = np.empty(len(mesh.corner_normals) * 3, dtype=np.float32)
    mesh.corner_normals.foreach_get("vector", normals)
    expected = normals.reshape(-1, 3)[loops].reshape(-1, 3, 3)
    assert np.array_equal(exported["corner_normals"], expected)


def test_the_object_transform_is_the_instances_matrix_world(geometry_scene) -> None:
    """``add_object`` gets the instance's ``matrix_world`` as float32 (4, 4), row-major."""
    cube = _cube_object(geometry_scene, "T5.2 cube")
    cube.location = (1.0, 2.0, -3.0)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (entry,) = scene_core.objects
    transform = entry["object_to_world"]
    assert transform.dtype == np.float32
    assert transform.shape == (4, 4)
    assert transform.flags["C_CONTIGUOUS"]
    # The translation column is the object's location; the rest is its identity rotation.
    assert np.array_equal(transform[:3, 3], np.array(cube.location, dtype=np.float32))
    assert np.array_equal(transform[:3, :3], np.eye(3, dtype=np.float32))


def test_a_collection_instanced_twice_gives_two_distinct_instance_keys(geometry_scene) -> None:
    """Two instancers of one collection give two keys: ``(parent, object, persistent id)``.

    Both instances share the object name, so the parent is what tells them apart, as Cycles'
    ``ObjectKey`` does (``blender/id_map.h``).
    """
    collection = bpy.data.collections.new("T5.2 instanced")
    instanced = _cube_object(geometry_scene, "T5.2 instanced cube")
    # The instanced object lives in the instanced collection only, as a collection instance's
    # content does; the instancers are empty objects in the scene.
    bpy.context.scene.collection.objects.unlink(instanced)
    collection.objects.link(instanced)
    bpy.context.scene.collection.children.link(collection)
    instancers = []
    for name in ("T5.2 instancer 1", "T5.2 instancer 2"):
        instancer = geometry_scene(name, None)
        instancer.instance_type = "COLLECTION"
        instancer.instance_collection = collection
        instancers.append(instancer)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    keys = [key for key in stats.object_ids if isinstance(key, tuple)]
    assert len(keys) == 2
    assert keys[0] != keys[1]
    # The keys are the depsgraph's own instances, in its order: parent, object and persistent id.
    assert keys == [
        (instance.parent.name, instanced.name, tuple(instance.persistent_id))
        for instance in depsgraph.object_instances
        if instance.is_instance
    ]
    assert [key[0] for key in keys] == [instancer.name for instancer in instancers]
    # Both instances share the instanced object's mesh, so the mesh is exported once.
    assert stats.meshes == 1
    assert len(scene_core.meshes) == 1


def test_a_modifier_evaluated_mesh_exports_its_evaluated_triangle_count(geometry_scene) -> None:
    """The sync exports the modifier's mesh, not the original: the count is the evaluated one."""
    mesh = bpy.data.meshes.new("T5.2 plane mesh")
    mesh.from_pydata(
        ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)), [], [(0, 1, 2, 3)]
    )
    mesh.update()
    plane = geometry_scene("T5.2 plane", mesh)
    modifier = plane.modifiers.new("subdivision", "SUBSURF")
    modifier.levels = SUBSURF_LEVELS
    modifier.render_levels = SUBSURF_LEVELS
    depsgraph = _depsgraph()
    evaluated = _evaluated_mesh(plane, depsgraph)
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    mesh.calc_loop_triangles()
    base_triangles = len(mesh.loop_triangles)
    evaluated_triangles = len(evaluated.loop_triangles)
    assert evaluated_triangles > base_triangles
    assert stats.triangles == evaluated_triangles
    assert scene_core.meshes[0]["vertices"].shape == (len(evaluated.vertices), 3)


def test_materials_map_per_slot(geometry_scene) -> None:
    """Each triangle's slot index becomes that slot's material, through ``material_index_of``."""
    cube = _cube_object(geometry_scene, "T5.2 cube")
    red = bpy.data.materials.new("T5.2 red")
    blue = bpy.data.materials.new("T5.2 blue")
    cube.data.materials.append(red)
    cube.data.materials.append(blue)
    # One face on the second slot: the cube's 12 triangles then have both material indices.
    cube.data.polygons[0].material_index = 1
    depsgraph = _depsgraph()
    mesh = _evaluated_mesh(cube, depsgraph)
    scene_core = RecordingScene()
    scene_indices = {red.name: 10, blue.name: 20}
    calls: list[bpy.types.Material] = []

    def material_index_of(material) -> int:
        calls.append(material)
        return scene_indices[material.name]

    sync.sync_geometry(scene_core, depsgraph, material_index_of, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    slots = np.empty(len(mesh.loop_triangles), dtype=np.int32)
    mesh.loop_triangles.foreach_get("material_index", slots)
    expected = np.array(
        [scene_indices[slot.material.name] for slot in cube.material_slots], dtype=np.int32
    )[slots]
    assert np.array_equal(exported["tri_material"], expected)
    assert set(np.unique(expected)) == {10, 20}
    # One call per slot, so a caching mapper (T5.3's MaterialTable) is asked once per material.
    assert sorted(call.name for call in calls) == sorted([red.name, blue.name])


def test_a_curve_is_exported_through_to_mesh(geometry_scene) -> None:
    """A curve is one object, exported from ``to_mesh``, and its mesh is released again.

    Blender yields the bevel's mesh as a second, ``is_instance`` entry of the same object; that
    entry is not visible on its own, so the object is exported once, not twice.
    """
    curve = bpy.data.curves.new("T5.2 curve", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = 0.1
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(1)
    for index, point in enumerate(spline.bezier_points):
        point.co = (float(index), 0.0, 0.0)
        point.handle_left_type = "AUTO"
        point.handle_right_type = "AUTO"
    geometry_scene("T5.2 curve", curve)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    assert stats.objects == 1
    assert stats.meshes == 1
    assert stats.triangles > 0
    assert scene_core.meshes[0]["triangles"].shape[0] == stats.triangles


def test_an_object_hidden_from_the_render_is_skipped(geometry_scene) -> None:
    """``hide_render`` and ``hide_viewport`` objects are not exported.

    ``hide_render`` is the render's own switch and is checked explicitly, because
    ``Object.visible_get`` reports the viewport's visibility, not the render's.
    """
    visible = _cube_object(geometry_scene, "T5.2 visible")
    hidden = _cube_object(geometry_scene, "T5.2 hide render")
    hidden.hide_render = True
    hidden_viewport = _cube_object(geometry_scene, "T5.2 hide viewport")
    hidden_viewport.hide_viewport = True
    depsgraph = _depsgraph()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(RecordingScene(), depsgraph, lambda material: 0, stats)

    assert set(stats.object_ids) == {visible.name}


def test_an_instance_of_a_hidden_instancer_is_skipped(geometry_scene) -> None:
    """A collection instance of an instancer hidden from the render is not exported.

    The render depsgraph leaves such an instance out itself; a viewport depsgraph does not, so
    the sync checks the parent's ``hide_render`` as well (Cycles combines the two visibilities,
    ``blender/object.cpp``).
    """
    collection = bpy.data.collections.new("T5.2 instanced")
    instanced = _cube_object(geometry_scene, "T5.2 instanced cube")
    bpy.context.scene.collection.objects.unlink(instanced)
    collection.objects.link(instanced)
    bpy.context.scene.collection.children.link(collection)
    visible_instancer = geometry_scene("T5.2 visible instancer", None)
    visible_instancer.instance_type = "COLLECTION"
    visible_instancer.instance_collection = collection
    hidden_instancer = geometry_scene("T5.2 hidden instancer", None)
    hidden_instancer.instance_type = "COLLECTION"
    hidden_instancer.instance_collection = collection
    hidden_instancer.hide_render = True
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(RecordingScene(), _depsgraph(), lambda material: 0, stats)

    assert [key[0] for key in stats.object_ids if isinstance(key, tuple)] == [
        visible_instancer.name
    ]


def test_the_object_id_counter_continues_from_the_stats_it_is_given(geometry_scene) -> None:
    """The counter is ``len(stats.object_ids)``, so T5.3's lights continue it without a repeat."""
    cube = _cube_object(geometry_scene, "T5.2 cube")
    stats = sync.geometry.SyncStats(object_ids={"T5.1 camera": 0})
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, _depsgraph(), lambda material: 0, stats)

    assert stats.object_ids[cube.name] == 1
    assert scene_core.objects[0]["object_id"] == 1


def test_a_repeated_object_key_is_an_error(geometry_scene) -> None:
    """A key that is already in the stats would give two objects one id, so it raises."""
    _cube_object(geometry_scene, "T5.2 cube")
    stats = sync.geometry.SyncStats(object_ids={"T5.2 cube": 0})

    with pytest.raises(ValueError, match="synced twice"):
        sync.sync_geometry(RecordingScene(), _depsgraph(), lambda material: 0, stats)


def test_object_key_is_the_name_or_the_parent_object_and_persistent_id() -> None:
    """A real object is its name; an instance is the Cycles ``ObjectKey`` triple."""
    parent = type("Object", (), {"name": "T5.2 instancer"})()
    obj = type("Object", (), {"name": "T5.2 instanced cube"})()
    real = type("Instance", (), {"is_instance": False, "object": obj, "parent": None})()
    duplicate = type(
        "Instance",
        (),
        {"is_instance": True, "object": obj, "parent": parent, "persistent_id": (0, 1, 2)},
    )()

    assert sync.geometry.object_key(real) == "T5.2 instanced cube"
    assert sync.geometry.object_key(duplicate) == (
        "T5.2 instancer",
        "T5.2 instanced cube",
        (0, 1, 2),
    )


def test_build_scene_fills_the_stats_it_is_given(geometry_scene) -> None:
    """``build_scene``'s optional out-parameter carries the object ids, through the real binding.

    The real ``_painterly.Scene.add_mesh`` rejects a wrong dtype, so this is also the check that
    the exported arrays are the contract's.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    geometry_scene("T5.2 duplicate", cube.data)
    depsgraph = _depsgraph()
    settings = bpy.context.scene.painterly
    stats = sync.geometry.SyncStats()

    core_scene = sync.build_scene(depsgraph, settings, 32, 32, stats)

    assert isinstance(core_scene, _painterly.Scene)
    assert stats.objects == 2
    assert stats.meshes == 1
    assert stats.triangles == len(_evaluated_mesh(cube, depsgraph).loop_triangles)
    assert list(stats.object_ids.values()) == [0, 1]


def test_build_scene_without_stats_still_returns_only_the_scene(geometry_scene) -> None:
    """The render loop passes no stats and still gets a core scene; ``session.py`` is unchanged."""
    _cube_object(geometry_scene, "T5.2 cube")

    core_scene = sync.build_scene(_depsgraph(), bpy.context.scene.painterly, 32, 32)

    assert isinstance(core_scene, _painterly.Scene)


def test_the_provisional_material_mapper_adds_one_grey_material() -> None:
    """Until T5.3, every material is the same Blender-grey diffuse material, added once."""
    scene_core = RecordingScene()
    material_index_of = sync.provisional_material_index_of(scene_core)
    first = bpy.data.materials.new("T5.2 first")
    second = bpy.data.materials.new("T5.2 second")
    try:
        assert material_index_of(first) == material_index_of(second) == 0
    finally:
        bpy.data.materials.remove(first)
        bpy.data.materials.remove(second)

    assert scene_core.materials == [
        {"lobes": [("diffuse", sync.DEFAULT_GREY, 0.0)], "emission": (0.0, 0.0, 0.0)}
    ]


def _grid_mesh(columns: int, rows: int) -> bpy.types.Mesh:
    """A (columns × rows)-quad grid mesh in the XY plane, built with ``foreach_set``.

    The quads are written directly, without an operator, so the test does not depend on a
    window's active object and takes the mesh-building time out of the measurement.

    Args:
        columns: the number of quads along X.
        rows: the number of quads along Y.

    Returns:
        A mesh with ``columns · rows`` quads, which triangulate to twice that many triangles.
    """
    mesh = bpy.data.meshes.new(f"T5.2 {columns}x{rows} grid")
    vertex_count = (columns + 1) * (rows + 1)
    x, y = np.meshgrid(
        np.arange(columns + 1, dtype=np.float32),
        np.arange(rows + 1, dtype=np.float32),
        indexing="xy",
    )
    coordinates = np.stack(
        [x.ravel(), y.ravel(), np.zeros(vertex_count, dtype=np.float32)], axis=1
    ).astype(np.float32)
    mesh.vertices.add(vertex_count)
    mesh.vertices.foreach_set("co", coordinates.ravel())

    columns_index, rows_index = np.meshgrid(
        np.arange(columns, dtype=np.int32), np.arange(rows, dtype=np.int32), indexing="xy"
    )
    lower_left = (rows_index * (columns + 1) + columns_index).ravel()
    corners = np.stack(
        [lower_left, lower_left + 1, lower_left + columns + 2, lower_left + columns + 1], axis=1
    ).astype(np.int32)
    mesh.loops.add(4 * columns * rows)
    mesh.loops.foreach_set("vertex_index", corners.ravel())
    mesh.polygons.add(columns * rows)
    mesh.polygons.foreach_set("loop_start", np.arange(0, 4 * columns * rows, 4, dtype=np.int32))
    mesh.polygons.foreach_set("loop_total", np.full(columns * rows, 4, dtype=np.int32))
    mesh.update(calc_edges=True)
    mesh.validate(verbose=False)
    return mesh


@pytest.mark.slow
def test_a_million_triangles_export_in_the_plans_time(geometry_scene) -> None:
    """The plan's 1M-triangle export, with only its triangle count asserted.

    ``docs/plan.md``'s M5 table gives a target of under 2 s for the export of 1M triangles; that
    target is recorded, not asserted, because the card says it is not a pass/fail threshold. The
    time printed here is ``SyncStats.seconds``, the sync's own wall time, and the export goes into
    the real ``_painterly.Scene``, so the binding's array copy is part of it.
    """
    grid = _grid_mesh(GRID_COLUMNS, GRID_ROWS)
    geometry_scene("T5.2 grid", grid)
    depsgraph = _depsgraph()
    stats = sync.geometry.SyncStats()
    core_scene = _painterly.Scene()

    sync.sync_geometry(core_scene, depsgraph, lambda material: 0, stats)

    assert stats.triangles == GRID_TRIANGLES
    print(
        f"\nT5.2 export: {stats.triangles} triangles in {stats.seconds:.3f} s "
        f"(plan target < 2 s, docs/plan.md M5)"
    )


def _bevelled_curve(name: str) -> bpy.types.Curve:
    """A bevelled two-point Bezier curve datablock named ``name``, built without an operator."""
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = BEVEL_DEPTH
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(1)
    for index, point in enumerate(spline.bezier_points):
        point.co = (float(index), 0.0, 0.0)
        point.handle_left_type = "AUTO"
        point.handle_right_type = "AUTO"
    return curve


def test_objects_sharing_a_mesh_keep_their_own_materials(geometry_scene) -> None:
    """Objects of one mesh that map different materials are separate meshes (A2, G7).

    The cube's slot follows the mesh (red). The duplicate links its slot to the object (blue), so
    it maps a different material and gets its own ``add_mesh``. A third object links blue at
    object level too, so it maps the same materials as the duplicate and shares its mesh.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    red = bpy.data.materials.new("T5.2 red")
    blue = bpy.data.materials.new("T5.2 blue")
    cube.data.materials.append(red)
    duplicate = geometry_scene("T5.2 duplicate", cube.data)
    third = geometry_scene("T5.2 third", cube.data)
    for linked in (duplicate, third):
        linked.material_slots[0].link = "OBJECT"
        linked.material_slots[0].material = blue
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()
    scene_indices = {red.name: 10, blue.name: 20}

    sync.sync_geometry(scene_core, depsgraph, lambda material: scene_indices[material.name], stats)

    assert stats.meshes == 2
    assert len(scene_core.meshes) == 2
    by_name = dict(zip(stats.object_ids, scene_core.objects, strict=True))
    assert by_name[duplicate.name]["mesh"] == by_name[third.name]["mesh"]
    assert by_name[cube.name]["mesh"] != by_name[duplicate.name]["mesh"]
    cube_materials = scene_core.meshes[by_name[cube.name]["mesh"]]["tri_material"]
    duplicate_materials = scene_core.meshes[by_name[duplicate.name]["mesh"]]["tri_material"]
    assert set(np.unique(cube_materials)) == {10}
    assert set(np.unique(duplicate_materials)) == {20}


def test_three_linked_curve_duplicates_share_one_add_mesh(geometry_scene) -> None:
    """Linked curve duplicates are one ``add_mesh`` and several ``add_object`` calls (A3)."""
    curve = _bevelled_curve("T5.2 curve")
    for index in range(LINKED_DUPLICATES):
        geometry_scene(f"T5.2 curve {index}", curve)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    assert stats.objects == LINKED_DUPLICATES
    assert stats.meshes == 1
    assert len(scene_core.meshes) == 1
    assert len(scene_core.objects) == LINKED_DUPLICATES
    assert {entry["mesh"] for entry in scene_core.objects} == {0}
    assert stats.triangles == len(scene_core.meshes[0]["triangles"]) > 0


def test_two_hundred_linked_bevelled_curves_share_one_mesh(geometry_scene) -> None:
    """The TQ.6 A3 probe: 200 linked bevelled curves give one mesh, not 200.

    The printed line is the probe's ``stats.meshes`` and ``stats.triangles``. Measured with this
    test's settings (``BEVEL_DEPTH``, a two-point Bezier, default resolution), the pre-fix sync at
    ``aded22c`` gives 200 meshes and 57 600 triangles (288 per curve). TQ.6 A3 quotes 33 600
    triangles for its own probe, whose bevel and resolution are not recorded, so the two figures
    are not comparable; this test's probe is the one reported.
    """
    curve = _bevelled_curve("T5.2 probe curve")
    for index in range(CURVE_PROBE_COUNT):
        geometry_scene(f"T5.2 probe {index}", curve)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    print(
        f"\nT5.2 curve probe ({CURVE_PROBE_COUNT} linked curves): "
        f"stats.meshes={stats.meshes} stats.triangles={stats.triangles} "
        f"stats.objects={stats.objects}"
    )
    assert stats.objects == CURVE_PROBE_COUNT
    assert stats.meshes == 1
    assert stats.triangles == len(scene_core.meshes[0]["triangles"]) > 0


def test_a_text_object_is_exported_and_its_duplicate_shares_its_mesh(geometry_scene) -> None:
    """A text object is exported from ``to_mesh``, and its duplicate shares that mesh (G4)."""
    text = bpy.data.curves.new("T5.2 text", "FONT")
    geometry_scene("T5.2 text", text)
    geometry_scene("T5.2 text duplicate", text)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    assert stats.objects == 2
    assert stats.meshes == 1
    assert stats.triangles > 0
    assert len(scene_core.meshes) == 1


def test_a_collection_instance_takes_its_instancers_matrix_world(geometry_scene) -> None:
    """A collection instance's transform is the depsgraph instance's ``matrix_world`` (G8).

    The instanced object sits at its own location, but its instance is placed by the instancer, so
    the instance's translation is the sum of the two locations and differs from the object's own.
    """
    collection = bpy.data.collections.new("T5.2 instanced")
    instanced = _cube_object(geometry_scene, "T5.2 instanced cube")
    instanced.location = INSTANCED_LOCATION
    bpy.context.scene.collection.objects.unlink(instanced)
    collection.objects.link(instanced)
    bpy.context.scene.collection.children.link(collection)
    instancer = geometry_scene("T5.2 instancer", None)
    instancer.instance_type = "COLLECTION"
    instancer.instance_collection = collection
    instancer.location = INSTANCER_LOCATION
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    # The depsgraph entries are valid only inside their iteration, so the instance's key and its
    # matrix are read here, inside it.
    [(key, instance_matrix)] = [
        (sync.geometry.object_key(inst), np.array(inst.matrix_world, dtype=np.float32))
        for inst in depsgraph.object_instances
        if inst.is_instance and inst.parent.name == instancer.name
    ]
    entry = dict(zip(stats.object_ids, scene_core.objects, strict=True))[key]
    assert np.array_equal(entry["object_to_world"], instance_matrix)
    expected_translation = np.array(INSTANCER_LOCATION) + np.array(INSTANCED_LOCATION)
    assert np.array_equal(entry["object_to_world"][:3, 3], expected_translation)
    assert not np.array_equal(entry["object_to_world"][:3, 3], np.array(INSTANCED_LOCATION))


def test_a_modifier_stack_keys_its_object_so_each_duplicate_keeps_its_own_mesh(
    geometry_scene,
) -> None:
    """An object with a modifier stack is keyed by the object, not its data (L4).

    The cube's subdivision makes its evaluated mesh larger than the bare duplicate's, which shares
    the cube's data block. Each object's exported triangles are its own evaluated count.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    duplicate = geometry_scene("T5.2 duplicate", cube.data)
    modifier = cube.modifiers.new("subdivision", "SUBSURF")
    modifier.levels = SUBSURF_LEVELS
    modifier.render_levels = SUBSURF_LEVELS
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    entries = dict(zip(stats.object_ids, scene_core.objects, strict=True))
    subdivided = len(_evaluated_mesh(cube, depsgraph).loop_triangles)
    bare = len(_evaluated_mesh(duplicate, depsgraph).loop_triangles)
    assert subdivided > bare
    assert stats.meshes == 2
    assert len(scene_core.meshes[entries[cube.name]["mesh"]]["triangles"]) == subdivided
    assert len(scene_core.meshes[entries[duplicate.name]["mesh"]]["triangles"]) == bare


def test_hair_point_clouds_and_volumes_warn_once_per_type_and_are_skipped(geometry_scene) -> None:
    """Hair, point clouds and volumes are skipped, each type warned about once (A6).

    Two objects of the first type and one of each other type are visible; the warnings name one
    object per type, and nothing of those types reaches the core.
    """
    names: dict[str, list[str]] = {}
    for object_type, data_block in (
        ("CURVES", bpy.data.hair_curves.new("T5.2 hair data")),
        ("POINTCLOUD", bpy.data.pointclouds.new("T5.2 point cloud data")),
        ("VOLUME", bpy.data.volumes.new("T5.2 volume data")),
    ):
        copies = HAIR_OBJECTS if object_type == "CURVES" else 1
        names[object_type] = [f"T5.2 {UNSUPPORTED_NAMES[object_type]} {i}" for i in range(copies)]
        for name in names[object_type]:
            geometry_scene(name, data_block)
    depsgraph = _depsgraph()
    scene_core = RecordingScene()
    stats = sync.geometry.SyncStats()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sync.sync_geometry(scene_core, depsgraph, lambda material: 0, stats)

    messages = [str(warning.message) for warning in caught if "Painterly" in str(warning.message)]
    assert len(messages) == len(UNSUPPORTED_NAMES)
    for object_type, keyword in UNSUPPORTED_NAMES.items():
        of_type = [message for message in messages if keyword in message]
        assert len(of_type) == 1, object_type
        assert sum(name in of_type[0] for name in names[object_type]) == 1, object_type
    assert stats.objects == 0
    assert scene_core.objects == []
    assert scene_core.meshes == []


# The Generated coordinates of the cube's eight corners, in CUBE_VERTICES order, with the texture
# space Blender makes automatically: the box is the bounding box, centre 0 and half-size 1. Cycles'
# mapping is (co - 0) / (2 · 1) + 0.5, so each corner lands on 0 or 1 (mesh.cpp:682-708).
CUBE_GENERATED_AUTO = (
    (0.0, 0.0, 0.0),
    (1.0, 0.0, 0.0),
    (1.0, 1.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
    (1.0, 0.0, 1.0),
    (1.0, 1.0, 1.0),
    (0.0, 1.0, 1.0),
)

# A moved and scaled texture space: centre (0.25, -0.5, 1.0), half-size (2.0, 4.0, 0.5). Each
# axis's size is 0.5 / half-size (0.25, 0.125, 1.0), and loc = centre · size - 0.5 is
# (-0.4375, -0.5625, 0.5), so generated = co · size - loc. Every value is a binary fraction, so
# float32 holds it exactly and the literals are exact.
TEXSPACE_MOVED_LOCATION = (0.25, -0.5, 1.0)
TEXSPACE_MOVED_SIZE = (2.0, 4.0, 0.5)
CUBE_GENERATED_MOVED = (
    (0.1875, 0.4375, -1.5),
    (0.6875, 0.4375, -1.5),
    (0.6875, 0.6875, -1.5),
    (0.1875, 0.6875, -1.5),
    (0.1875, 0.4375, 0.5),
    (0.6875, 0.4375, 0.5),
    (0.6875, 0.6875, 0.5),
    (0.1875, 0.6875, 0.5),
)

# The render-UV test's plane: its UV maps' values per loop. The map called "Painted" is the active
# one for editing, and "Render" is the active render map, so the two differ and the second is not
# the first (the card's "not the first" case). Every value is a binary fraction.
PLANE_PAINTED_UVS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
PLANE_RENDER_UVS = ((0.25, 0.5), (0.75, 0.5), (0.75, 1.0), (0.25, 1.0))


def test_a_cube_generated_maps_its_corners_to_zero_and_one(geometry_scene) -> None:
    """The default cube's Generated coordinates are the literal corner table, not the positions.

    The cube's auto texture space is its bounding box, so the premise is checked first; the
    Generated table then follows from ``(co - 0) / 2 + 0.5`` for each of the eight corners.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    depsgraph = _depsgraph()
    evaluated = _evaluated_mesh(cube, depsgraph)
    assert tuple(evaluated.texspace_location) == (0.0, 0.0, 0.0)
    assert tuple(evaluated.texspace_size) == (1.0, 1.0, 1.0)
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    assert exported["generated"].dtype == np.float32
    assert exported["generated"].shape == (8, 3)
    assert np.array_equal(exported["generated"], np.array(CUBE_GENERATED_AUTO, dtype=np.float32))


def test_a_moved_and_scaled_texture_space_maps_the_cube_corners(geometry_scene) -> None:
    """A texture space that is not automatic moves and scales the Generated coordinates.

    The literal table is ``co · size - loc`` with size and loc derived in the comment above
    ``CUBE_GENERATED_MOVED``; a half-size of zero on an axis keeps that axis's size at 0 (not
    covered here, the cube's sizes are all non-zero).
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    cube.data.use_auto_texspace = False
    cube.data.texspace_location = TEXSPACE_MOVED_LOCATION
    cube.data.texspace_size = TEXSPACE_MOVED_SIZE
    depsgraph = _depsgraph()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    assert np.array_equal(exported["generated"], np.array(CUBE_GENERATED_MOVED, dtype=np.float32))


def test_a_plane_exports_its_active_render_uv_map(geometry_scene) -> None:
    """``corner_uvs`` is the render UV map, gathered per triangle corner in the triangles' order.

    The plane has two UV maps; "Painted" is the one active for editing and "Render" the one with
    ``active_render``, which is the second, so the render map is not the first and not the active
    one. The expected corners are read per element from the loop triangles and the literal UVs.
    """
    mesh = bpy.data.meshes.new("T5.2 uv plane")
    mesh.from_pydata(
        ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)),
        [],
        [(0, 1, 2, 3)],
    )
    mesh.update()
    painted = mesh.uv_layers.new(name="Painted")
    render = mesh.uv_layers.new(name="Render")
    for layer, uvs in ((painted, PLANE_PAINTED_UVS), (render, PLANE_RENDER_UVS)):
        for loop, uv in zip(layer.data, uvs, strict=True):
            loop.uv = uv
    render.active_render = True
    mesh.uv_layers.active = painted
    plane = geometry_scene("T5.2 uv plane", mesh)
    depsgraph = _depsgraph()
    evaluated = _evaluated_mesh(plane, depsgraph)
    assert evaluated.uv_layers.active.name == "Painted"
    assert evaluated.uv_layers.active_render.name == "Render"
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    expected = [
        [PLANE_RENDER_UVS[loop] for loop in triangle.loops] for triangle in evaluated.loop_triangles
    ]
    assert len(expected) == 2
    assert exported["corner_uvs"].dtype == np.float32
    assert exported["corner_uvs"].shape == (2, 3, 2)
    assert np.array_equal(exported["corner_uvs"], np.array(expected, dtype=np.float32))


def test_a_mesh_without_a_uv_map_passes_no_corner_uvs(geometry_scene) -> None:
    """A cube with no UV layer passes ``corner_uvs=None``, and its Generated is still passed."""
    _cube_object(geometry_scene, "T5.2 cube")
    depsgraph = _depsgraph()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (exported,) = scene_core.meshes
    assert exported["corner_uvs"] is None
    assert exported["generated"] is not None


def test_the_object_info_values_are_the_objects_colour_alpha_and_pass_index(geometry_scene) -> None:
    """R10 (V1X-OBJINFO): add_object gets Blender's colour (RGB), alpha and pass_index, as float32.

    The cube has colour (0.2, 0.4, 0.6, 0.5) and pass_index 3; the values are read back as the
    float32 Blender stores them, so the expectation is Blender's own, not a decimal literal.
    """
    cube = _cube_object(geometry_scene, "T5.2 cube")
    cube.color = (0.2, 0.4, 0.6, 0.5)
    cube.pass_index = 3
    depsgraph = _depsgraph()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (entry,) = scene_core.objects
    stored = np.array(cube.color, dtype=np.float32)
    assert entry["color"] == tuple(float(channel) for channel in stored[:3])
    assert entry["alpha"] == float(stored[3])
    assert entry["pass_index"] == 3
    assert isinstance(entry["pass_index"], int)


def test_the_random_id_of_a_real_object_is_cycles_hash_of_its_name(geometry_scene) -> None:
    """R10: a real object's Random ID is hash_uint2(hash_string(name), 0) (blender/object.cpp:350).

    The name is the object's name without its ID prefix. The literals are the ported hashes of
    util/hash.h, for "GoldenPlane" (the golden scene's object) and "T5.2 cube".
    """
    assert cycles_hash_string("ab") == 3687
    assert cycles_hash_string("") == 0
    assert cycles_hash_uint2(cycles_hash_string("T5.2 cube"), 0) == 4040383259
    assert cycles_hash_uint2(cycles_hash_string("GoldenPlane"), 0) == 1682948387

    cube = _cube_object(geometry_scene, "T5.2 cube")
    depsgraph = _depsgraph()
    scene_core = RecordingScene()

    sync.sync_geometry(scene_core, depsgraph, lambda material: 0, sync.geometry.SyncStats())

    (entry,) = scene_core.objects
    assert entry["random_id"] == 4040383259
    assert cube.name == "T5.2 cube"
