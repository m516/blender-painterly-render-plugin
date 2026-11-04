# TQ.7 — Code-quality audit: the M6b milestone review

Auditors: three read-only Claude Haiku readers (the C++ core, the add-on export, the tests), each in its own detached
checkout of `aba8995`. Three more Haiku agents verified each reader's findings at the cited lines and re-ran their
evidence. Opus re-checked one finding against a Cycles render (see "Opus's checks"). This is the M6b milestone review,
run on 2026-11-04. Scope: the M6b infrastructure cards B1-B11, the node batches N1, N5, N6, N10, N11 and N12, and the fixes
landed with them (M6a-FIX-SVMT, M6a-FIX-TQ4a, M6b-FIX-B3a, M6b-FIX-B245a, M6b-FIX-B2b, M6b-FIX-SYNCATTR, M5-FIX-UNITS).
M5's sync was reviewed in TQ.6 and is out of scope.

## Method

- Core reader: the shader manager (`src/painterly/scene/svm/`), the device scene's Cycles arrays and their lifetimes
  (`device_scene.cpp`, `scene.cpp`), the kernel's ShaderData setup, SVM call and world shader
  (`src/painterly/kernel/svm/`, `integrator/path.h`), the shim changes, and `python.cpp`'s bindings. Read against the
  cards, SPEC and upstream Cycles. One probe ran a cyclic two-node graph and a Session render on the built module.
- Add-on reader: `sync/shader/` (flatten, node_table, export), `sync/image.py`, `material.py`, `world.py`, against Cycles'
  own Blender sync (`intern/cycles/blender/shader.cpp`, `image.cpp`). Headless Blender 5.2.2 probes covered unlinked
  outputs, colour-space classification timing and tiled images.
- Tests reader: every M6b test. 65 single-change mutants (62 Python in the sync code, 3 C++ in `device_scene.cpp` and
  `scene.cpp`), each run against the relevant tests. A positive control (interpolation forced to Closest) failed 4 tests.
- Verifiers: one per reader, ruling on every finding: 13 confirmed, 9 partly, 1 refuted.
- Severity: **High**, wrong output a user sees or a broken contract; **Medium**, a gap that lets regressions through (a
  surviving mutant), a reproducibility problem, or a CLAUDE.md rule 2 violation; **Low**, consistency or hygiene. Line
  numbers are at `aba8995`. Severities below are the verifiers' where they changed the reader's.

## Verdict

The node-material path does what its cards ask: every golden scene meets the band, the node tables, enum names and socket
identifiers match Blender 5.2.2 and the vendored Cycles, and B11's node path reproduces the constant path bit for bit on
the reference scene. One defect can corrupt a render: the kernel reads the host's image arrays through raw pointers that
`Scene.add_image` or `Scene.clear` can free while a session renders (CORE-1). The scene's mutators also race with
`device_update`, which runs with the GIL released (CORE-2). Neither is reachable from the add-on's own render, which
builds the scene before it starts the session and never touches it during the render. They are reachable from any
Python that drives `_painterly` directly, and from the coming interactive viewport. Of 65 mutants, 11 survive, all in
the Python export; each names a gap filed below. A material whose Surface is unlinked renders black through the node
path, which is what Cycles renders, while M5's documentation and constant path say grey (ADDON-2).

## Findings

### Core

| ID | Severity | Finding | Where |
|---|---|---|---|
| CORE-1 | High | The device scene binds `image_textures` and `image_info` by raw pointer at `device_update` (device_scene.cpp:494, :496). `add_image` push_backs into those vectors (image.cpp:246, :252) and `clear()` replaces the ImageManager (scene.cpp:54). Session.start takes the only snapshot (session.cpp:55) and releases the GIL (python.cpp:1548), so an `add_image` past capacity or a `clear()` during a render frees what the render reads. Confirmed by reading; not reproduced. | device_scene.cpp:492-497 |
| CORE-2 | Medium | `PainterlyScene::device_update` is declared const but writes `shader->id`, finalizes graphs and writes `cycles_->dscene`; it runs with the GIL released while `add_shader`, `add_image` and `clear` take no lock. | device_scene.cpp:133, python.cpp:1546-1548 |
| CORE-3 | Low | `set_background_shader` references the new world shader and never dereferences the old one (`dereference()` has no caller). A replaced world shader still compiles, and an unsupported node in it makes `device_update` throw. No rendered pixel changes. | scene.cpp:302-305 |
| CORE-4 | Low | `materials` and `background` are public; `device_update` checks only the index range, not `reference_count()`. An unreferenced shader compiles to an empty program and renders black without the error the manager's comment promises. Not reachable from Python. | device_scene.cpp:170, :434-437 |
| CORE-5 | Low | A whole `ShaderData{}` zeroing (6480 B by the comments; 6384 B measured with features off) runs on every node-material hit and every world-shader miss. Correct line numbers: hit_material.h:60, background_shader.h:33. Cost unmeasured; removing it needs a measurement and a check of every field the setup leaves. | hit_material.h:60 |
| CORE-6 | Low | Image dimensions are cast to `int` without a bound and multiplied as `size_t`; a dimension above INT_MAX gives an allocation failure, not a ValueError naming the image. | python.cpp:648-658, scene.cpp:105 |
| CORE-7 | Low | `RGBA_CHANNELS = 4` is declared twice in scene.cpp (:73, :104). The binding's `PAINTERLY_IMAGE_CHANNELS` (python.cpp:541) must not be used from the core, so name one core constant. | scene.cpp:73, :104 |

### Add-on

| ID | Severity | Finding | Where |
|---|---|---|---|
| ADDON-1 | Low | A world whose Cycles output has no shader linked goes to `export_world` with an unlinked graph; `world_radiance`'s black branch is reached only on a fallback. The test calls `world_radiance` directly, so `sync_world` on an unlinked world is untested. | world.py:52-54, :100-103 |
| ADDON-2 | Medium | `_node_material_index` exports a material whose Surface is unlinked as an empty node graph (black), while `material_lobes` and its docstring say grey. Cycles renders it black (Opus's checks). The test calls `material_lobes` directly. | material.py:286-293, :214-223 |
| ADDON-3 | Low | `classify_colorspace` reloads the OCIO config on every call (13.4 ms for 'sRGB'); it runs per Image Texture node and again per exported image. No cache. | image.py:87-103, node_table.py:314-320 |
| ADDON-4 | Low | A tiled (UDIM) image exports whatever tile is loaded, with no warning; only a docstring states the scope. | image.py:301-304 |
| ADDON-5 | Low | `world.py`'s module docstring does not say that a node tree with no Cycles output is black (which the code and a test do). | world.py:3-10 |

### Tests

| ID | Severity | Finding | Where |
|---|---|---|---|
| TESTS-1 | Medium | B11's three parity tests skip under `make test-blender` on a fresh checkout: `test-blender` does not depend on `reference-blend`. | Makefile:74-75, test_reference_node_materials.py:197 |
| TESTS-2 | Medium | Surviving mutants: the `use_clamp`, `from_instancer` and `projection_blend` getters (tests use only defaults). | node_table.py:178, :134, :324 |
| TESTS-3 | Medium | Surviving mutant: the shared-image key ignores the extension. | export.py:168 |
| TESTS-4 | Medium | Surviving mutant: `new_index[index] = index` (a skipped output node never shifts a later link's index in any test). | export.py:123 |
| TESTS-5 | Medium | Surviving mutant: an inactive Group Output is not ignored by the flattener. | flatten.py:206 |
| TESTS-6 | Medium | Surviving mutant: converted associated pixels are not re-premultiplied (the test's alpha is 1). | image.py:266 |
| TESTS-7 | Medium | Surviving mutant: Non-Color detection through the real OCIO config (`space.isData()`). | image.py:197 |
| TESTS-8 | Medium | Surviving mutant: the core extension name for `black` (`clip`). | image.py:72 |
| TESTS-9 | Medium | The golden image scenes keep UVs in [0, 1], so no extension mode is exercised by a render. (Closest is a recorded N10 deviation; the extension gap is not recorded.) | golden_batch_10_scenes.py:48-50, :156 |
| TESTS-10 | Medium | Surviving mutant: `sync_world`'s constant radiance on the node-graph fallback forced to black. | world.py:109 |
| TESTS-11 | Medium | Surviving mutant: the Mix node's `Factor_Vector` rename. No row exports `ShaderNodeMix`, so the ladder is unreachable from export. | node_table.py:51 |
| TESTS-12 | — | Refuted: the `DOMAIN_MAX` comment's arithmetic is right (0.0038909316 · 255 = 0.9921875). | test_golden_batch_12.py:30-32 |

## Opus's checks

- ADDON-2: a Cycles render (Blender 5.2.2, 16 samples) of a plane whose material has every link removed, under a white
  world, gives mean RGB (0, 0, 0) with alpha 1. Cycles renders an unlinked Surface black. Blender's default grey is for a
  face with no material. So the node path is right and the constant path and its docstring are wrong.
- The three Cycles render means that the add-on's black and grey rules rest on (M6b-FIX-TQ7c; Blender 5.2.2,
  Cycles CPU, 16 samples, no denoising, 32 x 32 px, a 10 m plane seen from 5 m under a white world of strength 1,
  mean over every pixel and RGB channel): a plane with no material 0.8075 (0.807488 per channel, Blender's default
  grey), a plane whose material's Surface is unlinked 0, and a plane whose material has no Cycles output node 0. The
  first is `material_lobes`' grey for `None`; the other two are the black rules of `material.py` (ADDON-2).
  Measured by the script below, run as `blender -b --factory-startup --python cycles_means.py` with Blender 5.2.2
  (`.cache/blender/blender-5.2.2-linux-x64/blender`) on 2026-11-04. It printed `MEAN no material: 0.807488203048706
  per-channel (0.8074880838394165, 0.8074880838394165, 0.8074880838394165)`, `MEAN unlinked surface: 0.0` and `MEAN
  no output node: 0.0`, each a 32 x 32 EXR of 4096 pixels averaged over RGB:

  ```text
import sys
import bpy
import numpy as np

def render_mean(kind):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.resolution_x = 32
    scene.render.resolution_y = 32
    scene.render.resolution_percentage = 100
    world = bpy.data.worlds.new("white")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    background.inputs["Strength"].default_value = 1.0
    scene.world = world
    bpy.ops.mesh.primitive_plane_add(size=10, location=(0, 0, 0))
    plane = bpy.context.active_object
    bpy.ops.object.camera_add(location=(0, 0, 5), rotation=(0, 0, 0))
    scene.camera = bpy.context.active_object
    if kind != "no material":
        material = bpy.data.materials.new("m")
        material.use_nodes = True
        tree = material.node_tree
        if kind == "unlinked surface":
            tree.links.clear()
        elif kind == "no output node":
            for node in list(tree.nodes):
                if node.bl_idname == "ShaderNodeOutputMaterial":
                    tree.nodes.remove(node)
        plane.data.materials.append(material)
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    path = f"/tmp/haiku-tq7c/mean_{kind.replace(' ', '_')}.exr"
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path, check_existing=False)
    print("SIZE", tuple(image.size), len(image.pixels))
    pixels = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(pixels)
    rgb = pixels.reshape(-1, 4)[:, :3]
    return float(rgb.mean()), tuple(float(v) for v in rgb.mean(axis=0))

for kind in ("no material", "unlinked surface", "no output node"):
    mean, per_channel = render_mean(kind)
    print(f"MEAN {kind}: {mean!r} per-channel {per_channel}")
  ```
- CORE-1 and CORE-2: the add-on's render builds the scene (`session.py:156`), then starts the session (`:171`), and touches the scene
  again only after the session ends, so a Blender user cannot hit them today. They are filed High and Medium anyway,
  because `_painterly` is a public module and the interactive viewport will update a scene between renders.

## Filed

- `M6b-FIX-TQ7a`: CORE-1, CORE-2, CORE-3, CORE-4, CORE-6, CORE-7.
- `M6b-FIX-TQ7b`: ADDON-1, ADDON-2, ADDON-3, ADDON-4, ADDON-5.
- `M6b-FIX-TQ7c`: TESTS-1 to TESTS-11, and the minor findings the batch verifiers left (listed in the item).

## Deferred

- CORE-5 (the ShaderData zeroing) waits for a measurement, filed under the interactive-viewport work, where per-hit cost
  matters most.
