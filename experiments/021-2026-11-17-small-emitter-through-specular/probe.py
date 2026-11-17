# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EXP-021: a small plate seen through a specular lobe, Painterly (bounce = cycles) vs Cycles.

Host: ``python probe.py <variants.json> <tag>`` renders every variant of the JSON list with both
engines (one Blender process each), ensembles of ``SEEDS`` seeds, and writes
``out/<tag>/<engine>/<variant>.npy`` (the mean image of the ensemble) plus
``out/<tag>/summary.json`` (per variant: mean over the central disc of the sphere, per engine, and
the ratio). Blender half: ``blender -b --factory-startup --python probe.py -- <engine> ...``.
Install the extension first: ``python probe.py install``.

A variant is a dict; the keys and their defaults are in ``DEFAULTS``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
OUT = HERE / "out"
MAIN = Path("/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin")
BLENDER = Path(
    os.environ.get("BLENDER", str(MAIN / ".cache/blender/blender-5.2.2-linux-x64/blender"))
)
PROFILE = OUT / "profile"
EXTENSION = "bl_ext.user_default.painterly"

RES = int(os.environ.get("EXP021_RES", "96"))
SEEDS = int(os.environ.get("EXP021_SEEDS", "12"))
PASSES = int(os.environ.get("EXP021_PASSES", "128"))
SAMPLES = int(os.environ.get("EXP021_SAMPLES", "256"))
VIEW = float(os.environ.get("EXP021_VIEW", "1.0"))  # ortho scale (frame width, world units)

DEFAULTS = {
    "shader": "metal",  # metal | glossy | glass | rough | diffuse_white
    "r": 0.25,
    "rough": 0.0,
    "smooth": True,
    "segments": 64,
    "plate_size": 2.0,
    "plate_pos": [2.0, 0.0, 3.0],
    "plate_down": True,  # normal toward the sphere (True), away (False)
    "plate_strength": 20.0,
    "plate_sampling": "AUTO",  # Cycles material Emission Sampling: NONE | AUTO | FRONT | ...
    "floor": "none",  # none | emissive | diffuse
    "world": 0.0,
    "blur_glossy": 0.0,
    "caustics": True,
    "max_bounces": 7,
    "jitter": None,  # Painterly jitter (fraction of the image side); None = the default
    "cfilter": "GAUSSIAN",  # Cycles pixel filter type
    "cwidth": 1.5,  # Cycles pixel filter width in pixels
    "extra": {},  # extra scene.painterly attributes, name -> value
}


def _scene(v):
    import bmesh
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x = RES
    scene.render.resolution_y = RES
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Raw"
    scene.cycles.blur_glossy = v["blur_glossy"]
    scene.cycles.caustics_reflective = v["caustics"]
    scene.cycles.caustics_refractive = v["caustics"]
    scene.world = None
    if v["world"] > 0:
        w = bpy.data.worlds.new("w")
        w.use_nodes = True
        w.node_tree.nodes["Background"].inputs["Color"].default_value = (1, 1, 1, 1)
        w.node_tree.nodes["Background"].inputs["Strength"].default_value = v["world"]
        scene.world = w
    cam = bpy.data.cameras.new("cam")
    cam.type = "ORTHO"
    cam.ortho_scale = VIEW
    co = bpy.data.objects.new("cam", cam)
    co.location = (0, 0, 8)
    scene.collection.objects.link(co)
    scene.camera = co

    def nodemat(name):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        m.node_tree.nodes.clear()
        return m, m.node_tree.nodes, m.node_tree.links

    def emission(name, strength):
        m, n, lk = nodemat(name)
        out = n.new("ShaderNodeOutputMaterial")
        e = n.new("ShaderNodeEmission")
        e.inputs["Strength"].default_value = strength
        lk.new(e.outputs["Emission"], out.inputs["Surface"])
        return m

    def box(name, size, center, rot, mat):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        for vert in bm.verts:
            vert.co.x *= size[0]
            vert.co.y *= size[1]
            vert.co.z *= size[2]
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        ob = bpy.data.objects.new(name, me)
        ob.location = center
        ob.rotation_euler = rot
        scene.collection.objects.link(ob)

    plate = emission("plate", v["plate_strength"])
    plate.cycles.emission_sampling = v["plate_sampling"]
    ps = v["plate_size"]
    box(
        "plate",
        (ps, ps, 0.02),
        v["plate_pos"],
        (3.141592653589793 if v["plate_down"] else 0.0, 0, 0),
        plate,
    )
    if v["floor"] == "emissive":
        box("floor", (8, 8, 0.02), (0, 0, -0.01), (0, 0, 0), emission("floor", 1.0))
    elif v["floor"] == "diffuse":
        m, n, lk = nodemat("floor")
        out = n.new("ShaderNodeOutputMaterial")
        d = n.new("ShaderNodeBsdfDiffuse")
        lk.new(d.outputs["BSDF"], out.inputs["Surface"])
        box("floor", (8, 8, 0.02), (0, 0, -0.01), (0, 0, 0), m)

    m, n, lk = nodemat("sph")
    out = n.new("ShaderNodeOutputMaterial")
    k = v["shader"]
    if k in ("metal", "rough"):
        b = n.new("ShaderNodeBsdfPrincipled")
        b.inputs["Metallic"].default_value = 1.0
        b.inputs["Roughness"].default_value = v["rough"] if k == "metal" else 0.5
        lk.new(b.outputs["BSDF"], out.inputs["Surface"])
    elif k == "glossy":
        b = n.new("ShaderNodeBsdfGlossy")
        b.distribution = "GGX"
        b.inputs["Roughness"].default_value = v["rough"]
        lk.new(b.outputs["BSDF"], out.inputs["Surface"])
    elif k == "glass":
        b = n.new("ShaderNodeBsdfGlass")
        b.distribution = "GGX"
        b.inputs["Roughness"].default_value = v["rough"]
        b.inputs["IOR"].default_value = 1.45
        lk.new(b.outputs["BSDF"], out.inputs["Surface"])
    else:
        b = n.new("ShaderNodeBsdfDiffuse")
        lk.new(b.outputs["BSDF"], out.inputs["Surface"])
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(
        bm, u_segments=v["segments"], v_segments=v["segments"] // 2, radius=v["r"]
    )
    me = bpy.data.meshes.new("sph")
    bm.to_mesh(me)
    bm.free()
    for poly in me.polygons:
        poly.use_smooth = v["smooth"]
    me.materials.append(m)
    ob = bpy.data.objects.new("sph", me)
    ob.location = (0, 0, max(v["r"], 0.05))
    scene.collection.objects.link(ob)
    return scene


def _blender_main(engine, variants_path, out_dir):
    import addon_utils
    import bpy
    import numpy as np

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, over in json.loads(Path(variants_path).read_text()).items():
        v = {**DEFAULTS, **over}
        scene = _scene(v)
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "32"
        scene.render.image_settings.color_mode = "RGBA"
        if engine == "P":
            addon_utils.enable(EXTENSION, default_set=False)
            scene.render.engine = "PAINTERLY"
            s = scene.painterly
            s.units = "blender"
            s.chain = "row"
            s.passes = PASSES
            s.max_depth = (
                v["max_bounces"] + 1
            )  # SPEC §6: Cycles Max Bounces 7 pairs with Painterly max_depth 8
            s.spiral_frame = "camera"
            s.seed_per_frame = False
            s.threads = 8
            s.bounce = "cycles"
            if v["jitter"] is not None:
                s.jitter = v["jitter"]
            for k, val in v["extra"].items():
                setattr(s, k, val)
        else:
            scene.render.engine = "CYCLES"
            c = scene.cycles
            c.device = "CPU"
            c.samples = SAMPLES
            c.use_adaptive_sampling = False
            c.use_denoising = False
            c.use_animated_seed = False
            c.pixel_filter_type = v["cfilter"]
            c.filter_width = v["cwidth"]
            for a in (
                "max_bounces",
                "diffuse_bounces",
                "glossy_bounces",
                "transmission_bounces",
                "transparent_max_bounces",
            ):
                setattr(c, a, v["max_bounces"])
            c.sample_clamp_direct = 0.0
            c.sample_clamp_indirect = 0.0
        acc = None
        for seed in range(1, SEEDS + 1):
            if engine == "P":
                scene.painterly.seed = seed
            else:
                scene.cycles.seed = seed
            bpy.ops.render.render()
            path = str(out_dir / "tmp.exr")
            bpy.data.images["Render Result"].save_render(path, scene=scene)
            img = bpy.data.images.load(path)
            flat = np.empty(img.size[0] * img.size[1] * img.channels, dtype=np.float32)
            img.pixels.foreach_get(flat)
            px = flat.reshape(img.size[1], img.size[0], img.channels)[..., :3].mean(axis=2)
            bpy.data.images.remove(img)
            acc = [px] if acc is None else acc + [px]
        np.save(out_dir / f"{name}.npy", np.stack(acc))
        print("probe:", engine, name, flush=True)


def _run(args, log, env=None):
    with open(log, "w") as h:
        rc = subprocess.run(args, stdout=h, stderr=subprocess.STDOUT, env=env).returncode
    if rc:
        raise SystemExit(f"blender failed {rc}; log {log}")


def _stats(tag, names, r_of):
    import numpy as np

    summary = {}
    yy, xx = np.mgrid[0:RES, 0:RES]
    rr = np.hypot(xx - (RES - 1) / 2, yy - (RES - 1) / 2) / RES * VIEW  # world radius
    for name in names:
        p = np.load(OUT / tag / "P" / f"{name}.npy")
        c = np.load(OUT / tag / "C" / f"{name}.npy")
        disc = (
            rr < 1.5 * r_of[name]
        )  # whole sphere plus a margin for the pixel filter (the flux is conserved)
        pm = p[:, disc].mean(axis=1)
        cm = c[:, disc].mean(axis=1)
        summary[name] = {
            "P": float(pm.mean()),
            "C": float(cm.mean()),
            "P_sd_of_mean": float(pm.std(ddof=1) / len(pm) ** 0.5),
            "C_sd_of_mean": float(cm.std(ddof=1) / len(cm) ** 0.5),
            "ratio": float(pm.mean() / cm.mean()) if cm.mean() else None,
        }
    return summary


def main(argv):
    if argv[:1] == ["install"]:
        PROFILE.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "BLENDER_USER_RESOURCES": str(PROFILE)}
        zip_path = (REPO_ROOT / "build/extension/zip_path.txt").read_text().strip()
        _run(
            [
                str(BLENDER),
                "--command",
                "extension",
                "install-file",
                "-r",
                "user_default",
                "-e",
                zip_path,
            ],
            OUT / "install.log",
            env,
        )
        return 0
    variants_path, tag = Path(argv[0]), argv[1]
    variants = json.loads(variants_path.read_text())
    (OUT / tag).mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "BLENDER_USER_RESOURCES": str(PROFILE)}
    for engine in ("C", "P"):
        _run(
            [
                str(BLENDER),
                "-b",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(Path(__file__).resolve()),
                "--",
                engine,
                str(variants_path),
                str(OUT / tag / engine),
            ],
            OUT / tag / f"{engine}.log",
            env,
        )
    r_of = {n: {**DEFAULTS, **o}["r"] for n, o in variants.items()}
    summary = _stats(tag, list(variants), r_of)
    (OUT / tag / "summary.json").write_text(json.dumps(summary, indent=1))
    for n, s in summary.items():
        print(
            f"{n:28s} P {s['P']:.4f}+-{s['P_sd_of_mean']:.4f}  "
            f"C {s['C']:.4f}+-{s['C_sd_of_mean']:.4f}  ratio {s['ratio']}"
        )
    return 0


if __name__ == "__main__":
    if "--" in sys.argv and "bpy" in sys.modules or (len(sys.argv) > 1 and "--python" in sys.argv):
        i = sys.argv.index("--")
        _blender_main(*sys.argv[i + 1 :])
    else:
        sys.exit(main(sys.argv[1:]))
