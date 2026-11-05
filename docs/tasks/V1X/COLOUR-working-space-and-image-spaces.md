# V1X-COLOUR: the working colour space, image colour spaces, and smallpaint units' film scale

Written by a Claude worker (Opus 5.5) on 2026-11-05 from BACKLOG.md's V1X-COLOUR; not yet reviewed by Opus.

## Goal

Make Painterly read colours as Cycles does under Blender 5's colour management, in three parts:

1. **Image colour spaces.** For every OCIO colour space Blender 5.2.2 offers an Image Texture, compare a Painterly
   render with a Cycles render, Non-Color first (TQ.7 TESTS-7). Where they differ and the cause is the export or the
   sync, fix it. Each space whose scene lies in the band's domain becomes a golden scene; a space that misses the band
   goes into the commit's "Golden gaps" table with its numbers.
2. **The scene's working colour space** (Blender 5's per-file `bpy.data.colorspace.working_space`: Linear Rec.709,
   Linear Rec.2020 or ACEScg). Measure Painterly against Cycles under each, and say whether colours are read in it.
   Fix what needs no SPEC or CONTRACT change. The closure-selection luminance (SPEC §6: fixed Rec.709 luma weights,
   where Cycles' `rgb_to_y` follows the working space) is a SPEC change: write it below as a proposed amendment with the
   measurements, and do not change the behaviour.
3. **smallpaint units' 1/255 film scale**: analysis and a proposal only, below.

## Read first

- `docs/spec.md` §6 (lobe choice, units), §8 (output modes).
- `src/blender/addon/sync/image.py` (the classification port and the export), `experiments/013-2026-11-03-colour/`.
- `tests/blender_it/golden_batch_10_scenes.py`, `test_golden_batch_10.py`, `golden_scenes.py`, `render_golden.py`,
  `golden_rule.py` (the band and its domain).
- Cycles v5.2.2: `intern/cycles/util/colorspace.cpp` (`detect_known_colorspace`, `is_builtin_colorspace`, which
  config it reads), `intern/cycles/scene/shader.cpp:995-1023` (`init_xyz_transforms`: `xyz_to_*`, `rec709_to_*`,
  `rgb_to_y` from the scene-linear space), `intern/cycles/kernel/util/colorspace.h:34-37` (`linear_rgb_to_gray`).
- `src/cycles/shim/scene/shader.cpp:53-85` (the shim's fixed Rec.709 matrices), `src/painterly/kernel/closure/lobe.h:23-28`.

## Create / Modify

- Create: this card; `tests/blender_it/golden_colour_scenes.py`, `tests/blender_it/test_golden_colour.py` (the
  colour-space goldens); `tests/blender/test_sync_image.py` gains the working-space tests.
- Modify: `src/blender/addon/sync/image.py` (the configuration it reads), `tests/blender_it/golden_scenes.py` (one
  registry entry per colour scene), `tests/blender_it/render_golden.py` only if a scene needs the working space set
  after the reopen (it does not: the working space is saved in the .blend).
- Do not touch: `third_party/`, `docs/spec.md`, CONTRACT files (`_painterly.pyi`), the core.

## Steps

1. Probe Blender 5.2.2 (through the host wrapper): the working-space API, which configuration Python's
   `PyOpenColorIO.GetCurrentConfig()` returns after a working-space change, the image colour-space enum.
2. Sweep: for each working space and each image colour space, render the N10 byte-image scene in Cycles and in
   Painterly in one Blender session and record max |P − C| (golden rule units), Cycles' maximum, and whether the scene
   is in the band's domain. Also a colour → float link (Cycles' `rgb_to_y`) and a constant colour.
3. Fix the export where the sweep shows Painterly reads the image differently from Cycles.
4. Golden scenes for every space that meets the band in the domain; Golden gaps for the rest.
5. Write the measurements, the SPEC §6 amendment and the film-scale proposal below.

## Acceptance

1. `make.sh check test-blender vendor-check audit blender-it` exit 0.
2. Each new golden scene meets the band; every missing space is in the commit's Golden gaps table with numbers.
3. Non-Color has a golden scene (TESTS-7: a render that fails if `space.isData()` stops deciding the class).

## Measurements

(Filled in by the implementation commit.)

## Proposed SPEC §6 amendment (closure-selection luminance in the working space)

(Filled in by the implementation commit.)

## Proposal: smallpaint units' 1/255 film scale as a plain exposure

(Filled in by the implementation commit.)
