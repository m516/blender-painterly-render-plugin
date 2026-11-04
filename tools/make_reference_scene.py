# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Author smallpaint's GUI scene (SPEC §9) as a Blender ``.blend`` file (T5.4).

``make reference-blend`` runs this inside Blender::

    <blender> -b --factory-startup --python-exit-code 1 --python tools/make_reference_scene.py \
        -- <build_dir> <out.blend>

``--factory-startup`` loads no add-ons, so :func:`main` registers the add-on from
``src/blender/addon`` as the package ``painterly`` (as ``tests/blender/conftest.py`` does). Without
that, the PAINTERLY engine, ``scene.painterly`` and the display-settings operator do not exist.

The scene is built in smallpaint's own coordinates: every SPEC §9 centre, radius, normal and offset
is used unchanged as a Blender world coordinate. The camera is the one SPEC §1 and §7 describe, a
90° field of view looking along −Z, with the rotation :func:`reference_camera_rotation`. With that
rotation ``R_cam→world · M_s→cam = I``, so ``spiral_frame = camera`` gives the same spiral frame F
as the oracle's ``smallpaint`` frame.

Only the lights are ghosts in Blender (SPEC §5, ``--ghost lights`` in the oracle). The spheres are
meshes: a mirror and a glass UV sphere, and a diffuse one. The planes are large quads. The SPEC §9
light is a point light of radius 0.5 and energy 120 W, which is smallpaint's emission 120 (SPEC §6).

The module is ``bpy``-free at import time. :func:`reference_camera_rotation` is what the math test
loads by file path; ``bpy`` is imported only inside :func:`main`.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
ADDON_DIR = REPO_ROOT / "src" / "blender" / "addon"
# The name the add-on is registered under, as tests/blender/conftest.py names it.
ADDON_NAME = "painterly"

# The Blender camera (SPEC §7): an 18 mm lens on a 36 mm sensor gives the 90° field of view of
# smallpaint's fovx = PI/4, and sensor fit AUTO makes the larger side the fitted one.
CAMERA_NAME = "sp_camera"
CAMERA_LENS_MM = 18.0
SENSOR_WIDTH_MM = 36.0
# The reference image is square (SPEC §0, §7) and 400 px on a side.
IMAGE_SIZE = 400

# The camera's lens shift (T5.4 amendment). smallpaint's camera evaluates its ray at integer
# raster coordinates, which are pixel corners, while Blender's perspective camera shoots through
# pixel centres (Cycles' convention, the centre at +0.5 px). Shifting the lens by half a pixel
# moves Blender's centres onto smallpaint's corners. The shift is in units of the fitted image
# side (400 px here), so a half pixel is HALF_PIXEL / IMAGE_SIZE of it.
#
# The signs follow from Blender's shift convention and from reference_camera_rotation(). Blender
# puts the view plane at left = −S/2 + shift_x·S and bottom = −S/2 + shift_y·S (S the fitted
# side). So the ray through a raster point with normalised coordinate e (in [−1, 1]) hits the
# z = −1 plane at camera x = e + 2·shift_x, and y = e + 2·shift_y. This was checked against
# calc_matrix_camera. A pixel with top-down row r and column c has the centre raster
# (X, Y) = (c + 1/2, H − r − 1/2), since Blender's raster Y goes up and the output is flipped
# (T5.4). Then:
#   x: camera x = 2X/W − 1 + 2·shift_x = 2c/W − 1 + 1/W + 2·shift_x. The rotation sends camera +X
#      to +ŷ_s, and smallpaint's ŷ_s component is (2c − H)/H = 2c/W − 1. So camera x must be
#      2c/W − 1, which needs shift_x = −1/(2W) = −HALF_PIXEL / IMAGE_SIZE.
#   y: camera y = 2(H − r − 1/2)/H − 1 + 2·shift_y = 1 − 2r/H − 1/H + 2·shift_y. The rotation
#      sends camera +Y to −x̂_s, and smallpaint's x̂_s component is (2r − H)/H, so camera y must
#      be 1 − 2r/H. That needs shift_y = +1/(2H) = +HALF_PIXEL / IMAGE_SIZE.
HALF_PIXEL = 0.5

# The half-size of a plane's quad, in smallpaint units. Any value large enough that the quads cover
# the box's visible faces works; the box spans at most 6 units (SPEC §9), so 50 covers every face
# with a wide margin. The same value as tests/core/scenes.py's PLANE_EXTENT.
PLANE_EXTENT = 50.0

# The UV sphere's tessellation: 64 segments around and 32 rings from pole to pole.
SPHERE_SEGMENTS = 64
SPHERE_RINGS = 32
# The fewest segments and rings a UV sphere can have: a triangle fan around the axis, and one ring.
MIN_SPHERE_SEGMENTS = 3
MIN_SPHERE_RINGS = 2

# The mirror and glass spheres are Principled BSDFs with the values of B11 step 5
# (docs/tasks/M6b/B11-node-material-parity.md): Metallic 1 for the mirror, Transmission Weight 1
# for the glass (1 for a pure metal and a pure glass, SPEC §6), and the unit tint of SPEC §6 and
# T3.16 as Base Color.
PURE = 1.0
UNIT_TINT = (1.0, 1.0, 1.0)
PRINCIPLED = "ShaderNodeBsdfPrincipled"
# The seven diffuse objects (SPEC §9 objects 2-8) are Diffuse BSDFs, not Principled ones: a
# Principled node would add a specular layer of f0 = 0.04 and attenuate its diffuse layer by 1 - F
# under the SVM, which is not SPEC §9's single diffuse lobe. The two closure lines that make the
# Diffuse BSDF the node with the reference look are third_party/cycles/kernel/svm/closure.h:426-470
# (the Principled layering: the specular layer of f0 = F0_from_ior(1.5) and closure_layering_weight
# = 1 - F on the diffuse layer) and :524-540 (CLOSURE_BSDF_DIFFUSE_ID: one diffuse closure of
# Color). B11 step 5 derives this (its "Diffuse BSDF" bullet).
DIFFUSE = "ShaderNodeBsdfDiffuse"

# The Blender names of the ten SPEC §9 objects, in list order. The number is the object id, so a
# name's first two digits are its SPEC §9 id.
OBJECT_NAMES = (
    "sp_00_middle_sphere",
    "sp_01_right_sphere",
    "sp_02_left_sphere",
    "sp_03_bottom_plane",
    "sp_04_back_plane",
    "sp_05_left_plane",
    "sp_06_right_plane",
    "sp_07_ceiling_plane",
    "sp_08_front_plane",
    "sp_09_light",
)

# SPEC §1: the smallpaint-to-camera matrix M_s→cam, with the columns (0,−1,0), (1,0,0), (0,0,1),
# which are the camera coordinates of the smallpaint axes x̂_s, ŷ_s and ẑ_s.
SMALLPAINT_TO_CAMERA = np.array(
    [
        [0.0, 1.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0],
    ],
    dtype=np.float64,
)


def reference_camera_rotation() -> np.ndarray:
    """The Blender camera's rotation, ``R_cam→world = M_s→camᵀ`` (SPEC §1).

    It maps camera coordinates to smallpaint world coordinates: camera +X goes to +ŷ_s, camera +Y
    goes to −x̂_s, and camera −Z (the view direction) goes to −ẑ_s. It is a +90° rotation about Z.
    Because M_s→cam is orthogonal, ``reference_camera_rotation() @ SMALLPAINT_TO_CAMERA`` is the
    identity, which makes ``spiral_frame = camera`` give F = I, as the oracle's frame does.

    Returns:
        A (3, 3) C-contiguous float64 array whose entries are 0 and ±1.
    """
    return np.ascontiguousarray(SMALLPAINT_TO_CAMERA.T, dtype=np.float64)


def reference_camera_shift() -> tuple[float, float]:
    """The camera's lens shift ``(shift_x, shift_y)`` in units of the fitted image side (T5.4).

    The signs are derived in the comment above :data:`HALF_PIXEL`: a shift of −1/(2W) in x and
    +1/(2H) in y, with W = H = :data:`IMAGE_SIZE`, puts Blender's pixel centres on smallpaint's
    pixel corners.

    Returns:
        ``(−HALF_PIXEL / IMAGE_SIZE, +HALF_PIXEL / IMAGE_SIZE)``.
    """
    return (-HALF_PIXEL / IMAGE_SIZE, HALF_PIXEL / IMAGE_SIZE)


def plane_corners(normal, offset: float, extent: float) -> np.ndarray:
    """The four corners of the quad of one SPEC §9 plane, as a (4, 3) float64 array.

    The plane is ``n·p + d = 0``, so its foot point, the point nearest the origin, is ``−d·n/|n|²``.
    The quad is centred there and spans ``±extent`` along two orthonormal in-plane axes. The corners
    run counter-clockwise as seen from the side ``n`` points to, so the geometric normal of the quad
    is ``+n``, which is smallpaint's plane normal. The in-plane axes are built from the world axis
    least aligned with ``n``, so the axis-aligned normals of SPEC §9 give exact corners.

    Args:
        normal: the plane's normal ``n``, a 3-vector in smallpaint units (not necessarily unit).
        offset: the plane's ``d`` in ``n·p + d = 0``, in smallpaint units.
        extent: the half-size of the quad, in smallpaint units.

    Returns:
        The corners, in counter-clockwise order, as a (4, 3) float64 array.
    """
    n = np.asarray(normal, dtype=np.float64)
    centre = -offset * n / float(np.dot(n, n))
    helper = np.zeros(3, dtype=np.float64)
    helper[int(np.argmin(np.abs(n)))] = 1.0
    u = np.cross(helper, n)
    u = u / np.linalg.norm(u)
    v = np.cross(n, u)
    return np.array(
        [
            centre - extent * u - extent * v,
            centre + extent * u - extent * v,
            centre + extent * u + extent * v,
            centre - extent * u + extent * v,
        ]
    )


def register_add_on(build_dir: Path):
    """Register the add-on from ``src/blender/addon`` as the package ``painterly``.

    ``<build_dir>/src/blender`` goes to the front of ``sys.path`` first, so that the native
    ``_painterly`` module the add-on imports is the one built in ``build_dir``.

    Args:
        build_dir: the CMake build directory that holds ``src/blender/_painterly*.so``.

    Returns:
        The registered package module.

    Raises:
        RuntimeError: if the package cannot be loaded from ``src/blender/addon``.
    """
    sys.path.insert(0, str(build_dir / "src" / "blender"))
    spec = importlib.util.spec_from_file_location(
        ADDON_NAME,
        ADDON_DIR / "__init__.py",
        submodule_search_locations=[str(ADDON_DIR)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load the add-on package from {ADDON_DIR}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[ADDON_NAME] = module
    spec.loader.exec_module(module)
    module.register()
    return module


def check_socket_defaults() -> None:
    """Check that the integrator sockets this scene relies on have the values it assumes.

    The scene keeps ``emission_scale`` and ``diffuse_gain`` at their defaults (1.0 each, because
    the colours are already smallpaint's cl/10 and the light's power is the reference emission), and
    ``spiral_frame`` at ``camera`` (F = I, SPEC §1).

    Raises:
        RuntimeError: if a socket default differs from what the scene assumes.
    """
    import _painterly

    defaults = {socket["name"]: socket["default"] for socket in _painterly.integrator_sockets()}
    expected = {"emission_scale": 1.0, "diffuse_gain": 1.0, "spiral_frame": "camera"}
    for name, value in expected.items():
        if defaults[name] != value:
            raise RuntimeError(f"socket {name!r} defaults to {defaults[name]!r}, not {value!r}")


def clear_scene(bpy) -> None:
    """Remove the factory-startup objects, so the scene holds only SPEC §9 and its camera."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def principled_node(material):
    """The Principled BSDF of ``material``, the surface shader the sync reads (T5.3).

    Raises:
        RuntimeError: if the material has no Principled BSDF node.
    """
    for node in material.node_tree.nodes:
        if node.bl_idname == PRINCIPLED:
            return node
    raise RuntimeError(f"material {material.name!r} has no Principled BSDF node")


def make_material(
    bpy,
    name: str,
    base_colour: tuple[float, float, float],
    *,
    metallic: float = 0.0,
    transmission: float = 0.0,
    ior: float | None = None,
):
    """A material whose Principled BSDF carries the given Base Color and weights.

    Roughness is 0 (B11 step 5: the mirror lobe is ``1 × (1,1,1)`` and the glass lobe ``1 × 1`` with
    ``ior = 1.5``, both at zero roughness). The constant mapping of T5.3 ignores roughness and
    specular, so they are not set beyond that.
    """
    material = bpy.data.materials.new(name)
    node = principled_node(material)
    node.inputs["Base Color"].default_value = (*base_colour, 1.0)
    node.inputs["Metallic"].default_value = metallic
    node.inputs["Transmission Weight"].default_value = transmission
    node.inputs["Roughness"].default_value = 0.0
    if ior is not None:
        node.inputs["IOR"].default_value = ior
    return material


def make_diffuse_material(bpy, name: str, colour: tuple[float, float, float]):
    """A material whose only shader is a Diffuse BSDF of ``Color`` = ``colour`` (B11 step 5).

    The node tree is rebuilt as Diffuse BSDF → Material Output, so no Principled node is left for
    the SVM to layer a specular lobe on. ``colour`` is ``cl`` times ``diffuse_gain`` (``cl/10``),
    and ``Roughness`` is 0, the Diffuse BSDF's own roughness input (B11 step 5: the lobe is
    ``cl/10``).
    """
    material = bpy.data.materials.new(name)
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    diffuse = tree.nodes.new(DIFFUSE)
    diffuse.inputs["Color"].default_value = (*colour, 1.0)
    diffuse.inputs["Roughness"].default_value = 0.0
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    return material


def add_plane(bpy, scene, name: str, normal, offset: float, material) -> None:
    """Add one SPEC §9 plane as a quad of half-size :data:`PLANE_EXTENT`."""
    corners = plane_corners(normal, offset, PLANE_EXTENT)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(float(c) for c in corner) for corner in corners], [], [(0, 1, 2, 3)])
    mesh.update()
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)


def uv_sphere_arrays(segments: int, rings: int) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """The unit UV sphere of ``segments`` × ``rings``, as a vertex array and a face list.

    The vertices and faces come in a fixed order, from the parametrisation
    ``(sin θ cos φ, sin θ sin φ, cos θ)``, with the polar angle ``θ_j = π·j/rings`` for ring ``j``
    (``j = 0`` is the north pole) and the azimuth ``φ_s = 2π·s/segments`` for segment ``s``. The
    vertices are the north pole, then ring 1's ``segments`` vertices in order of ``s``, then ring
    2's, and so on, then the south pole. Each face lists its vertices counter-clockwise seen from
    outside, so its normal points out of the sphere. The faces are the north cap, then the bands
    from ring 1 to ring ``rings − 1``, then the south cap; each run goes over ``s`` in order. A
    pole is a triangle fan and a band is a quad, so the sphere has ``segments · rings`` faces.

    The order is fixed by this code alone: it uses no bmesh call and no hashed container. It
    replaces ``bmesh.ops.create_uvsphere``, whose face order differed between calls (M5-FIX-T54b).
    Measured there (Blender 5.2.2, one process per run, the face arrays compared): the vertex
    arrays were the same in every run, but the face order differed between processes and between
    calls in one process. Neither the Python hash seed nor turning address space layout
    randomisation off removed it: two measurements disagreed on whether ASLR-off runs ever matched,
    so no run count is claimed. The bmesh-internal cause was not identified; building the order
    here removes the dependence on it.

    Args:
        segments: the number of segments around the axis, at least
            :data:`MIN_SPHERE_SEGMENTS`.
        rings: the number of rings from pole to pole, at least :data:`MIN_SPHERE_RINGS`.

    Returns:
        ``(vertices, faces)``: the vertices as a (2 + segments·(rings − 1), 3) float64 array of
        unit radius, and the faces as tuples of vertex indices.

    Raises:
        ValueError: if ``segments`` or ``rings`` is below its minimum.
    """
    if segments < MIN_SPHERE_SEGMENTS or rings < MIN_SPHERE_RINGS:
        raise ValueError(
            f"a UV sphere needs at least {MIN_SPHERE_SEGMENTS} segments "
            f"and {MIN_SPHERE_RINGS} rings"
        )
    polar = np.pi * np.arange(1, rings) / rings
    azimuth = 2.0 * np.pi * np.arange(segments) / segments
    theta, phi = np.meshgrid(polar, azimuth, indexing="ij")
    ring_vertices = np.stack(
        [np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)], axis=-1
    ).reshape(-1, 3)
    vertices = np.vstack([[0.0, 0.0, 1.0], ring_vertices, [0.0, 0.0, -1.0]])

    north = 0
    south = vertices.shape[0] - 1

    def ring_index(ring: int, segment: int) -> int:
        return 1 + (ring - 1) * segments + segment % segments

    faces: list[tuple[int, ...]] = []
    for s in range(segments):
        faces.append((north, ring_index(1, s), ring_index(1, s + 1)))
    for ring in range(1, rings - 1):
        for s in range(segments):
            faces.append(
                (
                    ring_index(ring, s),
                    ring_index(ring + 1, s),
                    ring_index(ring + 1, s + 1),
                    ring_index(ring, s + 1),
                )
            )
    for s in range(segments):
        faces.append((ring_index(rings - 1, s + 1), ring_index(rings - 1, s), south))
    return vertices, faces


def add_uv_sphere(bpy, scene, name: str, centre, radius: float, material) -> None:
    """Add one smooth UV sphere of :data:`SPHERE_SEGMENTS` × :data:`SPHERE_RINGS` at ``centre``."""
    unit_vertices, faces = uv_sphere_arrays(SPHERE_SEGMENTS, SPHERE_RINGS)
    vertices = [tuple(float(c) for c in vertex * radius) for vertex in unit_vertices]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = tuple(float(c) for c in centre)
    scene.collection.objects.link(obj)


def add_light(bpy, scene, name: str, centre, radius: float, emission: tuple[float, ...]) -> None:
    """Add the SPEC §9 light: a white point light of ``radius`` whose energy is the emission.

    SPEC §6: ``color · energy · emission_scale`` is the smallpaint emission, and ``emission_scale``
    is 1, so the energy is the smallpaint emission itself. The emission must be one value in each
    channel, which is what makes the light white.

    Raises:
        RuntimeError: if the emission is not the same in every channel.
    """
    if len(set(emission)) != 1:
        raise RuntimeError(f"the light's emission {emission} is not white")
    data = bpy.data.lights.new(name, type="POINT")
    data.energy = float(emission[0])
    data.color = (1.0, 1.0, 1.0)
    data.shadow_soft_size = float(radius)
    obj = bpy.data.objects.new(name, data)
    obj.location = tuple(float(c) for c in centre)
    scene.collection.objects.link(obj)


def add_camera(bpy, scene) -> None:
    """Add the camera at the origin with :func:`reference_camera_rotation`, and make it active."""
    from mathutils import Matrix

    data = bpy.data.cameras.new(CAMERA_NAME)
    data.type = "PERSP"
    data.lens = CAMERA_LENS_MM
    data.sensor_width = SENSOR_WIDTH_MM
    data.sensor_fit = "AUTO"
    data.shift_x, data.shift_y = reference_camera_shift()
    obj = bpy.data.objects.new(CAMERA_NAME, data)
    rotation = reference_camera_rotation()
    rows = [[float(value) for value in rotation[row]] + [0.0] for row in range(3)]
    obj.matrix_world = Matrix(rows + [[0.0, 0.0, 0.0, 1.0]])
    scene.collection.objects.link(obj)
    scene.camera = obj


def build_scene(bpy, scene, reference, diffuse_gain: float) -> None:
    """Add the ten SPEC §9 objects, the camera and the render settings to ``scene``.

    Args:
        bpy: the ``bpy`` module.
        scene: the scene to fill, the factory-startup one.
        reference: the loaded ``painterly.sync.reference`` module, the single source of SPEC §9.
        diffuse_gain: smallpaint's diffuse multiplier (0.1). Blender's albedo is ``cl`` times it,
            which is ``cl/10``, so the Blender render reproduces the reference look with gain 1.

    Raises:
        RuntimeError: if the object names do not match the SPEC §9 list.
    """
    if len(OBJECT_NAMES) != len(reference.REFERENCE_SCENE):
        raise RuntimeError("OBJECT_NAMES and SPEC §9 have different lengths")

    for name, (kind, geometry, values, colour, material_kind) in zip(
        OBJECT_NAMES, reference.REFERENCE_SCENE, strict=True
    ):
        albedo = tuple(channel * diffuse_gain for channel in colour)
        if kind == "plane":
            material = make_diffuse_material(bpy, f"{name}.material", albedo)
            add_plane(bpy, scene, name, geometry, values[0], material)
        elif material_kind == "mirror":
            material = make_material(bpy, f"{name}.material", UNIT_TINT, metallic=PURE)
            add_uv_sphere(bpy, scene, name, geometry, values[0], material)
        elif material_kind == "glass":
            material = make_material(
                bpy, f"{name}.material", UNIT_TINT, transmission=PURE, ior=reference.GLASS_IOR
            )
            add_uv_sphere(bpy, scene, name, geometry, values[0], material)
        elif material_kind == "light":
            add_light(bpy, scene, name, geometry, values[0], reference.LIGHT_EMISSION)
        else:
            material = make_diffuse_material(bpy, f"{name}.material", albedo)
            add_uv_sphere(bpy, scene, name, geometry, values[0], material)

    # B11 step 5 (ruling 5, docs/tasks/M6b/B11-node-material-parity.md): the world is pinned, so
    # sync_world takes the constant-colour branch with no warning. SPEC §9's scene is closed and
    # never misses (docs/spec.md:169), so the world contributes no radiance.
    scene.world = None
    add_camera(bpy, scene)
    render = scene.render
    render.engine = "PAINTERLY"
    render.resolution_x = IMAGE_SIZE
    render.resolution_y = IMAGE_SIZE
    render.resolution_percentage = 100


def main(argv: list[str]) -> int:
    """Author the scene into ``argv[1]``, a ``.blend`` file, with the core of ``argv[0]``.

    Args:
        argv: ``[<build_dir>, <out.blend>]``, the arguments after ``--`` on Blender's command line.

    Returns:
        The process exit status, 0.
    """
    if len(argv) != 2:
        raise SystemExit("make_reference_scene.py: expected <build_dir> <out.blend>")
    build_dir = Path(argv[0]).resolve()
    out_blend = Path(argv[1]).resolve()

    import bpy

    register_add_on(build_dir)
    check_socket_defaults()
    reference = importlib.import_module("painterly.sync.reference")
    diffuse_gain = float(reference.apply_reference_knobs()["diffuse_gain"])

    scene = bpy.context.scene
    clear_scene(bpy)
    build_scene(bpy, scene, reference, diffuse_gain)
    # SPEC §6 and §8: the reference blend is read in smallpaint units, so its 120 W light stays
    # smallpaint's emission and the film keeps its L/255 mapping. The display-settings operator
    # below sets the same units; this line makes the choice explicit.
    scene.painterly.units = "smallpaint"
    # SPEC §8: the Standard view transform, dither 0 and the sRGB display, which Display Referred
    # needs. The operator is the add-on's own, so the file gets the same settings a user would set.
    bpy.ops.render.painterly_apply_display_settings()

    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), check_existing=False)
    print(f"make_reference_scene: wrote {out_blend}")
    return 0


if __name__ == "__main__":
    # `--python file -- a b c`: everything after the "--" is in sys.argv.
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
