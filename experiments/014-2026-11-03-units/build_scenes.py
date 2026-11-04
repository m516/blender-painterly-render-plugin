# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the scenes of experiment 014 from the two input .blend files, without hand edits.

Run by run.sh as::

    blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python build_scenes.py --
    \
        <cornell.blend> <indirect.blend> <out_dir>

The inputs are opened read-only and never saved over. Each scene is saved as a copy under
<out_dir>/scenes/:

- s1: the Cornell box with its emitter's Emission colour set to white (the Blackbody node that drove
it is
  removed), strength unchanged (100).
- s2_r<r>_p<P>: s1 with the emitter's material replaced by a black Diffuse BSDF, and a point light
of radius r
  and power P at the emitter's centre. The light is a sphere light (use_soft_falloff off).
- s3: the indirect-lighting scene with its point light removed, so only its world lights the scene.

Also writes <out_dir>/structure.json: object names and types, light parameters, and the emitter's
normal, for
the record. Nothing here measures a render.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402


def parse_args() -> tuple[Path, Path, Path]:
    argv = sys.argv[sys.argv.index("--") + 1 :]
    return Path(argv[0]), Path(argv[1]), Path(argv[2])


def open_input(path: Path) -> None:
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)


def set_cycles_render(scene) -> None:
    """Cycles settings shared by every scene: CPU, fixed samples, box filter, Standard
    view, exposure 0.
    """
    scene.render.engine = "CYCLES"
    scene.render.resolution_x = cfg.RESOLUTION
    scene.render.resolution_y = cfg.RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.dither_intensity = 0.0
    scene.render.film_transparent = False
    scene.render.use_motion_blur = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = cfg.CYCLES_THREADS
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    view = scene.view_settings
    view.view_transform = "Standard"
    view.look = "None"
    view.exposure = 0.0
    view.gamma = 1.0
    c = scene.cycles
    c.device = "CPU"
    c.samples = cfg.CYCLES_SAMPLES
    c.use_adaptive_sampling = False
    c.use_denoising = False
    c.pixel_filter_type = cfg.CYCLES_FILTER
    c.filter_width = cfg.CYCLES_FILTER_WIDTH
    c.sample_clamp_direct = 0.0
    c.sample_clamp_indirect = 0.0
    c.film_exposure = 1.0


def make_emitter_white(scene) -> None:
    """S1: the emitter's Emission colour is white. The Blackbody node that drove it is removed."""
    mat = bpy.data.materials["Emitter"]
    tree = mat.node_tree
    emission = tree.nodes["Emission"]
    colour_input = emission.inputs["Color"]
    if colour_input.is_linked:
        for link in list(colour_input.links):
            tree.links.remove(link)
    for node in list(tree.nodes):
        if node.bl_idname == "ShaderNodeBlackbody":
            tree.nodes.remove(node)
    colour_input.default_value = (1.0, 1.0, 1.0, 1.0)
    assert abs(float(emission.inputs["Strength"].default_value) - 100.0) == 0.0, (
        "emitter strength changed"
    )


def make_emitter_black_diffuse(scene) -> None:
    """S2: the emitter's material becomes a black Diffuse BSDF, so the emitter emits nothing."""
    mat = bpy.data.materials["Emitter"]
    tree = mat.node_tree
    output = tree.nodes["Material Output"]
    for node in list(tree.nodes):
        if node != output:
            tree.nodes.remove(node)
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])


def add_point_light(scene, centre, radius: float, power: float) -> str:
    """A point light at ``centre``: a sphere of ``radius``, white, ``power`` W, no temperature,
    exposure 0.
    """
    data = bpy.data.lights.new(name=f"Point_r{radius:g}_p{power:g}", type="POINT")
    data.energy = power
    data.color = (1.0, 1.0, 1.0)
    data.shadow_soft_size = radius
    data.use_soft_falloff = (
        False  # sphere light: Cycles' sphere branch (point.h), as the formula assumes
    )
    data.use_temperature = False
    data.exposure = 0.0
    obj = bpy.data.objects.new(data.name, data)
    obj.location = centre
    scene.collection.objects.link(obj)
    return obj.name


def emitter_centre():
    light = bpy.data.objects["Light"]
    return light.matrix_world.translation.copy()


def structure(scene, label: str) -> dict:
    out = {"scene": label, "objects": []}
    for obj in scene.objects:
        entry = {"name": obj.name, "type": obj.type}
        if obj.type == "LIGHT":
            entry.update(
                light_type=obj.data.type,
                energy=float(obj.data.energy),
                radius=float(obj.data.shadow_soft_size),
                soft_falloff=bool(obj.data.use_soft_falloff),
            )
        if obj.type == "MESH":
            entry["polygon_normals_world"] = [
                [round(float(x), 6) for x in (obj.matrix_world.to_3x3() @ p.normal).normalized()]
                for p in obj.data.polygons
            ]
        out["objects"].append(entry)
    return out


def save(scene_path: Path) -> None:
    scene_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_path), copy=True)


def main() -> None:
    cornell, indirect, out_dir = parse_args()
    scenes_dir = out_dir / "scenes"
    record: dict = {"scenes": {}}

    open_input(cornell)
    scene = bpy.context.scene
    set_cycles_render(scene)
    make_emitter_white(scene)
    save(scenes_dir / "s1.blend")
    record["scenes"]["s1"] = structure(scene, "s1")

    centre = emitter_centre()
    for radius in cfg.POINT_RADII:
        for power in cfg.POINT_POWERS:
            open_input(cornell)
            scene = bpy.context.scene
            set_cycles_render(scene)
            make_emitter_black_diffuse(scene)
            add_point_light(scene, centre, radius, power)
            name = f"s2_r{radius:g}_p{power:g}"
            save(scenes_dir / f"{name}.blend")
            record["scenes"][name] = structure(scene, name)

    open_input(indirect)
    scene = bpy.context.scene
    set_cycles_render(scene)
    scene.render.resolution_x = cfg.RESOLUTION
    scene.render.resolution_y = cfg.RESOLUTION
    light = bpy.data.objects["Light"]
    light_data = light.data
    bpy.data.objects.remove(light, do_unlink=True)
    bpy.data.lights.remove(light_data)
    save(scenes_dir / "s3.blend")
    record["scenes"]["s3"] = structure(scene, "s3")
    # A read-out only (no scene change): the world's Background colour and strength, which H4's
    # expected values are computed from in measure.py.
    background = scene.world.node_tree.nodes["Background"]
    record["world"] = {
        "background_colour": [float(x) for x in background.inputs["Color"].default_value][:3],
        "background_strength": float(background.inputs["Strength"].default_value),
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "structure.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"build_scenes: wrote {len(record['scenes'])} scenes to {scenes_dir}")


main()
