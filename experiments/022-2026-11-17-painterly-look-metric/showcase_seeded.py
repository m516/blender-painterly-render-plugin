# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""[Experiment 022 copy: adds --seed and a linear .npy next to the PNG; otherwise the
showcase-6a1a221 driver.]
Render one showcase scene in one mode to an 8-bit sRGB PNG.

Run with the project venv, plain Python, from anywhere::

    <repo>/.venv/bin/python -I <this file> <scene> <mode> [--out PNG] [--width 480] [--height 360]
                                           [--passes 256] [--samples 256]
    <repo>/.venv/bin/python -I <this file> --stats <png>

scene: reference | materials | textures | suzanne
mode:  painterly-smallpaint | painterly-cycles | cycles

The driver starts Blender in the background once per render. The Painterly modes first install the
built extension zip (build/extension/zip_path.txt of the worktree) into a throwaway Blender user
profile, as tests/blender_it/test_cycles_glossy.py:_install does, and then the same file runs inside
Blender (``--python <this file> -- --worker ...``) to build the scene, set the engine and render.

- ``reference`` opens build/scenes/smallpaint_reference.blend (of the worktree) unchanged, apart
from
  the render size, the Painterly pass count and the view transform, which all modes share.
- The other three scenes are built here with emissive mesh quads as the only lights (no point or
  spot lights) and a dim uniform world.

All modes: 480 x 360 by default, view transform AgX with look None, exposure 0, gamma 1, 8-bit RGB
PNG. Painterly: ``scene.painterly.passes`` and ``scene.painterly.bounce`` (smallpaint or cycles).
Cycles: CPU, ``samples`` samples, adaptive sampling off, denoising off.

Every render prints a ``showcase:`` line with its wall time, then the min, max, mean and std of the
PNG (the driver's own PNG decoder, numpy only).
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

import numpy as np

REPO = Path("/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin")
WORKTREE = REPO / ".tmp/haiku/wt/t-showcase"
BLENDER = REPO / ".cache/blender/blender-5.2.2-linux-x64/blender"
SHOWCASE_DIR = Path(
    "/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/showcase-6a1a221"
)
REFERENCE_BLEND = WORKTREE / "build/scenes/smallpaint_reference.blend"
ZIP_PATH_FILE = WORKTREE / "build/extension/zip_path.txt"
EXTENSION = "bl_ext.user_default.painterly"

SCENES = ("reference", "materials", "textures", "suzanne")
MODES = ("painterly-smallpaint", "painterly-cycles", "cycles")

# The foreground limit is 10 minutes; every single Blender call here stays under 8.
INSTALL_TIMEOUT_S = 240
RENDER_TIMEOUT_S = 460

DEFAULT_WIDTH = 480
DEFAULT_HEIGHT = 360
DEFAULT_PASSES = 256
DEFAULT_SAMPLES = 256

# Blender bindings, bound inside Blender by _bind_blender(). Left unset in the driver process, which
# has no bpy and must not import it.
bpy = None
Vector = None


# ---------------------------------------------------------------------------------------------
# Driver (plain Python)
# ---------------------------------------------------------------------------------------------


def png_stats(path: Path) -> dict:
    """min, max, mean, std over the RGB bytes of an 8-bit, non-interlaced RGB or RGBA PNG."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    pos = 8
    idat: list[bytes] = []
    width = height = bit_depth = colour = interlace = None
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if bit_depth != 8 or interlace != 0 or colour not in (2, 6):
        raise ValueError(
            f"unsupported PNG: depth {bit_depth}, colour {colour}, interlace {interlace}"
        )
    bpp = 3 if colour == 2 else 4
    stride = width * bpp
    raw = zlib.decompress(b"".join(idat))
    rows = np.empty((height, stride), dtype=np.uint8)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        ft = raw[pos]
        line = raw[pos + 1 : pos + 1 + stride]
        pos += 1 + stride
        cur = bytearray(stride)
        for i in range(stride):
            x = line[i]
            a = cur[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 0:
                v = x
            elif ft == 1:
                v = x + a
            elif ft == 2:
                v = x + b
            elif ft == 3:
                v = x + ((a + b) >> 1)
            elif ft == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                v = x + pred
            else:
                raise ValueError(f"bad PNG filter type {ft}")
            cur[i] = v & 0xFF
        rows[y] = np.frombuffer(bytes(cur), dtype=np.uint8)
        prev = cur
    px = rows.reshape(height, width, bpp)[..., :3].astype(np.float64)
    colours = np.unique(px.reshape(-1, 3), axis=0).shape[0]
    return {
        "width": width,
        "height": height,
        "min": float(px.min()),
        "max": float(px.max()),
        "mean": float(px.mean()),
        "std": float(px.std()),
        "distinct_colours": int(colours),
    }


def _describe(path: Path) -> str:
    s = png_stats(path)
    return (
        f"showcase: stats {path.name} {s['width']}x{s['height']} min {s['min']:.0f} "
        f"max {s['max']:.0f} mean {s['mean']:.2f} std {s['std']:.2f} "
        f"distinct_colours {s['distinct_colours']}"
    )


def _run(cmd: list[str], env: dict, what: str, timeout: float) -> subprocess.CompletedProcess:
    started = time.perf_counter()
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    elapsed = time.perf_counter() - started
    if proc.returncode != 0:
        raise SystemExit(
            f"showcase: {what} failed with status {proc.returncode} after {elapsed:.1f} s\n"
            f"stdout tail:\n{proc.stdout[-3000:]}\nstderr tail:\n{proc.stderr[-3000:]}"
        )
    return proc


def drive(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scene", choices=SCENES)
    ap.add_argument("mode", choices=MODES)
    ap.add_argument("--out", type=Path, help="PNG path (default: <scene>__<mode>.png here)")
    ap.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    ap.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    ap.add_argument("--passes", type=int, default=DEFAULT_PASSES, help="Painterly passes")
    ap.add_argument("--samples", type=int, default=DEFAULT_SAMPLES, help="Cycles samples")
    ap.add_argument(
        "--seed", type=int, default=1, help="Painterly and Cycles seed (experiment 022)"
    )
    args = ap.parse_args(argv)

    out = (args.out or SHOWCASE_DIR / f"{args.scene}__{args.mode}.png").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    work_root = SHOWCASE_DIR / "work"
    work_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run-", dir=work_root))
    try:
        profile = work / "blender-user"
        profile.mkdir()
        env = dict(os.environ)
        env["BLENDER_USER_RESOURCES"] = str(profile)
        env["TMPDIR"] = env["TMP"] = env["TEMP"] = str(work)
        base = [
            str(BLENDER),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
        ]

        if args.mode != "cycles":
            zip_path = Path(ZIP_PATH_FILE.read_text(encoding="utf-8").strip())
            if not zip_path.is_file():
                raise SystemExit(f"showcase: no extension zip at {zip_path}")
            _run(
                base
                + [
                    "--command",
                    "extension",
                    "install-file",
                    "-r",
                    "user_default",
                    "-e",
                    str(zip_path),
                ],
                env,
                "extension install",
                INSTALL_TIMEOUT_S,
            )

        cmd = base + [
            "--python", str(Path(__file__).resolve()), "--",
            "--worker",
            "--scene", args.scene,
            "--mode", args.mode,
            "--out", str(out),
            "--width", str(args.width),
            "--height", str(args.height),
            "--passes", str(args.passes),
            "--samples", str(args.samples),
            "--seed", str(args.seed),
            "--reference", str(REFERENCE_BLEND),
        ]  # fmt: skip
        started = time.perf_counter()
        proc = _run(cmd, env, f"render {args.scene} {args.mode}", RENDER_TIMEOUT_S)
        total = time.perf_counter() - started
        for line in proc.stdout.splitlines():
            if line.startswith("showcase:"):
                print(line, flush=True)
        if not out.is_file():
            raise SystemExit(f"showcase: Blender exited 0 but wrote no {out}")
        print(f"showcase: wrote {out} (Blender process wall {total:.1f} s)", flush=True)
        print(_describe(out), flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------------------------
# Worker (runs inside Blender)
# ---------------------------------------------------------------------------------------------


def _bind_blender() -> None:
    global bpy, Vector
    import bpy as _bpy
    from mathutils import Vector as _Vector

    bpy, Vector = _bpy, _Vector


WHITE = (1.0, 1.0, 1.0, 1.0)
GREY = (0.5, 0.5, 0.5, 1.0)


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
    """A flat quad of ``size`` (x, y) units. Its +Z normal faces ``target`` when given
    (emitters)."""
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
    """A tangent-space normal map of smooth bumps, generated in memory."""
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
        print("showcase: note: no Material.displacement_method; displacement method left default")
    return mat


def _nodes_in_order(
    names_and_materials,
    spacing: float,
    y: float = 0.0,
    z: float = 0.9,
    radius: float = 0.85,
    centre_index: float | None = None,
):
    """Spheres in a row along X, the row centred on the origin."""
    count = len(names_and_materials)
    middle = (count - 1) / 2.0 if centre_index is None else centre_index
    for i, (name, mat) in enumerate(names_and_materials):
        _sphere(name, ((i - middle) * spacing, y, z), radius, mat)


def _build_materials() -> None:
    scene = bpy.context.scene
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
                {
                    "Base Color": WHITE,
                    "Roughness": 0.0,
                    "Transmission Weight": 1.0,
                    "IOR": 1.45,
                },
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


def _build_textures() -> None:
    scene = bpy.context.scene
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
    ]
    _nodes_in_order(row, spacing=1.9)


def _build_suzanne() -> None:
    scene = bpy.context.scene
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


BUILDERS = {
    "materials": _build_materials,
    "textures": _build_textures,
    "suzanne": _build_suzanne,
}


def _configure(scene, args) -> None:
    render = scene.render
    render.resolution_x = args.width
    render.resolution_y = args.height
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

    if args.mode.startswith("painterly"):
        render.engine = "PAINTERLY"
        settings = scene.painterly
        settings.passes = args.passes
        settings.seed = args.seed
        settings.seed_per_frame = False
        settings.bounce = "smallpaint" if args.mode == "painterly-smallpaint" else "cycles"
        print(
            f"showcase: painterly bounce={settings.bounce} passes={settings.passes} "
            f"reference_scene={settings.reference_scene}",
            flush=True,
        )
    else:
        render.engine = "CYCLES"
        cycles = scene.cycles
        cycles.device = "CPU"
        cycles.samples = args.samples
        cycles.seed = args.seed
        cycles.use_animated_seed = False
        cycles.use_adaptive_sampling = False
        cycles.use_denoising = False
        print(f"showcase: cycles samples={cycles.samples} denoise=off", flush=True)


def worker(argv: list[str]) -> None:
    _bind_blender()
    import addon_utils

    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--scene", choices=SCENES, required=True)
    ap.add_argument("--mode", choices=MODES, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--width", type=int, required=True)
    ap.add_argument("--height", type=int, required=True)
    ap.add_argument("--passes", type=int, required=True)
    ap.add_argument("--samples", type=int, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--reference", type=Path, required=True)
    args = ap.parse_args(argv)

    if args.scene == "reference":
        bpy.ops.wm.open_mainfile(filepath=str(args.reference), load_ui=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        BUILDERS[args.scene]()
    scene = bpy.context.scene
    if scene.camera is None:
        raise RuntimeError(f"scene {args.scene} has no camera")

    if args.mode.startswith("painterly"):
        module = addon_utils.enable(EXTENSION, default_set=True)
        if module is None:
            raise RuntimeError(f"addon_utils.enable({EXTENSION!r}) returned None")

    _configure(scene, args)

    started = time.perf_counter()
    bpy.ops.render.render()
    wall = time.perf_counter() - started
    bpy.data.images["Render Result"].save_render(filepath=str(args.out), scene=scene)
    # Experiment 022: the linear Combined pass as float32 (H, W, 4), bottom row first, next to the
    # PNG.
    import numpy as np

    result = bpy.data.images["Render Result"]
    exr = args.out.with_suffix(".exr")
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    result.save_render(filepath=str(exr), scene=scene)
    img = bpy.data.images.load(str(exr))
    flat = np.empty(img.size[0] * img.size[1] * img.channels, dtype=np.float32)
    img.pixels.foreach_get(flat)
    np.save(args.out.with_suffix(".npy"), flat.reshape(img.size[1], img.size[0], img.channels))
    exr.unlink()
    print(
        f"showcase: render {args.scene} {args.mode} {args.width}x{args.height} wall {wall:.2f} s",
        flush=True,
    )


def main() -> None:
    argv = sys.argv
    if "--worker" in argv:
        worker(argv[argv.index("--") + 1 :])
    elif len(argv) == 3 and argv[1] == "--stats":
        s = png_stats(Path(argv[2]).resolve())
        print(_describe(Path(argv[2]).resolve()))
        print(s)
    else:
        drive(argv[1:])


main()
