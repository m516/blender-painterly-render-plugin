# Experiment 013: how do Blender's image pixels and colour spaces reach Cycles' image textures? (colour)

Pre-registered by Opus on 2026-10-09 in card T6.8 (X-colour in `docs/plan.md`). Run on 2026-11-03.

## Background

- `docs/plan.md`, "Experiments programme": X-colour asks whether Blender's bundled PyOpenColorIO sees Blender's colour
  configuration, and what `Image.pixels` holds. Milestone M6 samples Blender's image textures with Cycles' own kernel code.
- Painterly has no OCIO (`docs/plan.md`, M6). Cycles classifies each image's colour space with OCIO
  (`intern/cycles/util/colorspace.cpp:281-383`; `is_builtin_colorspace()` `:385-448`; `colorspace_is_data()` `:171-206`). The
  class decides how the pixels are stored and sampled (`util/image_metadata.cpp:124-170, 484-611`;
  `kernel/svm/image.h:22-38`):
  - bytes in the sRGB encoding stay bytes and are converted to linear after interpolation;
  - bytes in any other non-linear colour space are converted with OCIO and stored as half floats;
  - unassociated alpha is associated on load, for bytes with integer division.
- Card T6.8 reproduces this storage model in painterly's in-memory `ImageManager` (`src/cycles/shim/scene/image.h`). Its
  caller gives, per image:
  - the class (`PainterlyImageColorSpace`: scene linear, scene linear sRGB, data or converted);
  - the pixels as Blender holds them, and for the converted class the pixels converted to scene linear, by a rule that
    depends on the alpha type (the comment on `PAINTERLY_IMAGE_COLORSPACE_CONVERTED`).
  M6b's Python export will supply these from `bpy`. The export rests on three assumptions, H1-H3, and on the storage model
  itself, H4. Measurement H4(f) compares the converted-class rule with Blender's Cycles for alpha below 1.
- Cycles reads an image file itself, with OpenImageIO, unless the image is packed, generated, a movie or modified. Only then
  does it read Blender's buffer (`intern/cycles/blender/util.h:326-342`, `blender/shader.cpp:928-968`,
  `blender/image.cpp:46-227`). Painterly always reads Blender's buffer, through `Image.pixels`.
- No earlier experiment concerns images or colour. Experiment 005 fetched Blender 5.2.2 (`make blender`).

## Hypothesis

Every observable is a count, a set or an exact equality, so the decision rules need no tolerance and no statistical test, as
in experiment 005. The tolerances inside the classification of H2 are Cycles' own (`util/colorspace.cpp:412-441`).

- **H1. Blender's bundled Python imports PyOpenColorIO and loads Blender's own colour configuration, which names every colour
  space that Blender offers for images.**
  - Derivation: Blender's Cycles classifies colour spaces with OCIO's current configuration (`util/colorspace.cpp:281-383`),
    which inside Blender is Blender's own. Painterly's classification needs the same configuration in Python.
  - Observables, from `probe_blender.py` inside `blender -b --factory-startup`:
    - (a) whether `import PyOpenColorIO` succeeds;
    - (b) whether `PyOpenColorIO.Config.CreateFromFile(p)` succeeds for
      `p = os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles", "colormanagement", "config.ocio")`;
    - (c) of the enum identifiers of `bpy.types.ColorManagedInputColorspaceSettings.bl_rna.properties["name"].enum_items`
      (the colour spaces Blender offers for images), those for which `config.getColorSpace(identifier)` returns `None`.
  - Decision: supported iff (a) and (b) succeed and (c) is empty.
- **H2. A Python port of Cycles' classification puts the roles `scene_linear`, `default_byte` and `data` of that configuration
  into the classes scene linear, scene linear sRGB and data.**
  - Derivation: `classify.py` ports `detect_known_colorspace()` with OCIO, line by line:
    - `colorspace_is_data()` (OCIO's `isData()`);
    - then `is_builtin_colorspace()` on the processor from the colour space to the role `scene_linear` (`get_processor()`,
      `:90-170`), with `compare_floats()` of `util/math_base.h:780-…` and `color_srgb_to_linear()` of `util/color.h:63-69`;
    - a colour space in none of the three classes is converted.

    In Blender's configuration the role `scene_linear` is the working space itself (an identity processor), `default_byte` is
    sRGB on the working primaries, and `data` is a data colour space.
  - Observables: `classify.py`'s class for every enum identifier of H1(c), reported as a table; and its class for
    `config.getRoleColorSpace(r)`, for r = `scene_linear`, `default_byte` and `data`.
  - Decision: supported iff the three roles give scene linear, scene linear sRGB and data.
- **H3. `Image.pixels` holds Blender's buffer unchanged: bytes as b / 255 with unassociated alpha, floats exactly, and row 0 at
  the bottom of the image.**
  - Derivation: Cycles' `BlenderImageLoader` copies Blender's byte and float buffers without conversion
    (`blender/image.cpp:96-187`), treats bytes as unassociated and floats as associated (`:62`), and the kernel samples row 0
    at v = 0 (`kernel/device/cpu/image.h:365`). If `Image.pixels` exposes the same buffers, M6b's export can rebuild the exact
    bytes as round(255 · p).
  - Observables:
    - The probe writes a 3 x 2 8-bit RGBA PNG with the standard library (`zlib`, `struct`; the bytes are in Method step 3),
      loads it with `bpy.data.images.load()` and reads `image.pixels.foreach_get()` into a float32 array. Pixel row y of
      `Image.pixels` is compared with PNG scanline 1 - y (PNG stores the top row first).
    - (a) the number of channels where round(255 · p) differs from the written byte;
    - (b) measured only: the number of channels where p differs from float32(b) / float32(255);
    - (c) a 3 x 2 RGBA float image made with `bpy.data.images.new(..., float_buffer=True)` and filled with
      `pixels.foreach_set()` (values in Method step 3) is saved as a 32-bit float OpenEXR and loaded again: the number of
      channels whose float32 bits differ from the values set.
  - Decision: supported iff (a) = 0 and (c) = 0.
- **H4. Blender's Cycles stores and samples images as card T6.8's model predicts, for the unpacked and the packed image
  alike.**
  - Derivation: T6.8's `ImageManager` reproduces upstream's storage rules, and its doctests pin upstream's kernel path. If that
    model is Cycles' behaviour, each render below equals its prediction exactly.
  - Scene (Method step 3):
    - an orthographic camera looks at a plane that fills the 4 x 4 pixel frame; the world is black;
    - the plane's material is Combine XYZ (u, v, 0) → Image Texture (Vector) → Emission (Strength 1) → Material Output, so
      every shading point samples the image at the same (u, v);
    - Cycles on the CPU, 1 sample, no denoising, view transform Standard, look None, exposure 0, gamma 1; the output is a 32-bit
      float OpenEXR, read back with `Image.pixels` (exact by H3(c)).

    A configuration's observable is the RGB of its 16 pixels, which must be equal.
  - Control: an Emission colour (0.25, 0.5, 0.75) without a texture must render as exactly (0.25, 0.5, 0.75). If it does not,
    H4 is inconclusive.
  - Configurations. Each is rendered twice: with the image file unpacked (Cycles' OpenImageIO loader), and after
    `image.pack()` (Cycles' `BlenderImageLoader`). Closest interpolation and extension Extend unless stated.
    - (a) The EXR of H3(c), colour space the role `scene_linear`, (u, v) = (0.5, 0.25), texel (1, 0): the render equals that
      texel's floats.
    - (b) The PNG of H3, colour space the role `data`, (u, v) = (0.5, 0.25): the render equals
      float32(b) · (float32(1) / float32(255)) per channel of texel (1, 0) (`kernel/device/cpu/image.h:54-58`; the alpha of
      data is never associated).
    - (c) A 1 x 1 PNG (20, 10, 0, 128), colour space the role `default_byte`, alpha mode Straight, (u, v) = (0.5, 0.5).
      Cycles associates the bytes as (b · 128) // 255 = (10, 5, 0), reads them as float32(b') · (1 / 255), and converts them
      with the linear segment of `color_srgb_to_linear_sse2()` (`util/color.h:319-326`; every value is below 0.04045). The
      render equals float32(float32(b') · (float32(1) / float32(255))) · (float32(1) / float32(12.92)) per channel.
    - (d) A 2 x 1 PNG (0, 0, 0, 255), (255, 255, 255, 255), colour space `default_byte`, Linear interpolation,
      (u, v) = (0.5, 0.5), halfway between the two texels. Interpolating the encoded values first predicts the red channel
      srgb_to_linear(0.5) = 0.214041140… (float64). Converting first predicts 0.5.
    - (e) A 1 x 1 PNG (b, b, b, 255), (u, v) = (0.5, 0.5), in the first enum identifier of H1(c), in enum order, that
      `classify.py` puts in the converted class and that is not data. Here b is the smallest value in 1..254 for which the
      two predictions below differ in at least one channel; OCIO is PyOpenColorIO's default CPU processor from that colour
      space to `scene_linear`, applied to RGBA with alpha 1. If no colour space or no b qualifies, (e) is reported as not
      run and drops out of the decision.
      - Half storage (`blender/image.cpp:146-154`, `util/colorspace.cpp:469-534`):
        float16(OCIO(float16(float32(b) / float32(255)))) per channel.
      - Float storage: float32(OCIO(float32(b) / float32(255))).
  - Decision: supported iff all of these hold, for the unpacked and the packed image:
    - the control is exact;
    - (a), (b), (c) and the half-storage prediction of (e) are exact;
    - in (d) the red channel is closer to 0.214041140 than to 0.5.
- **Measurements (no decision rule):** H3(b); whether `PyOpenColorIO.GetCurrentConfig().getCacheID()` equals the loaded
  configuration's; the `classify.py` table of H2; `bpy.app.version_string` and `PyOpenColorIO.__version__`; and H4(f).
  - H4(f), the converted class with alpha below 1, for card T6.8's caller contract (the comment on
    `PAINTERLY_IMAGE_COLORSPACE_CONVERTED`). (e)'s colour space and b, a 1 x 1 PNG (b, b, b, 128), (u, v) = (0.5, 0.5),
    rendered unpacked and packed, once with alpha mode Premultiplied and once with Straight. If (e) is not run, (f) is not
    run.
  - Each render's RGB is reported per channel next to two predictions. They use c = float32(float16(float32(b) /
    float32(255))) and a = float32(float16(float32(128) / float32(255))) (`blender/image.cpp:146-154`), float32 arithmetic
    in the order written, and (e)'s OCIO processor applied to RGBA with alpha a:
    - Cycles' pipeline (`util/image_metadata.cpp:498-509, 565-578`; `util/colorspace.cpp:498-503, 524-528`):
      Premultiplied float16(OCIO(c · (1 / a)) · a); Straight float16(OCIO(float16(c · a) · (1 / a)) · a);
    - card T6.8's caller contract: Premultiplied the same expression; Straight float16(float16(OCIO(c)) · a).

## Method

1. From the repository root: `make env`, then `make blender` (Blender 5.2.2 under `.cache/blender/`, as in experiment 005).
2. `experiments/013-2026-11-03-colour/` holds `README.md`, `classify.py`, `probe_blender.py`, `run.sh` and `results.json`.
   - `probe_blender.py` runs inside Blender. It uses the standard library, `bpy`, and the `numpy` and `PyOpenColorIO` that
     Blender bundles. JAX is not available inside Blender, and nothing here is compute-heavy.
   - It writes every generated file under `experiments/013-2026-11-03-colour/out/`, which git ignores.
3. `sh experiments/013-2026-11-03-colour/run.sh` runs
   `"$(.venv/bin/python tools/fetch_blender.py --print-path-only)" -b --factory-startup --python-exit-code 1 --python experiments/013-2026-11-03-colour/probe_blender.py -- experiments/013-2026-11-03-colour/results.json`.
   - The PNG of H3 is 3 x 2. Its top scanline is (255, 0, 0, 255), (0, 128, 255, 128), (7, 10, 13, 0). Its bottom scanline is
     (1, 2, 3, 255), (64, 128, 192, 255), (250, 251, 252, 254).
   - The float image of H3(c), in `Image.pixels` order (bottom row first): row 0 is (0, 0, 0, 0), (0.1, 0.2, 0.3, 1),
     (4, 8, 16, 0.25); row 1 is (0.25, 0.5, 1, 1), (1/3, 2/3, 1, 0.5), (0.001, 65504, 0, 1); every value as float32. It is
     saved with `file_format = "OPEN_EXR"`, 32-bit float (`use_half_precision = False`).
   - The probe runs H1, H2 and H3, then H4's control, then H4's configurations, then H4(f). Each configuration renders
     unpacked, then packed.
4. `results.json`, written with `json.dumps(..., indent=2, sort_keys=True)`, has these keys:
   - `registration` (`"2026-10-09, card T6.8 (Opus)"`), `run_date`, `blender_version`, `ocio_version`;
   - `H1`, `H2`, `H3` and `H4`, each with its observables and `supported`;
   - `measurements`.

   Every float is written as its decimal value next to its float32 bit pattern in hex.
5. Results: tables of the observables. Conclusion: it starts with `DRAFT (Haiku) — pending Opus review.`, then gives each
   hypothesis as supported or refuted, with the deciding numbers. The running card adds the experiment's row to
   `experiments/README.md` with status `draft`.

## Results

Run on 2026-11-03 with `sh experiments/013-2026-11-03-colour/run.sh` (`BLENDER` set to MAIN's
`.cache/blender/blender-5.2.2-linux-x64/blender`): exit 0. `blender_version` `5.2.2 LTS`, `ocio_version` `2.5.0`,
`results.json` next to this file, run with the frozen Method step 3 settings. Numbers are exact counts or the float32
bits given in `results.json`. Re-run from this commit (after Opus's ruling on the export, with `sync/image.py` committed
beside it): exit 0, and `results.json` is byte-identical to the committed file, so no field changed, including
`run_date`, `blender_version` and `ocio_version`.

| Hypothesis | supported | Deciding numbers |
|---|---|---|
| H1 | true | (a) `PyOpenColorIO` imports; (b) the config loads; (c) 63 enum identifiers, 0 missing from the config |
| H2 | true | `scene_linear` role `Linear Rec.709` → `scene_linear`; `default_byte` role `sRGB` → `scene_linear_srgb`; `data` role `Non-Color` → `data` |
| H3 | false | (a) 0 of 24 byte channels differ from the written bytes; (c) 13 of 24 float channels differ in bits |
| H4 | false | control exact (0.25, 0.5, 0.75); (a) fails unpacked and packed; (b), (c), (e) exact and (d) closer to the linear prediction, unpacked and packed |

Per hypothesis:

- **H1**: (a) and (b) succeed; (c) is empty.
- **H2**: the classification table has 63 rows. The four named classes are `scene_linear` for `Linear Rec.709`;
  `scene_linear_srgb` for `sRGB`; `data` for `Non-Color`; `converted` for the rest, and `ACES 1.3 sRGB` is the first
  converted identifier in enum order. The table is in `results.json` under `H2`.
- **H3**: (a) holds: row 0 of `Image.pixels` is the PNG's bottom scanline (`row0_is_the_bottom_scanline` true), and
  `round(255 · p)` gives the file's bytes in all 24 channels. (c) fails: the float image saved with
  `file_format = "OPEN_EXR"` and `use_half_precision = False` and loaded again differs from the values set in 13 of 24
  channels, in bits (`results.json` under `H3`, `float_values_saved` and `float_values_loaded`). Under the decision rule
  (supported iff (a) = 0 and (c) = 0) H3 is refuted. (b), measured only: 8 of 24 byte channels differ from
  `float32(b) / float32(255)` by one float32 ulp (Blender computes `b * (1/255)`).
- **H4 control**: exact, 16 of 16 pixels equal.
- **H4 (a), fails unpacked and packed**: the EXR's texel (1, 0) renders as 0.3491891324520111, 0.48452866077423096,
  0.5838350057601929, against the predicted 0.10000000149011612, 0.20000000298023224, 0.30000001192092896. The rendered
  values are the sRGB encoding of the predicted ones to the printed digits (for 0.1: 1.055 · 0.1^(1/2.4) − 0.055 =
  0.3491). This is consistent with the file having been written with the sRGB transfer applied, the same cause as H3(c),
  but the run does not test that cause separately.
- **H4 (b)**: exact, unpacked and packed.
- **H4 (c)**: exact, unpacked and packed.
- **H4 (d)**: red 0.21404118835926056 in both modes, closer to the linear prediction than to 0.5.
- **H4 (e)**: colour space `ACES 1.3 sRGB`, b = 1; the half-storage prediction is matched exactly, unpacked and packed.
- **H4(f), measured only**: `results.json` under `H4` holds the case values. It is not part of any decision, and it is
  not reported here because H4 is refuted.

Substitutions and deviations from the frozen text, each recorded where it applies:

1. **classify.py** loads `src/blender/addon/sync/image.py` by file path (Opus ruling 5). The first run stopped before that
   file was committed; after Opus's ruling on the export (2026-11-03) the file is committed with this experiment, so
   `run.sh` runs from the commit alone.
2. **H3(c) save, an unamended deviation not used for the verdict.** Before the verdict was taken, the probe was run with
   the frozen settings. H3(c)'s save in `probe_blender.py:160-166` is the frozen one (`OPEN_EXR`, `use_half_precision`
   False, nothing else). The verdicts above come from that probe, which also sets the H4 renders' `exr_codec` to `NONE`;
   that is deviation 7.
3. **H4 render settings** not stated in the card: `cycles.pixel_filter_type = "BOX"` with `filter_width = 1.0` (a single
   weight, so the control is exact), `view_transform = "Standard"` with look `None`, exposure 0, gamma 1 as stated, and
   `samples = 1`, `use_denoising = False`. The camera is orthographic (scale 4) and the plane is 8 units across, so every
   pixel samples the same (u, v).
4. **H4 (e)** takes `ACES 1.3 sRGB` and `b = 1` by the card's rule (first converted identifier, smallest `b` that
   separates the predictions).
5. **Conclusion first line** reads `DRAFT (Claude Haiku) — pending Opus review.` (Opus ruling 6).
6. **Measurement not explained**: `GetCurrentConfig().getCacheID()` differs from the loaded configuration's cache ID
   (`current_config_cache_id_equals_loaded` false). It is recorded and not investigated (no decision uses it).
7. **H4 render settings, `exr_codec`.** `probe_blender.py:209-211` (`fresh_scene`) sets `color_depth` `"32"` (the frozen
   32-bit float OpenEXR) and `exr_codec` `"NONE"`, which the frozen Method does not state. It applies to every H4 render
   (control, (a)-(e) and H4(f)), unpacked and packed. H3(c)'s save does not use it. So H4's verdict comes from renders
   with an unfrozen codec setting, and the run does not separate that setting's effect. H4(a) is the only failing H4
   item, and its render passes through a file written with that setting. The re-run from this commit reproduced the
   committed results, so the setting is what the committed results rest on; the run does not separate its effect.

## Conclusion

Opus review (2026-11-03): H1 and H2 supported, and H3 and H4 refuted, as the frozen rules decide. The draft below
is accurate, with one addition. The export's float path rests on the in-memory round trip of `Image.pixels`, which
this run did not measure; the card's Step 1 probe showed it. N10's golden scene, which uses a float image made in
memory, is the first committed end-to-end test of that path, and a failure there reopens this conclusion. The
refutations are real facts about Blender 5.2.2: a float image saved to EXR and loaded again changes 13 of 24 channels'
bits, so nothing in Painterly may rely on that round trip.

- **H1 supported.** `PyOpenColorIO` 2.5.0 imports inside Blender 5.2.2 and loads Blender's configuration, which names all
  63 colour spaces offered for images (0 missing).
- **H2 supported.** The three roles of the configuration (`scene_linear` = `Linear Rec.709`, `default_byte` = `sRGB`,
  `data` = `Non-Color`) classify as `scene_linear`, `scene_linear_srgb` and `data`.
- **H3 refuted** under the frozen Method step 3. The byte PNG's bytes survive `Image.pixels` (0 of 24 channels differ),
  but the float32 bits of the float image do not round-trip through the EXR (13 of 24 channels differ).
- **H4 refuted.** The control is exact and (b), (c), (d) and (e) hold, but (a) fails in both the unpacked and the packed
  render (Results, H4 (a)).

Under Opus ruling 1 the card stopped after Results. Opus then ruled that the export goes ahead, because the refutations
bear on Blender's EXR save path and the export does not use it. The export is `src/blender/addon/sync/image.py`, committed
with this experiment; it reads `Image.pixels` in memory and never saves or reloads a file.

- **What the export rests on.** The export's colour-space classes rest on H1 and H2 (`classify_colorspace` is the port
  that `classify.py` measures). Its byte values and row order rest on H3(a): `round(255 · p)` gives the file's bytes in
  all 24 channels, and row 0 of `Image.pixels` is the bottom scanline. Its float values rest on the in-memory round trip
  of `Image.pixels`, which is exact (the probe's `FLOAT_ROUND_TRIP_EXACT` in the card's Step 1, not this run's H3). Its
  storage and sampling rest on H4(b)-(e), which are exact, unpacked and packed.
- **What it does not rest on.** H3(c) and H4(a) fail because a float image saved to an EXR file and loaded again is not
  bit-exact through `Image.pixels` (13 of 24 channels differ in bits). A float image read back from an EXR file is therefore
  not bit-exact through `Image.pixels`, so a golden scene uses an image made in memory, as N10's does.
- **Not decided here.** H4(f), the converted class with alpha below 1, is measured only and is not in any decision, so the
  export's converted path for alpha below 1 rests on card T6.8's caller contract (the comment on
  `PAINTERLY_IMAGE_COLORSPACE_CONVERTED`), which this experiment does not verify.

The verdicts above are the frozen rules' decisions. Blender 5.2.2 LTS, OCIO 2.5.0, `results.json` as above.
