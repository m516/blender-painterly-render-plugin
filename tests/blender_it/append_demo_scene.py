# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Append one demo scene of the bundled library into a new file (V1X-EXACT-10).

Run by ``tests/blender_it/test_demo_assets_it.py`` as::

    <blender> -b --factory-startup --python-exit-code 1 --python append_demo_scene.py -- \
        <library.blend> <scene name> <out.blend>

The scene is appended (not linked) the way a user drags an asset in, with its objects, materials and
camera. The file's window shows it, and the start-up scene is removed, so the saved file opens on
the appended scene, as ``run_exact_reference.py`` expects (it renders ``bpy.context.scene``).
"""

import sys

import bpy


def main(argv: list[str]) -> None:
    """Append ``argv[1]`` from ``argv[0]`` and save the file as ``argv[2]``."""
    library, name, out = argv
    with bpy.data.libraries.load(library, link=False) as (data_from, data_to):
        if name not in data_from.scenes:
            raise SystemExit(f"{name!r} is not a scene of {library}: {list(data_from.scenes)}")
        data_to.scenes = [name]
    (scene,) = data_to.scenes
    start_up = [other for other in bpy.data.scenes if other is not scene]
    bpy.context.window.scene = scene
    for other in start_up:
        bpy.data.scenes.remove(other)
    bpy.ops.wm.save_as_mainfile(filepath=out, check_existing=False)
    print(f"append_demo_scene: wrote {out} with {scene.name!r}")


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    main(arguments)
