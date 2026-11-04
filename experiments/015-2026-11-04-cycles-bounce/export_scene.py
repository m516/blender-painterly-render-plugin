# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export the geometry, materials and camera of Micah's Cornell box to scene.json.

This is the README Method's "Scene" step. Run it as:

    blender -b --factory-startup --disable-autoexec --python export_scene.py -- \\
        <CornellBox.blend> <scene.json> <out/scenes dir>

Writes <scene.json>: world-space vertices and faces of every mesh (in the file's face order, so
normals are preserved), the material of each face, the material settings, and the camera. It also
writes <out/scenes>/original-labels.blend: the same file with every material replaced by an
Emission of its label (exp_config.LABELS), used by the scene check. The input file is opened
read-only and never saved.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp_config as cfg  # noqa: E402


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def material_spec(material) -> dict:
    """The surface of a material as the export needs it: a Diffuse BSDF or an Emission on the
    output."""
    output = next(n for n in material.node_tree.nodes if n.bl_idname == "ShaderNodeOutputMaterial")
    if len(output.inputs["Surface"].links) != 1:
        raise RuntimeError(f"{material.name}: the output's Surface is not linked to one node")
    shader = output.inputs["Surface"].links[0].from_node
    links = [(link.from_node.bl_idname, link.from_socket.name) for link in material.node_tree.links]
    if shader.bl_idname == "ShaderNodeBsdfDiffuse":
        return {
            "type": "diffuse",
            "color": list(shader.inputs["Color"].default_value),
            "roughness": float(shader.inputs["Roughness"].default_value),
        }
    if shader.bl_idname == "ShaderNodeEmission":
        spec = {
            "type": "emission",
            "color": list(shader.inputs["Color"].default_value),
            "strength": float(shader.inputs["Strength"].default_value),
            "links": links,
        }
        colour_link = shader.inputs["Color"].links
        if colour_link:
            source = colour_link[0].from_node
            spec["color_from"] = source.bl_idname
            if source.bl_idname == "ShaderNodeBlackbody":
                spec["blackbody_temperature"] = float(source.inputs["Temperature"].default_value)
        return spec
    raise RuntimeError(f"{material.name}: unsupported shader {shader.bl_idname}")


def camera_spec(camera) -> dict:
    data = camera.data
    if data.type != "PERSP" or data.dof.use_dof:
        raise RuntimeError("the camera must be a perspective camera without depth of field")
    return {
        "name": camera.name,
        "matrix_world": [list(row) for row in camera.matrix_world],
        "lens": float(data.lens),
        "lens_unit": data.lens_unit,
        "sensor_width": float(data.sensor_width),
        "sensor_height": float(data.sensor_height),
        "sensor_fit": data.sensor_fit,
        "shift_x": float(data.shift_x),
        "shift_y": float(data.shift_y),
        "clip_start": float(data.clip_start),
        "clip_end": float(data.clip_end),
    }


def mesh_spec(obj) -> dict:
    if obj.modifiers or obj.children or obj.parent:
        raise RuntimeError(f"{obj.name}: modifiers, children or a parent are not exported")
    mesh = obj.data
    world = obj.matrix_world
    faces = []
    for poly in mesh.polygons:
        material = obj.material_slots[poly.material_index].material
        faces.append({"vertices": list(poly.vertices), "material": material.name})
    return {
        "name": obj.name,
        "vertices": [list(world @ v.co) for v in mesh.vertices],
        "faces": faces,
    }


def label_scene(objects, out_path: Path) -> None:
    """Replace every slot's material by an Emission of the material's label, and save a copy."""
    for obj in objects:
        for slot in obj.material_slots:
            label = cfg.LABELS[slot.material.name]
            slot.material = label_material(label)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_path), compress=False)


def label_material(label: int):
    material = bpy.data.materials.new(f"label_{label}")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    emission.inputs["Strength"].default_value = float(label)
    tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return material


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :]
    blend, json_path, scenes_dir = Path(argv[0]), Path(argv[1]), Path(argv[2])
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False)
    scene = bpy.context.scene
    if scene.camera is None:
        raise RuntimeError("the scene has no camera")
    meshes = sorted((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: o.name)
    cameras = [o for o in bpy.data.objects if o.type == "CAMERA"]
    if len(cameras) != 1 or cameras[0] is not scene.camera:
        raise RuntimeError("expected exactly one camera, the scene camera")
    used = sorted({slot.material.name for obj in meshes for slot in obj.material_slots})
    materials = {name: material_spec(bpy.data.materials[name]) for name in used}
    if set(used) != set(cfg.LABELS):
        raise RuntimeError(f"materials {used} differ from the labelled set {sorted(cfg.LABELS)}")
    spec = {
        "source": {
            "file": "tests/CornellBox.blend",
            "sha256": sha256_of(blend),
            "blender_version": bpy.app.version_string,
        },
        "frame_current": int(scene.frame_current),
        "unit_scale_length": float(scene.unit_settings.scale_length),
        "camera": camera_spec(scene.camera),
        "materials": materials,
        "objects": [mesh_spec(obj) for obj in meshes],
    }
    json_path.write_text(json.dumps(spec, indent=1) + "\n", encoding="utf-8")
    scenes_dir.mkdir(parents=True, exist_ok=True)
    label_scene(meshes, scenes_dir / "original-labels.blend")
    print(f"export_scene: {len(meshes)} meshes, materials {used}, wrote {json_path}")


main()
