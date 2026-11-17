"""Named mesh attributes and UV tangents in the geometry sync (MESHATTR, R10, A20-1).

The add-on exports, for each evaluated mesh, only the attributes that the materials' nodes read
(Cycles' ``Mesh::need_attribute``, ``blender/mesh.cpp:90-318``): the UV maps of UV Map, Normal Map
and Tangent nodes (the render map is also ``corner_uvs``, and a request naming it is exported by
name too), the tangents of tangent-space Normal Maps and UV-map Tangent nodes
(``Mesh.calc_tangents``, MikkTSpace, ``blender/mesh.cpp:666-690``), and the Attribute and Vertex
Color nodes' generic and colour attributes.

The tests need ``bpy`` and read every expectation from Blender's own data. The core scene is a
recording stand-in, so each test checks the entries ``add_mesh`` receives: names, domains, std
names, shapes and dtypes.
"""

from __future__ import annotations

from types import ModuleType

import bpy
import numpy as np
import pytest

from painterly import sync

# A unit plane with two UV maps: "Painted" is active for editing, "Render" is the render map.
PLANE_VERTICES = ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0))
PLANE_PAINTED_UVS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
PLANE_RENDER_UVS = ((0.5, 0.0), (0.75, 0.0), (0.75, 0.25), (0.5, 0.25))


class RecordingScene:
    """A ``_painterly.Scene`` stand-in that records the corner UVs and attributes of each mesh."""

    def __init__(self) -> None:
        self.meshes: list[dict[str, object]] = []

    def add_material(self, lobes, emission=(0.0, 0.0, 0.0)) -> int:
        return 0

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
                "corner_uvs": corner_uvs,
                "attributes": {entry[0]: entry for entry in attributes or ()},
            }
        )
        return len(self.meshes) - 1

    def add_object(self, mesh, object_to_world, object_id=-1, **object_info) -> int:
        return 0


@pytest.fixture
def plane_scene(addon: ModuleType):
    """A fresh scene with a camera and a helper that links a plane with two UV maps.

    The fixture removes the datablocks it made afterwards, as ``geometry_scene`` does.
    """
    window = bpy.context.window
    previous = window.scene
    scene = bpy.data.scenes.new("MESHATTR sync")
    window.scene = scene
    created_meshes = set(bpy.data.meshes)
    created_materials = set(bpy.data.materials)
    created_objects = set(bpy.data.objects)
    try:
        camera = bpy.data.objects.new("MESHATTR camera", bpy.data.cameras.new("MESHATTR camera"))
        scene.collection.objects.link(camera)
        scene.camera = camera

        def plane(name: str, *, materials=()) -> bpy.types.Object:
            mesh = bpy.data.meshes.new(f"{name} mesh")
            mesh.from_pydata(PLANE_VERTICES, [], [(0, 1, 2, 3)])
            mesh.update()
            painted = mesh.uv_layers.new(name="Painted")
            render = mesh.uv_layers.new(name="Render")
            for layer, uvs in ((painted, PLANE_PAINTED_UVS), (render, PLANE_RENDER_UVS)):
                for loop, uv in zip(layer.data, uvs, strict=True):
                    loop.uv = uv
            render.active_render = True
            mesh.uv_layers.active = painted
            for material in materials:
                mesh.materials.append(material)
            obj = bpy.data.objects.new(name, mesh)
            scene.collection.objects.link(obj)
            return obj

        yield plane
    finally:
        window.scene = previous
        bpy.data.scenes.remove(scene)
        for collection, created in (
            (bpy.data.meshes, created_meshes),
            (bpy.data.materials, created_materials),
            (bpy.data.objects, created_objects),
        ):
            for block in [b for b in collection if b not in created and b.users == 0]:
                collection.remove(block)


def _material_with(node_type: str, **settings) -> bpy.types.Material:
    """A material whose node tree has one node of ``node_type`` with the given settings."""
    material = bpy.data.materials.new(f"MESHATTR {node_type}")
    material.use_nodes = True
    node = material.node_tree.nodes.new(node_type)
    for name, value in settings.items():
        setattr(node, name, value)
    return material


def _export(plane_object: bpy.types.Object) -> dict:
    """The one recorded mesh of the plane's sync, as ``{name: (name, domain, std, data)}``."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    recorder = RecordingScene()
    sync.sync_geometry(recorder, depsgraph, lambda material: 0, sync.geometry.SyncStats())
    (exported,) = recorder.meshes
    return exported


def test_a_second_uv_map_is_exported_by_name_and_the_render_map_stays_corner_uvs(plane_scene):
    """A UV Map node naming "Painted" exports that map as a corner float2 entry named "Painted".

    The render map "Render" is still ``corner_uvs``, and no entry repeats it.
    """
    material = _material_with("ShaderNodeUVMap", uv_map="Painted")
    plane = plane_scene("MESHATTR painted", materials=[material])

    exported = _export(plane)

    name, domain, std, data = exported["attributes"]["Painted"]
    assert (domain, std) == ("corner", "")
    assert data.dtype == np.float32
    assert data.shape == (2, 3, 2)
    expected = [[PLANE_PAINTED_UVS[loop] for loop in tri] for tri in _triangle_loops(plane)]
    assert np.array_equal(data, np.array(expected, dtype=np.float32))
    assert "Render" not in exported["attributes"]
    assert exported["corner_uvs"].shape == (2, 3, 2)


def test_a_geometry_attribute_naming_a_uv_map_exports_that_map_as_a_uv_map_node_does(plane_scene):
    """A GEOMETRY Attribute node naming "Painted" exports that UV map exactly as a UV Map node does.

    Cycles exports a UV map whenever a shader asks for an attribute of its name (mesh.cpp,
    attr_create_uv_map). The entry is the same corner float2 named "Painted" with no std name, so
    the core's lookup by name finds it, and the render map "Render" stays ``corner_uvs``.
    """
    material = _material_with(
        "ShaderNodeAttribute", attribute_name="Painted", attribute_type="GEOMETRY"
    )
    plane = plane_scene("MESHATTR named uv attribute", materials=[material])

    exported = _export(plane)

    name, domain, std, data = exported["attributes"]["Painted"]
    assert (name, domain, std) == ("Painted", "corner", "")
    assert data.dtype == np.float32
    assert data.shape == (2, 3, 2)
    expected = [[PLANE_PAINTED_UVS[loop] for loop in tri] for tri in _triangle_loops(plane)]
    assert np.array_equal(data, np.array(expected, dtype=np.float32))
    assert "Render" not in exported["attributes"]
    assert exported["corner_uvs"].shape == (2, 3, 2)


def test_a_uv_map_node_naming_the_render_map_exports_it_by_name_and_keeps_corner_uvs(plane_scene):
    """A UV Map node naming "Render" (the render map) exports a named corner float2 "Render".

    Cycles stores the render map under its own name as well as ATTR_STD_UV (mesh.cpp,
    attr_create_uv_map), so the lookup by name finds it. ``corner_uvs`` still holds the same values.
    """
    material = _material_with("ShaderNodeUVMap", uv_map="Render")
    plane = plane_scene("MESHATTR render named uv map", materials=[material])

    exported = _export(plane)

    name, domain, std, data = exported["attributes"]["Render"]
    assert (name, domain, std) == ("Render", "corner", "")
    assert data.dtype == np.float32
    assert data.shape == (2, 3, 2)
    expected = [[PLANE_RENDER_UVS[loop] for loop in tri] for tri in _triangle_loops(plane)]
    assert np.array_equal(data, np.array(expected, dtype=np.float32))
    assert np.array_equal(exported["corner_uvs"], data)
    assert "Painted" not in exported["attributes"]


def test_a_geometry_attribute_naming_the_render_map_exports_it_by_name(plane_scene):
    """A GEOMETRY Attribute node naming "Render" exports the render map as a named corner float2."""
    material = _material_with(
        "ShaderNodeAttribute", attribute_name="Render", attribute_type="GEOMETRY"
    )
    plane = plane_scene("MESHATTR render named attribute", materials=[material])

    exported = _export(plane)

    name, domain, std, data = exported["attributes"]["Render"]
    assert (name, domain, std) == ("Render", "corner", "")
    assert data.shape == (2, 3, 2)
    expected = [[PLANE_RENDER_UVS[loop] for loop in tri] for tri in _triangle_loops(plane)]
    assert np.array_equal(data, np.array(expected, dtype=np.float32))
    assert exported["corner_uvs"].shape == (2, 3, 2)


def test_the_default_uv_map_node_stays_unnamed_on_the_render_map(plane_scene):
    """A UV Map node with no map named (the default, "") reads corner_uvs and adds no entry."""
    material = _material_with("ShaderNodeUVMap")
    plane = plane_scene("MESHATTR default uv map", materials=[material])

    exported = _export(plane)

    assert "Render" not in exported["attributes"]
    assert "Painted" not in exported["attributes"]
    assert exported["corner_uvs"].shape == (2, 3, 2)


def test_a_tangent_space_normal_map_exports_the_tangent_and_sign_with_cycles_names(plane_scene):
    """A tangent-space Normal Map on "Painted" makes "Painted.tangent" (3) and its sign (1).

    The names are Cycles' ``<map>.tangent`` and ``<map>.tangent_sign`` (shader_nodes.cpp:7737-7799).
    """
    material = _material_with("ShaderNodeNormalMap", space="TANGENT", uv_map="Painted")
    plane = plane_scene("MESHATTR normal", materials=[material])

    entries = _export(plane)["attributes"]

    _, tangent_domain, _, tangent = entries["Painted.tangent"]
    _, sign_domain, _, sign = entries["Painted.tangent_sign"]
    assert (tangent_domain, sign_domain) == ("corner", "corner")
    assert tangent.shape == (2, 3, 3)
    assert sign.shape == (2, 3, 1)
    # MikkTSpace gives unit tangents, and the sign is +1 or -1. The lengths are float32: the
    # normalisation rounds each component once, so |length - 1| is a few 2^-24 (about 1e-7); the
    # bound 1e-5 is two orders above that round-off.
    lengths = np.linalg.norm(tangent, axis=-1)
    assert np.allclose(lengths, 1.0, atol=1e-5)
    assert set(np.unique(sign)) <= {-1.0, 1.0}


def test_the_render_map_tangent_is_the_std_uv_tangent(plane_scene):
    """A tangent-space Normal Map on the render map "Render" exports the std uv_tangent pair.

    The Normal Map names "Render", so its UVs are also exported by name (a request that names the
    render map, as Cycles does); ``corner_uvs`` keeps the same values.
    """
    material = _material_with("ShaderNodeNormalMap", space="TANGENT", uv_map="Render")
    plane = plane_scene("MESHATTR render normal", materials=[material])

    exported = _export(plane)
    entries = exported["attributes"]

    assert entries["Render.tangent"][2] == "uv_tangent"
    assert entries["Render.tangent_sign"][2] == "uv_tangent_sign"
    assert entries["Render"][2] == ""
    assert np.array_equal(entries["Render"][3], exported["corner_uvs"])


def test_an_unrequested_attribute_is_not_exported(plane_scene):
    """Only "Heat", which an Attribute node reads, is exported; "Unused" stays in Blender."""
    material = _material_with(
        "ShaderNodeAttribute", attribute_name="Heat", attribute_type="GEOMETRY"
    )
    plane = plane_scene("MESHATTR requested", materials=[material])
    plane.data.attributes.new("Heat", "FLOAT", "POINT")
    plane.data.attributes.new("Unused", "FLOAT", "POINT")

    entries = _export(plane)["attributes"]

    assert "Heat" in entries
    assert "Unused" not in entries


def test_point_and_face_floats_have_the_core_shapes(plane_scene):
    """A point float is (V, 1) per vertex and a face float is (T, 1) per triangle.

    The plane is one quad, so its two triangles share the one polygon and carry its value.
    """
    material = bpy.data.materials.new("MESHATTR point and face")
    material.use_nodes = True
    for attribute_name in ("Height", "Patch"):
        node = material.node_tree.nodes.new("ShaderNodeAttribute")
        node.attribute_type = "GEOMETRY"
        node.attribute_name = attribute_name
    plane = plane_scene("MESHATTR point and face", materials=[material])
    mesh = plane.data
    point = mesh.attributes.new("Height", "FLOAT", "POINT")
    heights = np.arange(len(mesh.vertices), dtype=np.float32)
    point.data.foreach_set("value", heights)
    face = mesh.attributes.new("Patch", "FLOAT", "FACE")
    face.data.foreach_set("value", np.full(len(mesh.polygons), 0.5, dtype=np.float32))

    entries = _export(plane)["attributes"]

    _, domain, _, data = entries["Height"]
    assert domain == "vertex"
    assert data.shape == (len(mesh.vertices), 1)
    assert data.dtype == np.float32
    assert np.array_equal(data[:, 0], heights)
    _, face_domain, _, face_data = entries["Patch"]
    assert face_domain == "face"
    assert face_data.shape == (2, 1)
    assert np.array_equal(face_data, np.full((2, 1), 0.5, dtype=np.float32))


def test_a_corner_byte_colour_is_exported_as_its_bytes(plane_scene):
    """A corner BYTE_COLOR layer is exported as uint8 (T, 3, 4), the bytes Blender stores.

    Blender reports a byte as ``byte / 255`` in ``color_srgb``; the export rounds it back, so the
    bytes read here are the bytes written.
    """
    material = bpy.data.materials.new("MESHATTR byte colour")
    material.use_nodes = True
    node = material.node_tree.nodes.new("ShaderNodeVertexColor")
    node.layer_name = "Paint"
    plane = plane_scene("MESHATTR byte colour", materials=[material])
    mesh = plane.data
    paint = mesh.color_attributes.new("Paint", "BYTE_COLOR", "CORNER")
    written = np.arange(len(mesh.loops) * 4, dtype=np.uint8).reshape(-1, 4) * np.uint8(9)
    paint.data.foreach_set("color_srgb", (written.astype(np.float32) / np.float32(255)).ravel())

    entries = _export(plane)["attributes"]

    _, domain, std, data = entries["Paint"]
    assert (domain, std) == ("corner", "vertex_color")
    assert data.dtype == np.uint8
    assert data.shape == (2, 3, 4)
    expected = [[written[loop] for loop in tri] for tri in _triangle_loops(plane)]
    assert np.array_equal(data, np.array(expected, dtype=np.uint8))


def _triangle_loops(plane_object: bpy.types.Object) -> list[tuple[int, int, int]]:
    """The loop indices of each loop triangle of the plane, from the original mesh."""
    mesh = plane_object.data
    mesh.calc_loop_triangles()
    return [tuple(tri.loops) for tri in mesh.loop_triangles]
