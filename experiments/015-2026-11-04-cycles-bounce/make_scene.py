# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild the Cornell box of scene.json in Blender 5.2.2.

This is the README Method's "Scene" step. Run it as:

    blender -b --factory-startup --disable-autoexec --python make_scene.py -- \\
        <scene.json> <out/scenes dir>

Writes <out>/rebuilt.blend (the scene of the experiment: Diffuse BSDFs of roughness 0, the emitter
as an Emission of colour (1, 1, 1) and strength 100 with the Blackbody node removed, no world, the
file's camera, 500 x 500) and <out>/labels.blend (the same geometry with every material replaced by
an Emission of its label, for the mask render). Only the scene is written; the renders are made by
render_cycles.py and render_painterly.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402

EMITTER_COLOUR = (1.0, 1.0, 1.0, 1.0)
EMITTER_NAME = "Emitter"


def diffuse_material(name: str, spec: dict):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = tuple(spec["color"])
    diffuse.inputs["Roughness"].default_value = spec["roughness"]
    tree.links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    return material


def emission_material(name: str, strength: float):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = EMITTER_COLOUR
    emission.inputs["Strength"].default_value = strength
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return material


def build_geometry(spec: dict, labels: bool) -> None:
    scene = bpy.context.scene
    scene.unit_settings.scale_length = spec["unit_scale_length"]
    materials = {}
    for name, mat in spec["materials"].items():
        if labels:
            materials[name] = emission_material(
                f"label_{cfg.LABELS[name]}", float(cfg.LABELS[name])
            )
        elif mat["type"] == "emission":
            materials[name] = emission_material(name, mat["strength"])
        else:
            materials[name] = diffuse_material(name, mat)
    for obj_spec in spec["objects"]:
        mesh = bpy.data.meshes.new(obj_spec["name"])
        faces = [face["vertices"] for face in obj_spec["faces"]]
        mesh.from_pydata([tuple(v) for v in obj_spec["vertices"]], [], faces)
        slot_of = {}
        for name in dict.fromkeys(face["material"] for face in obj_spec["faces"]):
            slot_of[name] = len(mesh.materials)
            mesh.materials.append(materials[name])
        for poly, face in zip(mesh.polygons, obj_spec["faces"], strict=True):
            poly.material_index = slot_of[face["material"]]
        mesh.validate()
        obj = bpy.data.objects.new(obj_spec["name"], mesh)
        scene.collection.objects.link(obj)


def build_camera(spec: dict) -> None:
    cam_spec = spec["camera"]
    data = bpy.data.cameras.new(cam_spec["name"])
    data.type = "PERSP"
    data.lens_unit = cam_spec["lens_unit"]
    data.lens = cam_spec["lens"]
    data.sensor_width = cam_spec["sensor_width"]
    data.sensor_height = cam_spec["sensor_height"]
    data.sensor_fit = cam_spec["sensor_fit"]
    data.shift_x = cam_spec["shift_x"]
    data.shift_y = cam_spec["shift_y"]
    data.clip_start = cam_spec["clip_start"]
    data.clip_end = cam_spec["clip_end"]
    obj = bpy.data.objects.new(cam_spec["name"], data)
    obj.matrix_world = Matrix([list(row) for row in cam_spec["matrix_world"]])
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.scene.camera = obj


def configure_scene(spec: dict) -> None:
    """The render settings the scene file carries. render_*.py set the engine and the knobs per
    render."""
    scene = bpy.context.scene
    scene.frame_set(spec["frame_current"])
    scene.render.resolution_x = cfg.RESOLUTION
    scene.render.resolution_y = cfg.RESOLUTION
    scene.render.resolution_percentage = 100
    scene.world = None
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :]
    json_path, scenes_dir = Path(argv[0]), Path(argv[1])
    spec = json.loads(json_path.read_text(encoding="utf-8"))
    scenes_dir.mkdir(parents=True, exist_ok=True)
    for labels, name in ((False, "rebuilt.blend"), (True, "labels.blend")):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        configure_scene(spec)
        build_geometry(spec, labels)
        build_camera(spec)
        bpy.ops.wm.save_as_mainfile(filepath=str(scenes_dir / name), compress=False)
        print(f"make_scene: wrote {scenes_dir / name} ({len(spec['objects'])} meshes)")


main()
