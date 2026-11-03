# Generated scenes

`scenes/` holds no committed files. The reference scene of SPEC §9, authored in Blender as a `.blend`,
is generated, not stored:

    make reference-blend

This runs `tools/make_reference_scene.py` inside Blender 5.2.2 and writes
`build/scenes/smallpaint_reference.blend`. The `.blend` holds the ten SPEC §9 objects as Blender meshes,
lights and Principled materials, a 400 × 400 smallpaint camera, and the PAINTERLY engine with the
smallpaint display settings.

`make blender-it` depends on the target, so a fresh checkout has the file before the parity test
(`tests/blender_it/test_reference_blend.py`) runs. The test skips when the file is missing.
