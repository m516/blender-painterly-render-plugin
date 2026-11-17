# EXACT-10: the demo scenes as a bundled asset library

**Why.** Micah, 2026-11-17: "Rather than creating a 'Smallpaint Reference' preset (if it doesn't exist yet), some sample
.blend files matching the demo scenes could take advantage of Blender's built-in asset management. No need to remove it yet
if it's already available, and fix it if it's broken." The preset exists and EXACT-06 fixes it; this card ships the demo
scenes as assets.

**Facts (checked in the bundled Blender 5.2.2, Opus).**
- Scene is an asset type: `bpy.types.FileAssetSelectIDFilter` has `filter_scene`. A Scene asset carries its render settings,
  camera, world and objects, so dragging it in or opening its file gives the whole render setup.
- The extension manifest cannot declare an asset library. An add-on registers one in the preferences:
  `bpy.context.preferences.filepaths.asset_libraries.new(name=..., directory=...)` (parameters `name`, `directory`, `library`),
  `UserAssetLibrary` has `name`, `path`, `enabled`, `import_method`, `use_relative_path`.

**Prerequisites.** EXACT-08 (its interface-only builder builds the §9 scene) and therefore EXACT-02 to EXACT-06.

## Create

- `tools/make_demo_assets.py`: a Blender background script (`blender -b --factory-startup --python tools/make_demo_assets.py --
  <build_dir> <out_dir>`). It builds one Scene datablock per demo scene in one file, using the same interface-reachable
  operations as EXACT-08's builder (import its functions; do not copy them):
  1. "Smallpaint Reference (GUI)": the SPEC §9 scene authored through Blender (§9 "Authoring §9 through Blender"), with the
     fixed "Smallpaint Reference" preset applied.
  2. "Painterly Materials", "Painterly Textures", "Painterly Suzanne": port `_build_materials`, `_build_textures` and
     `_build_suzanne` from experiment 022's `showcase_seeded.py`
     (`git show e923ab1:experiments/022-2026-11-17-painterly-look-metric/showcase_seeded.py`), with `bounce = smallpaint` (the
     Painterly look; never cycles mode) and Blender units.
  Each scene: `scene.asset_mark()`, catalog "Painterly/Demo Scenes" (a fixed UUID written to `blender_assets.cats.txt`), a
  preview (a small Painterly render saved as the asset preview; say how), and a one-line description. Output:
  `<out_dir>/painterly_demo_scenes.blend` and `<out_dir>/blender_assets.cats.txt`.
- `src/blender/addon/assets.py`: `register()` adds the library "Painterly Demo Scenes" pointing at the extension's bundled
  `assets/` directory, unless a library with that directory already exists; it records that it added the entry, and
  `unregister()` removes only that entry. It never changes or removes other libraries. Called from the add-on's
  register/unregister.
- `tests/blender/test_assets_registration.py` (fast, a fake preferences object): registering twice adds one entry; an existing
  user library with another directory is kept; unregister removes only our entry; a library the user created with our
  directory before we registered is not removed.
- `tests/blender_it/test_demo_assets_it.py` (slow): install the zip in an isolated profile, enable the add-on, and assert the
  library exists and points at an existing directory; open the `.blend` and assert the four scenes are assets in the catalog;
  append "Smallpaint Reference (GUI)" into a new file and render it at 64 px and 4 passes: bit-identical to the oracle exactly as
  EXACT-08's fast T1 test.

## Modify

- `Makefile`: a `demo-assets` target (after `build`), and `extension` packs `build/assets/*` into the zip under `assets/`.
- `tools/build_extension.py`: include `assets/` in the zip.
- The artist guide (EXACT-09's section of `docs/install.md`): "Demo scenes: open the Asset Browser, choose the library
  Painterly Demo Scenes, then drag a scene in or right-click it and choose Open Blend File."

## Rules

- The generated `.blend` and catalog are build artefacts: never commit them (as with tests/*.blend).
- The "Smallpaint Reference" preset stays (Micah: do not remove it).
- No CONTRACT file and no SPEC edit; if SPEC text is needed, report it.

## Acceptance

- `bash .tmp/haiku/make.sh build lint`
- `make demo-assets && make extension`, then `unzip -l` shows `assets/painterly_demo_scenes.blend` and
  `assets/blender_assets.cats.txt`.
- `.venv/bin/python -m pytest tests/blender/test_assets_registration.py`
- `.venv/bin/python -m pytest tests/blender_it/test_demo_assets_it.py -m slow` (BLENDER set)

## Mutants (each must make a test fail; restore with a fresh mtime)

1. `register()` without the existence check: "registering twice adds one entry" fails.
2. `unregister()` removing every library: "an existing user library is kept" fails.
3. The GUI scene saved without the preset: the bit-identical render fails.

Commit subject: `V1X-EXACT-10: the demo scenes as a bundled asset library`
