# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Author the SPEC §9 scene through Blender's interface, as a ``.blend`` file (V1X-EXACT-08, T1).

``tests/blender_it/test_exact_reference_blend.py`` runs this inside Blender::

    <blender> -b --factory-startup --python-exit-code 1 --python tools/make_exact_reference.py -- \
        <build_dir> <out.blend>

Every value is typed where a user types it. The builder uses only operators of the Blender
interface (``bpy.ops``), the Painterly preset ``Smallpaint Reference`` (SPEC §8), node edits the
Shader Editor offers (add a node, set a socket default, link two sockets), and assignments to
properties that a Painterly panel draws. ``tests/blender/test_exact_reference_is_ui_only.py`` checks
that rule against the panels and the source of this file.

The table is :data:`painterly.sync.reference.REFERENCE_SCENE`, the single source of SPEC §9. Its
points and normals are in smallpaint's own axes, and the builder types them in camera-aligned axes
(SPEC §1, §9): a point ``(x, y, z)`` is the location ``(y, −x, z)``, a normal ``(n_x, n_y, n_z)`` is
``(n_y, −n_x, n_z)``, and radii and offsets stay as they are. The light goes to ``(0, 1.9, −3)``.
The camera is a camera object at the origin with no rotation and ``smallpaint_camera`` on (SPEC §7),
so its rays are smallpaint's. ``−0.0`` is never typed: the negation goes through ``0.0 − x``.

The module is ``bpy``-free at import time. :func:`camera_aligned_location` and
:func:`camera_aligned_normal` are pure functions.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ADDON_DIR = REPO_ROOT / "src" / "blender" / "addon"
ADDON_NAME = "painterly"
# The Smallpaint Reference preset (SPEC §8): chain image, 50 passes, seed 0, units smallpaint,
# scene_linear output, diffuse gain 0.1, spiral frame camera, 400 x 400, the Raw view.
PRESET_FILE = ADDON_DIR / "presets" / "painterly" / "render" / "Smallpaint_Reference.py"
# The preset menu's class (presets.py, PAINTERLY_PT_render_presets); script.execute_preset names it.
PRESET_MENU = "PAINTERLY_PT_render_presets"

# The ten SPEC §9 object names, in list order: the number is the object id, so the first two digits
# of a name are its SPEC §9 id. Tests map the core's object ids to ids through these names.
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
CAMERA_NAME = "sp_camera"

# The light (SPEC §9 id 9): Power 120 W and Radius 0.5, which the Light panel draws (SPEC §6).
LIGHT_POWER_W = 120.0
LIGHT_RADIUS = 0.5
# The mesh tessellation of a sphere's viewport shape. The core never reads it (EXACT-02).
SPHERE_SEGMENTS = 64
SPHERE_RINGS = 32
# The viewport plane's half-size, in Blender units. Only the viewport shows it.
PLANE_VIEW_SIZE = 100.0

# The Blender types of the node tree (Shader Editor "Add" menu).
GLOSSY = "ShaderNodeBsdfGlossy"
GLASS = "ShaderNodeBsdfGlass"
DIFFUSE = "ShaderNodeBsdfDiffuse"
OUTPUT = "ShaderNodeOutputMaterial"
WHITE = (1.0, 1.0, 1.0, 1.0)
GLASS_IOR = 1.5


def camera_aligned_location(point) -> tuple[float, float, float]:
    """A SPEC §9 point in smallpaint's axes, typed in camera-aligned axes (SPEC §1, §9).

    ``(x, y, z)`` becomes ``(y, −x, z)``. The negation is ``0.0 − x``, so a zero stays ``+0.0``.

    Args:
        point: the three coordinates of the point in smallpaint's axes.

    Returns:
        The three coordinates the artist types as the object's location.
    """
    x, y, z = (float(c) for c in point)
    return (y, 0.0 - x, z)


def camera_aligned_normal(normal) -> tuple[float, float, float]:
    """A SPEC §9 plane normal in camera-aligned axes: ``(n_x, n_y, n_z)`` becomes ``(n_y, −n_x,
    n_z)``."""
    return camera_aligned_location(normal)


def light_location() -> tuple[float, float, float]:
    """The light's location in camera-aligned axes, ``(0, 1.9, −3)`` (SPEC §9)."""
    return camera_aligned_location((-1.9, 0.0, -3.0))


def register_add_on(build_dir: Path):
    """Register the add-on from ``src/blender/addon`` as the package ``painterly``.

    ``<build_dir>/src/blender`` goes first on ``sys.path``, so the native ``_painterly`` module is
    the
    one built in ``build_dir``. Called after ``read_factory_settings``, which would unregister it.

    Args:
        build_dir: the CMake build directory that holds ``src/blender/_painterly*.so``.

    Returns:
        The registered package module.

    Raises:
        RuntimeError: if the package cannot be loaded from ``src/blender/addon``.
    """
    import importlib.util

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


def apply_preset(bpy) -> None:
    """Apply the Smallpaint Reference preset from the Render panel's preset menu."""
    bpy.ops.script.execute_preset(filepath=str(PRESET_FILE), menu_idname=PRESET_MENU)


def new_material(bpy, obj, name: str, shader: str, inputs: dict, distribution: str | None = None):
    """A material on ``obj`` whose Material Output takes one shader, set in the Shader Editor.

    ``material.new`` (the New button of the material slot) makes the material with a Principled
    BSDF. The Principled node is removed, the shader is added and linked to the output's Surface,
    and its sockets are set. ``distribution`` is the shader's Distribution menu.
    """
    bpy.context.view_layer.objects.active = obj
    if not obj.material_slots:
        bpy.ops.object.material_slot_add()
    before = set(bpy.data.materials)
    bpy.ops.material.new()
    # In background Blender material.new makes the datablock but leaves the slot empty, so the
    # slot's
    # material field, which the material panel draws, takes it.
    (material,) = [m for m in bpy.data.materials if m not in before]
    obj.material_slots[obj.active_material_index].material = material
    material.name = name
    tree = material.node_tree
    output = next(node for node in tree.nodes if node.bl_idname == OUTPUT)
    keep = output.name
    for node in list(tree.nodes):
        if node.name != keep:
            tree.nodes.remove(node)
    output = tree.nodes[keep]
    node = tree.nodes.new(shader)
    if distribution is not None:
        node.distribution = distribution
    for socket, value in inputs.items():
        node.inputs[socket].default_value = value
    tree.links.new(node.outputs["BSDF"], output.inputs["Surface"])
    return material


def add_sphere(bpy, name: str, location, radius: float):
    """A UV sphere of ``radius`` at ``location``, with its Painterly shape set to SPHERE.

    The sphere's mesh is the viewport shape. The analytic sphere is the object's location and
    ``sphere_radius`` (EXACT-02), so the mesh radius is typed the same.
    """
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=SPHERE_SEGMENTS,
        ring_count=SPHERE_RINGS,
        radius=radius,
        location=location,
    )
    obj = bpy.context.object
    obj.name = name
    bpy.ops.object.shade_smooth()
    obj.painterly.shape = "SPHERE"
    obj.painterly.sphere_radius = radius
    obj.painterly.ghost = True
    return obj


def add_plane(bpy, name: str, normal, offset: float):
    """A plane of normal ``normal`` and offset ``offset`` (``n·p + d = 0``), with Painterly shape
    PLANE.

    The object sits at the foot point ``−d·n`` for the viewport. The core reads only the Normal and
    the Offset, which the Object panel draws for shape Plane (EXACT-03).
    """
    foot = tuple(0.0 - offset * component for component in normal)
    bpy.ops.mesh.primitive_plane_add(size=PLANE_VIEW_SIZE, location=foot)
    obj = bpy.context.object
    obj.name = name
    obj.painterly.shape = "PLANE"
    obj.painterly.plane_normal = tuple(normal)
    obj.painterly.plane_offset = offset
    return obj


def add_light(bpy, name: str):
    """The SPEC §9 light: a point lamp of Power 120 W and Radius 0.5 at ``light_location()``."""
    bpy.ops.object.light_add(type="POINT", location=light_location())
    obj = bpy.context.object
    obj.name = name
    obj.data.name = name
    obj.data.energy = LIGHT_POWER_W
    obj.data.shadow_soft_size = LIGHT_RADIUS
    return obj


def add_camera(bpy):
    """The camera object at the origin with no rotation, and smallpaint_camera on (SPEC §7)."""
    bpy.ops.object.camera_add(location=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0))
    obj = bpy.context.object
    obj.name = CAMERA_NAME
    obj.data.name = CAMERA_NAME
    obj.data.painterly.smallpaint_camera = True
    return obj


def build_objects(bpy, reference) -> None:
    """Add the ten SPEC §9 objects, from the table of ``reference`` and the Blender interface.

    Each object is created by its primitive operator, given its material through the material
    slot's New button and the Shader Editor, and its Painterly values through the Object panel.

    Raises:
        RuntimeError: if the table and the object names differ in length.
    """
    if len(OBJECT_NAMES) != len(reference.REFERENCE_SCENE):
        raise RuntimeError("OBJECT_NAMES and SPEC §9 have different lengths")
    for name, (kind, geometry, values, colour, material_kind) in zip(
        OBJECT_NAMES, reference.REFERENCE_SCENE, strict=True
    ):
        if kind == "plane":
            normal = camera_aligned_normal(geometry)
            add_plane(bpy, name, normal, values[0])
            new_material(
                bpy,
                bpy.context.object,
                f"{name}.material",
                DIFFUSE,
                {"Color": (*colour, 1.0)},
            )
            continue
        location = camera_aligned_location(geometry)
        radius = values[0]
        if material_kind == "light":
            add_light(bpy, name)
            continue
        if material_kind == "mirror":
            material_kind_inputs = {"Color": WHITE, "Roughness": 0.0}
            shader, distribution = GLOSSY, "GGX"
        elif material_kind == "glass":
            material_kind_inputs = {"Color": WHITE, "Roughness": 0.0, "IOR": GLASS_IOR}
            shader, distribution = GLASS, "GGX"
        else:
            material_kind_inputs = {"Color": (*colour, 1.0)}
            shader, distribution = DIFFUSE, None
        obj = add_sphere(bpy, name, location, radius)
        new_material(bpy, obj, f"{name}.material", shader, material_kind_inputs, distribution)


def build_scene(bpy, build_dir: Path) -> None:
    """Build the scene in the open file: the objects, the camera, the engine and the world.

    Args:
        bpy: the ``bpy`` module.
        build_dir: the CMake build directory, so the add-on registers against its ``_painterly``.
    """
    register_add_on(build_dir)
    reference = importlib.import_module(f"{ADDON_NAME}.sync.reference")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    apply_preset(bpy)
    build_objects(bpy, reference)
    add_camera(bpy)
    bpy.context.scene.camera = bpy.data.objects[CAMERA_NAME]
    # The world is unlinked: SPEC §9's scene is closed and contributes no radiance (B11 step 5).
    bpy.context.scene.world = None
    bpy.context.scene.render.engine = "PAINTERLY"


def main(argv: list[str]) -> int:
    """Author the scene into ``argv[1]``, with the add-on of ``argv[0]``'s build.

    Args:
        argv: ``[<build_dir>, <out.blend>]``, the arguments after ``--`` on Blender's command line.

    Returns:
        The process exit status, 0.
    """
    if len(argv) != 2:
        raise SystemExit("make_exact_reference.py: expected <build_dir> <out.blend>")
    build_dir = Path(argv[0]).resolve()
    out_blend = Path(argv[1]).resolve()

    import bpy

    # A factory reset first: it leaves the default Cube, Light and Camera, which the build deletes.
    bpy.ops.wm.read_factory_settings()
    build_scene(bpy, build_dir)
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), check_existing=False)
    print(f"make_exact_reference: wrote {out_blend}")
    return 0


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
