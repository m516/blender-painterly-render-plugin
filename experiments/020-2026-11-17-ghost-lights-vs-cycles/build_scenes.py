# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the scenes of experiment 020 from nothing (Blender, run.sh step 1).

    blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python build_scenes.py --
    <out_dir>

Writes <out_dir>/<scene>.blend for every name in exp_config.scene_names(). Each scene is a diffuse
grey plane
at z = 0, one light (a point light, or a spot aimed at SPOT_TARGET), a black world and an
orthographic camera
looking straight down. Nothing else is in the scene.
"""

from __future__ import annotations

import sys
from pathlib import Path

import bpy
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402


def build(name: str, out_dir: Path) -> None:
    kind, radius, height = cfg.scene_spec(name)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Black world. A new world in Blender 5.2 carries a Background node of grey 0.05 (the default),
    # which both
    # engines read (SPEC §6, sync/world.py), so the Background is set to black here. Strength 0 as
    # well.
    world = bpy.data.worlds.new("Black")
    world.color = (0.0, 0.0, 0.0)
    background = [n for n in world.node_tree.nodes if n.type == "BACKGROUND"]
    assert len(background) == 1, "a new world has one Background node"
    background[0].inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    background[0].inputs["Strength"].default_value = 0.0
    scene.world = world

    bpy.ops.mesh.primitive_plane_add(size=cfg.PLANE_SIZE, location=(0.0, 0.0, 0.0))
    plane = bpy.context.object
    plane.name = "Plane"
    mat = bpy.data.materials.new("Grey")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (cfg.ALBEDO, cfg.ALBEDO, cfg.ALBEDO, 1.0)
    output = nodes.new("ShaderNodeOutputMaterial")
    mat.node_tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    plane.data.materials.append(mat)

    bpy.ops.object.camera_add(location=(0.0, 0.0, cfg.CAMERA_HEIGHT), rotation=(0.0, 0.0, 0.0))
    camera = bpy.context.object
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = cfg.ORTHO_SCALE
    scene.camera = camera

    location = (cfg.LIGHT_X, 0.0, height)
    if kind == "point":
        bpy.ops.object.light_add(type="POINT", location=location)
    else:
        bpy.ops.object.light_add(type="SPOT", location=location)
    light = bpy.context.object
    light.name = "Light"
    light.data.energy = cfg.POWER
    light.data.shadow_soft_size = radius
    if kind == "spot":
        light.data.spot_size = cfg.SPOT_SIZE
        light.data.spot_blend = cfg.SPOT_BLEND
        # -Z is the spot's axis (sync/light.py _spot_cone): track it to the target.
        direction = Vector(cfg.SPOT_TARGET) - Vector(location)
        light.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    scene.render.resolution_x = cfg.RESOLUTION
    scene.render.resolution_y = cfg.RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.engine = "CYCLES"
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{name}.blend"))
    print(f"build_scenes: {name} kind={kind} radius={radius} height={height}")


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :]
    out_dir = Path(argv[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in cfg.scene_names():
        build(name, out_dir)


main()
