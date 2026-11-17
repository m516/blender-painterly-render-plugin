# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the demo scenes as the bundled asset library of the add-on (V1X-EXACT-10).

``make demo-assets`` runs this inside Blender::

    <blender> -b --factory-startup --python-exit-code 1 --python tools/make_demo_assets.py -- \
        <build_dir> <out_dir>

It writes ``<out_dir>/painterly_demo_scenes.blend``, one Scene asset per demo scene, and
``<out_dir>/blender_assets.cats.txt``, the catalog ``Painterly/Demo Scenes``. ``make extension``
packs both into the extension's ``assets/`` folder, which ``src/blender/addon/assets.py`` registers
as the library "Painterly Demo Scenes".

The four scenes, in the file's order:

1. "Smallpaint Reference (GUI)": the SPEC §9 scene. Its builder is EXACT-08's
   (``tools/make_exact_reference.py``): the Smallpaint Reference preset, the ten objects, the
   camera and the engine, through the same functions, imported, not copied. A scene of this file
   renders bit-identical to the oracle when appended and rendered at 64 px and 4 passes
   (``tests/blender_it/test_demo_assets_it.py``).
2. "Painterly Materials", "Painterly Textures", "Painterly Suzanne": the showcase scenes of
   experiment 022 (``experiments/022-2026-11-17-painterly-look-metric/showcase_seeded.py`` at commit
   e923ab1), ported to this file. Their material, texture and mesh builders are the experiment's own
   functions, with ``bounce = smallpaint`` (the Painterly look) and the showcase's settings: 480 x
   360 at 256 passes, seed 1, the AgX view with no look, exposure 0 and gamma 1, sRGB display. The
   experiment's cycles mode is not ported.

Every scene is built in its own ``bpy.context.temp_override(scene=...)``, so the operators of the
Blender interface act on that scene. Each gets:

- ``scene.asset_mark()``, the catalog ``CATALOG_UUID`` (``Painterly/Demo Scenes``) and a one-line
  description;
- a preview: a small Painterly render of the scene's own settings, with the render size and the
  passes cut to ``PREVIEW_PASSES`` for the render, saved as the scene's preview image. The render
  settings are restored afterwards, so the asset carries the scene's settings, not the preview's.

The module imports ``bpy`` at import time: it runs only inside Blender.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

TOOLS_DIR = Path(__file__).resolve().parent
EXACT_REFERENCE = TOOLS_DIR / "make_exact_reference.py"
# The asset file and catalog that the extension's `assets/` folder carries.
BLEND_NAME = "painterly_demo_scenes.blend"
CATALOG_NAME = "blender_assets.cats.txt"
# A fixed UUID (uuid4, generated once), so that a rebuild keeps the catalog the assets refer to.
CATALOG_UUID = "4ddedbd3-75ed-4207-9aac-13d7617a2104"
CATALOG_PATH = "Painterly/Demo Scenes"
CATALOG_SIMPLE_NAME = "Demo Scenes"
# The preview: a small render of the scene's own settings. Its passes are the ones the render uses
# while the preview is made; the scene keeps its own passes.
PREVIEW_PASSES = 16
PREVIEW_SQUARE = (128, 128)
PREVIEW_SHOWCASE = (128, 96)
# The showcase scenes' settings (experiment 022's defaults): size, passes, seed.
SHOWCASE_WIDTH = 480
SHOWCASE_HEIGHT = 360
SHOWCASE_PASSES = 256
SHOWCASE_SEED = 1
# The add-on's engine and its `bounce` of the showcase scenes: smallpaint, the Painterly look.
ENGINE = "PAINTERLY"
BOUNCE = "smallpaint"

WHITE = (1.0, 1.0, 1.0, 1.0)
GREY = (0.5, 0.5, 0.5, 1.0)


def _load_exact_reference():
    """Import EXACT-08's builder by path (tools/ is not a package), used as it is."""
    spec = importlib.util.spec_from_file_location("make_exact_reference", EXACT_REFERENCE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {EXACT_REFERENCE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------------------------
# The showcase builders of experiment 022 (showcase_seeded.py, e923ab1), ported.
# ---------------------------------------------------------------------------------------------


def _new_material(name: str):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    return mat


def _principled(name: str, inputs: dict):
    """A Principled BSDF material with the given socket defaults."""
    mat = _new_material(name)
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    for socket, value in inputs.items():
        bsdf.inputs[socket].default_value = value
    return mat


def _shader(name: str, make):
    """A material whose Surface is the output socket that ``make(nodes, links)`` returns."""
    mat = _new_material(name)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(make(nodes, links), out.inputs["Surface"])
    return mat


def _emission(name: str, strength: float):
    def make(nodes, links):
        emit = nodes.new("ShaderNodeEmission")
        emit.inputs["Color"].default_value = WHITE
        emit.inputs["Strength"].default_value = strength
        return emit.outputs["Emission"]

    return _shader(name, make)


def _floor_material():
    return _principled("floor", {"Base Color": GREY, "Roughness": 1.0, "Specular IOR Level": 0.0})


def _dim_world(scene) -> None:
    world = bpy.data.worlds.new("dim")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.5, 0.55, 0.6, 1.0)
    background.inputs["Strength"].default_value = 0.1
    scene.world = world


def _camera(scene, location, target) -> None:
    cam = bpy.data.cameras.new("camera")
    cam.lens = 50.0
    obj = bpy.data.objects.new("camera", cam)
    obj.location = location
    obj.rotation_euler = (Vector(target) - Vector(location)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(obj)
    scene.camera = obj


def _quad(name: str, centre, size, material, target=None) -> None:
    """A flat quad of ``size`` (x, y) units. Its +Z normal faces ``target`` when given."""
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=centre)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (size[0], size[1], 1.0)
    if target is not None:
        obj.rotation_euler = (Vector(target) - Vector(centre)).to_track_quat("Z", "Y").to_euler()
    obj.data.materials.append(material)


def _sphere(name: str, location, radius: float, material):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64, ring_count=32, radius=radius, location=location
    )
    obj = bpy.context.active_object
    obj.name = name
    for poly in obj.data.polygons:
        poly.use_smooth = True
    obj.data.materials.append(material)
    return obj


def _textured(name: str, node_type: str, inputs: dict, output: str):
    """Principled base colour driven by one procedural texture node."""
    mat = _principled(name, {"Roughness": 0.5})
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    tex = nodes.new(node_type)
    for socket, value in inputs.items():
        tex.inputs[socket].default_value = value
    links.new(tex.outputs[output], nodes["Principled BSDF"].inputs["Base Color"])
    return mat


def _normal_image(size: int = 256):
    """A tangent-space normal map of smooth bumps, generated in memory and packed into the file.

    The pixels are packed, because a generated image keeps only its size in a ``.blend`` file.
    """
    u = (np.arange(size) + 0.5) / size
    uu, vv = np.meshgrid(u, u)
    height = 0.5 * np.sin(2 * np.pi * 8 * uu) * np.sin(2 * np.pi * 6 * vv)
    dh_dv, dh_du = np.gradient(height, 1.0 / size)
    nx = -0.03 * dh_du
    ny = -0.03 * dh_dv
    length = np.sqrt(nx * nx + ny * ny + 1.0)
    rgba = np.ones((size, size, 4), dtype=np.float32)
    rgba[..., 0] = nx / length * 0.5 + 0.5
    rgba[..., 1] = ny / length * 0.5 + 0.5
    rgba[..., 2] = 1.0 / length * 0.5 + 0.5
    img = bpy.data.images.new("showcase-normal", size, size)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    img.pack()
    return img


def _normal_mapped(name: str, image):
    mat = _principled(name, {"Base Color": GREY, "Roughness": 0.5})
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    nmap = nodes.new("ShaderNodeNormalMap")
    nmap.space = "TANGENT"
    nmap.inputs["Strength"].default_value = 1.0
    links.new(tex.outputs["Color"], nmap.inputs["Color"])
    links.new(nmap.outputs["Normal"], nodes["Principled BSDF"].inputs["Normal"])
    return mat


def _displaced(name: str):
    """A noise texture into the Material Output's Displacement, used as bump."""
    mat = _principled(name, {"Base Color": GREY, "Roughness": 0.5})
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 6.0
    links.new(noise.outputs["Fac"], nodes["Material Output"].inputs["Displacement"])
    if hasattr(mat, "displacement_method"):
        mat.displacement_method = "BUMP"
    else:
        print("make_demo_assets: note: no Material.displacement_method; left at its default")
    return mat


def _nodes_in_order(
    names_and_materials, spacing: float, y: float = 0.0, z: float = 0.9, radius: float = 0.85
):
    """Spheres in a row along X, the row centred on the origin."""
    count = len(names_and_materials)
    middle = (count - 1) / 2.0
    for i, (name, mat) in enumerate(names_and_materials):
        _sphere(name, ((i - middle) * spacing, y, z), radius, mat)


def build_materials(scene) -> None:
    """The showcase "materials" scene: one sphere per material, under an emissive key."""
    _dim_world(scene)
    _camera(scene, (0.0, -17.0, 3.0), (0.0, 0.0, 0.9))
    _quad("floor", (0.0, 0.0, 0.0), (40.0, 40.0), _floor_material())
    _quad("key", (0.0, 0.0, 7.0), (14.0, 5.0), _emission("key", 4.0), target=(0.0, 0.0, 0.0))

    bump_mat = _principled("bump", {"Base Color": GREY, "Roughness": 0.5})
    nodes, links = bump_mat.node_tree.nodes, bump_mat.node_tree.links
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 14.0
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.4
    bump.inputs["Distance"].default_value = 0.05
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], nodes["Principled BSDF"].inputs["Normal"])

    def sheen(nodes, links):
        node = nodes.new("ShaderNodeBsdfSheen")
        node.inputs["Color"].default_value = (0.7, 0.25, 0.55, 1.0)
        node.inputs["Roughness"].default_value = 0.3
        return node.outputs["BSDF"]

    def toon(nodes, links):
        node = nodes.new("ShaderNodeBsdfToon")
        node.inputs["Color"].default_value = (0.2, 0.6, 0.9, 1.0)
        node.inputs["Size"].default_value = 0.5
        node.inputs["Smooth"].default_value = 0.0
        return node.outputs["BSDF"]

    row = [
        (
            "metal",
            _principled(
                "metal",
                {"Base Color": (0.95, 0.93, 0.88, 1.0), "Metallic": 1.0, "Roughness": 0.3},
            ),
        ),
        (
            "glass",
            _principled(
                "glass",
                {"Base Color": WHITE, "Roughness": 0.0, "Transmission Weight": 1.0, "IOR": 1.45},
            ),
        ),
        (
            "plastic",
            _principled(
                "plastic",
                {"Base Color": (0.7, 0.1, 0.1, 1.0), "Metallic": 0.0, "Roughness": 0.4},
            ),
        ),
        ("sheen", _shader("sheen", sheen)),
        ("toon", _shader("toon", toon)),
        ("bump", bump_mat),
    ]  # fmt: skip
    _nodes_in_order(row, spacing=2.0)


def build_textures(scene) -> None:
    """The showcase "textures" scene: procedural and image-driven materials under a key light."""
    _dim_world(scene)
    _camera(scene, (0.0, -20.0, 3.2), (0.0, 0.0, 0.9))
    _quad("floor", (0.0, 0.0, 0.0), (40.0, 40.0), _floor_material())
    _quad("key", (0.0, 0.0, 8.0), (16.0, 6.0), _emission("key", 4.0), target=(0.0, 0.0, 0.0))

    image = _normal_image()
    row = [
        ("noise", _textured("noise", "ShaderNodeTexNoise", {"Scale": 5.0}, "Color")),
        ("voronoi", _textured("voronoi", "ShaderNodeTexVoronoi", {"Scale": 6.0}, "Color")),
        ("wave", _textured("wave", "ShaderNodeTexWave", {"Scale": 3.0}, "Color")),
        ("magic", _textured("magic", "ShaderNodeTexMagic", {"Scale": 4.0}, "Color")),
        ("checker", _textured("checker", "ShaderNodeTexChecker", {"Scale": 6.0}, "Color")),
        ("normalmap", _normal_mapped("normalmap", image)),
        ("displacement", _displaced("displacement")),
    ]  # fmt: skip
    _nodes_in_order(row, spacing=1.9)


def build_suzanne(scene) -> None:
    """The showcase "suzanne" scene: a subdivided monkey under two emissive quads."""
    _dim_world(scene)
    _camera(scene, (0.0, -8.0, 2.6), (0.0, 0.0, 1.0))
    _quad("floor", (0.0, 0.0, 0.0), (40.0, 40.0), _floor_material())

    bpy.ops.mesh.primitive_monkey_add(size=2.0, location=(0.0, 0.0, 1.0))
    monkey = bpy.context.active_object
    monkey.name = "suzanne"
    for poly in monkey.data.polygons:
        poly.use_smooth = True
    modifier = monkey.modifiers.new("Subdivision", "SUBSURF")
    modifier.levels = 1
    modifier.render_levels = 2
    monkey.data.materials.append(
        _principled("warm", {"Base Color": (0.9, 0.45, 0.2, 1.0), "Roughness": 0.4})
    )

    _quad("key", (-3.5, -3.5, 4.5), (3.0, 3.0), _emission("key", 12.0), target=(0.0, 0.0, 1.0))
    _quad("fill", (3.5, -3.0, 2.5), (3.0, 3.0), _emission("fill", 3.0), target=(0.0, 0.0, 1.0))


def configure_showcase(scene) -> None:
    """The showcase's render settings: the Painterly look (smallpaint bounce), AgX, 8-bit PNG."""
    render = scene.render
    render.engine = ENGINE
    render.resolution_x = SHOWCASE_WIDTH
    render.resolution_y = SHOWCASE_HEIGHT
    render.resolution_percentage = 100
    render.image_settings.file_format = "PNG"
    render.image_settings.color_depth = "8"
    render.image_settings.color_mode = "RGB"
    scene.display_settings.display_device = "sRGB"
    view = scene.view_settings
    view.view_transform = "AgX"
    view.look = "None"
    view.exposure = 0.0
    view.gamma = 1.0
    settings = scene.painterly
    settings.passes = SHOWCASE_PASSES
    settings.seed = SHOWCASE_SEED
    settings.seed_per_frame = False
    settings.bounce = BOUNCE


# ---------------------------------------------------------------------------------------------
# The demo scenes, the preview and the asset marks.
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DemoScene:
    """One demo scene: its name, one-line description, builder and preview size."""

    name: str
    description: str
    build: Callable[[object], None]
    preview_size: tuple[int, int]


def _preview_pixels(scene, width: int, height: int) -> np.ndarray:
    """Render ``scene`` small with ``PREVIEW_PASSES`` and return its display RGBA floats, (w*h*4,).

    The render size, the passes and the image format are restored afterwards.
    """
    render = scene.render
    image = render.image_settings
    settings = scene.painterly
    saved = (
        render.resolution_x,
        render.resolution_y,
        render.resolution_percentage,
        settings.passes,
        image.file_format,
        image.color_depth,
        image.color_mode,
    )
    try:
        render.resolution_x = width
        render.resolution_y = height
        render.resolution_percentage = 100
        settings.passes = PREVIEW_PASSES
        image.file_format = "PNG"
        image.color_depth = "8"
        image.color_mode = "RGBA"
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "preview.png"
            bpy.ops.render.render()
            bpy.data.images["Render Result"].save_render(filepath=str(png), scene=scene)
            loaded = bpy.data.images.load(str(png))
            try:
                if tuple(loaded.size) != (width, height):
                    raise RuntimeError(f"the preview is {tuple(loaded.size)}, not {width}x{height}")
                pixels = np.empty(width * height * 4, dtype=np.float32)
                loaded.pixels.foreach_get(pixels)
            finally:
                bpy.data.images.remove(loaded)
    finally:
        (
            render.resolution_x,
            render.resolution_y,
            render.resolution_percentage,
            settings.passes,
            image.file_format,
            image.color_depth,
            image.color_mode,
        ) = saved
    return pixels


def _set_preview(scene, width: int, height: int, pixels: np.ndarray) -> None:
    """Store the pixels as the scene's preview image (Blender's ImagePreview)."""
    scene.preview_ensure()
    preview = scene.preview
    preview.image_size = (width, height)
    preview.image_pixels_float = pixels.tolist()


def _mark_asset(scene, description: str) -> None:
    scene.asset_mark()
    scene.asset_data.catalog_id = CATALOG_UUID
    scene.asset_data.description = description


def build_smallpaint_reference(scene) -> None:
    """The SPEC §9 scene through EXACT-08's builder: the preset, objects, camera and engine.

    The steps are the builder's own (``build_scene`` after its add-on registration): the same
    functions in the same order, minus the object deletion, which a new scene does not need.
    """
    exact = _load_exact_reference()
    reference = importlib.import_module("painterly.sync.reference")
    exact.apply_preset(bpy)
    exact.build_objects(bpy, reference)
    exact.add_camera(bpy)
    scene.camera = bpy.data.objects[exact.CAMERA_NAME]
    scene.world = None
    scene.render.engine = ENGINE


def _showcase(builder: Callable[[object], None]) -> Callable[[object], None]:
    """A showcase scene's builder: the showcase's settings first, then its objects."""

    def build(scene) -> None:
        configure_showcase(scene)
        builder(scene)

    return build


DEMO_SCENES = (
    DemoScene(
        "Smallpaint Reference (GUI)",
        "SPEC section 9 scene, built in the Blender interface, with the Reference preset.",
        build_smallpaint_reference,
        PREVIEW_SQUARE,
    ),
    DemoScene(
        "Painterly Materials",
        "Showcase of Painterly materials: metal, glass, plastic, sheen, toon and bump.",
        _showcase(build_materials),
        PREVIEW_SHOWCASE,
    ),
    DemoScene(
        "Painterly Textures",
        "Showcase of procedural textures, a normal map and displacement under Painterly.",
        _showcase(build_textures),
        PREVIEW_SHOWCASE,
    ),
    DemoScene(
        "Painterly Suzanne",
        "A subdivided Suzanne lit by two emissive quads, with the Painterly look.",
        _showcase(build_suzanne),
        PREVIEW_SHOWCASE,
    ),
)


def build_demo_scene(scene, demo: DemoScene) -> None:
    """Build ``demo`` into ``scene``, then give it its preview and its asset mark."""
    # The window shows the scene being built, and the context names its view layer: the active
    # object and the operators' selection belong to that layer, not to the window's first scene.
    bpy.context.window.scene = scene
    with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers[0]):
        demo.build(scene)
        width, height = demo.preview_size
        pixels = _preview_pixels(scene, width, height)
        _set_preview(scene, width, height, pixels)
    _mark_asset(scene, demo.description)


def write_catalog(out_dir: Path) -> None:
    """The asset catalog file: one line, ``UUID:catalog/path:simple name``, in Blender's format."""
    text = (
        "# This is an Asset Catalog Definition file for Blender.\n"
        "#\n"
        "# Empty lines and lines starting with `#` will be ignored.\n"
        "# The first non-ignored line should be the version indicator.\n"
        '# Other lines are of the format "UUID:catalog/path/for/assets:simple catalog name"\n'
        "\n"
        "VERSION 1\n"
        "\n"
        f"{CATALOG_UUID}:{CATALOG_PATH}:{CATALOG_SIMPLE_NAME}\n"
    )
    (out_dir / CATALOG_NAME).write_text(text, encoding="utf-8")


def main(argv: list[str]) -> int:
    """Build the demo scenes into ``argv[1]``, with the add-on of ``argv[0]``'s build.

    Args:
        argv: ``[<build_dir>, <out_dir>]``, the arguments after ``--`` on Blender's command line.

    Returns:
        The process exit status, 0.
    """
    if len(argv) != 2:
        raise SystemExit("make_demo_assets.py: expected <build_dir> <out_dir>")
    build_dir = Path(argv[0]).resolve()
    out_dir = Path(argv[1]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # A factory reset leaves one empty scene, which the first demo scene takes; the others are new.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    exact = _load_exact_reference()
    exact.register_add_on(build_dir)
    for index, demo in enumerate(DEMO_SCENES):
        if index == 0:
            scene = bpy.data.scenes[0]
            scene.name = demo.name
        else:
            scene = bpy.data.scenes.new(demo.name)
        build_demo_scene(scene, demo)
        print(f"make_demo_assets: built {scene.name!r}", flush=True)

    blend = out_dir / BLEND_NAME
    # Blender keeps the previous file as `<name>.blend1` when it saves over one: the library holds
    # the new file alone, so both the file and its backup are removed first.
    for stale in (blend, blend.with_name(blend.name + "1")):
        stale.unlink(missing_ok=True)
    bpy.context.window.scene = bpy.data.scenes[0]
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), check_existing=False)
    write_catalog(out_dir)
    print(f"make_demo_assets: wrote {blend} and {out_dir / CATALOG_NAME}")
    return 0


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    sys.exit(main(arguments))
