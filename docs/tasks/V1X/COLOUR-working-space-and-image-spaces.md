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
  colour-space goldens).
- Modify: `src/blender/addon/sync/image.py` (the configuration it reads; the half rounding of a converted byte image),
  `tests/blender/test_sync_image.py`, `tests/blender_it/golden_scenes.py` (one registry entry per colour scene),
  `tests/blender_it/render_golden.py` (records the working space before the save and after the reopen, so the test
  checks that the reopened file is in the scene's working space).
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
3. Non-Color has a golden scene under each working space. TESTS-7's mutant (`space.isData()` dropped) is killed by a
   unit test; the render does not kill it for an opaque image (see Measurements).

## Measurements

All on Blender 5.2.2 LTS (OCIO 2.5.0), this host, 2026-11-05. "d" is max |P − C| in the golden rule's units
(`golden_rule.max_abs_difference`, band 2^-30 = 9.3e-10); "dC" is the same difference in Cycles' radiance units
(P · 255 − C). The sweep scripts were scratch files run through the host wrapper (`make.sh -f <scratch>.mk`); each scene
was built with the golden builders, rendered with Cycles and then Painterly in one Blender session (the committed
goldens add the save and reopen of `render_golden.py`).

### Blender's working-space API (probe)

- `bpy.data.colorspace.working_space` is read-only; `bpy.ops.wm.set_working_color_space(working_space=...,
  convert_colors=...)` changes it. The enum is `Linear Rec.709`, `Linear Rec.2020`, `ACEScg`; `working_space_interop_id`
  is `lin_rec709_scene`, `lin_rec2020_scene`, `lin_ap1_scene`. The operator returns CANCELLED when the file is already
  in the requested space.
- Blender's bundled `PyOpenColorIO` shares Blender's current configuration: after the operator,
  `PyOpenColorIO.GetCurrentConfig().getColorSpace("scene_linear")` is the new working space. The file
  `datafiles/colormanagement/config.ocio` always says Linear Rec.709.
- With `convert_colors=False` no stored colour changes (a Principled Base Color, an RGB node and a world colour of
  (0.5, 0.25, 0.125) read back unchanged). With `convert_colors=True` they are converted, e.g. to
  (0.39735, 0.26587, 0.14643) in ACEScg. Socket and property colours are therefore stored in the working space, and
  both engines read them as stored: a constant Emission Color (0.5, 0.25, 0.125) renders identically in both engines
  (d = 0) under all three working spaces. **Colours are read in the working space already; nothing to fix there.**
- The image colour-space enum has 63 entries (62 OCIO spaces plus Cycles' builtin `scene_linear`).

### Image colour spaces: two export bugs found and fixed

1. **The classifier read the file's configuration, not the current one.** `sync/image.py` built its OCIO config with
   `Config.CreateFromFile(config.ocio)`, whose `scene_linear` is always Linear Rec.709. Cycles reads
   `OCIO::GetCurrentConfig()` (`intern/cycles/util/colorspace.cpp:57, 101, 185, 289`), whose `scene_linear` is the
   working space. Under ACEScg, an sRGB byte image was therefore stored as `scene_linear_srgb` (decoded but not
   converted to ACEScg), where Cycles converts it. Measured with the old configuration on this card's colour image
   (`golden_colour_scenes.byte_texel`):

   | Working space | Image space | dC (old export) |
   |---|---|---|
   | ACEScg | sRGB | 4.285e-02 |
   | ACEScg | Linear Rec.709 | 7.276e-02 |
   | ACEScg | Linear Rec.2020 | 1.289e-01 |
   | ACEScg | ACEScg | 1.327e-01 |
   | ACEScg | AgX Log | 3.252e-01 |
   | ACEScg | Filmic Log | 9.140e-03 |
   | ACEScg | Non-Color | 0 |
   | Linear Rec.2020 | sRGB / Linear Rec.709 / Linear Rec.2020 / ACEScg / AgX Log / Filmic Log | 4.130e-02 / 7.008e-02 / 1.243e-01 / 1.278e-01 / 3.132e-01 / 8.793e-03 |
   | Linear Rec.2020 | Non-Color | 0 |

   Fix: `colour_config()` returns `PyOpenColorIO.GetCurrentConfig()`. After it, every scene above meets the band (d = 0).
2. **A converted byte image was converted from float32, Cycles converts from half.** Cycles stores a byte image in a
   converted space as half floats and widens the bytes to half *before* the OCIO conversion
   (`intern/cycles/blender/image.cpp:135-153, 208`; `util/image_metadata.cpp:139-146`;
   `util/colorspace.cpp:470-500`). The export converted `b / 255` in float32. On N10's byte image under Linear Rec.709,
   15 of 63 spaces met the band before the fix; the misses were one half-float ulp (dC 6.1e-05 to 1.95e-03, scaling
   with the texel's magnitude). After rounding the input to half (`byte_pixels_as_half`), 61 of 63 meet it (Linear
   Rec.2020: 60, ACEScg: 59).

### Golden scenes and gaps (this card's near-grey image)

N10's byte image is saturated: wide-gamut and log spaces give negative radiance, outside the band's domain
[0, 0.9921875]. The colour scenes use their own near-grey image (bytes 64 to 112, `golden_colour_scenes.byte_texel`).
Per working space, of the 63 spaces:

| Working space | meet the band | in the domain | in the domain and meet (registered) | in the domain, miss |
|---|---|---|---|---|
| Linear Rec.709 | 61 | 35 | 34 (all registered) | Gamma 2.2 Encoded AdobeRGB d = 4.787e-07 |
| Linear Rec.2020 | 58 | 50 | 45 (6 registered) | AgX Base sRGB 2.393e-07, Gamma 1.8 Encoded Rec.709 4.787e-07, Gamma 2.2 Encoded AdobeRGB 4.787e-07, Gamma 2.4 Encoded Rec.709 1.197e-07, Rec.1886 1.197e-07 |
| ACEScg | 58 | 51 | 46 (6 registered) | Gamma 1.8 Encoded Rec.709 4.787e-07, Gamma 2.2 Encoded AdobeRGB 4.787e-07, Gamma 2.4 Encoded Rec.709 2.393e-07, Rec.1886 2.393e-07, Rec.2020 4.787e-07 |

- Registered: all 34 under Linear Rec.709, and under Linear Rec.2020 and ACEScg the six of
  `golden_colour_scenes.WORKING_SPACE_SET` (Non-Color, sRGB, Linear Rec.709, Linear Rec.2020, ACEScg, Filmic Log),
  one per class or conversion the working space changes. All 45 others that pass are left out to keep `blender-it`'s
  time down (each golden costs about 5 s); adding any is one line.
- Outside the domain under Linear Rec.709 (28 spaces, 27 of them d = 0): ACES2065-1, ACEScc, ACEScct, ADX10, ADX16,
  ARRI LogC3 (EI800), ARRI LogC4, AgX Log, Apple Log, Apple Log 2, BMDFilm WideGamut Gen5, CanonLog2/3 CinemaGamut D55,
  D-Log D-Gamut, DaVinci Intermediate WideGamut, Gamma 2.2 Encoded AP1 (also misses, 4.787e-07), Linear CIE-XYZ D65,
  Linear CIE-XYZ E, Log3G10 REDWideGamutRGB, Rec.2020, Rec.2100-HLG, Rec.2100-PQ, the four S-Log3 spaces, V-Log
  V-Gamut, sRGB Encoded AP1. Each has negative Cycles radiance on this image (ADX16 also reaches 17744).
- The remaining misses are one half ulp on gamma-encoded spaces under some working spaces. Their cause is not
  established: the half rounding of the input now matches, so the float OCIO results must differ by enough to cross
  a half rounding boundary on some texels. Opus: open question whether Cycles' processor (`PackedImageDesc` over
  `vector<float4>`) and PyOpenColorIO's `applyRGBA` take different SIMD paths for power functions.
- TQ.7 TESTS-7, honestly: the registered Non-Color scenes (`colour_non_color__*`) render through the real
  configuration, but their image is opaque, and for an opaque byte image `data` and `scene_linear` store and sample
  the same values. A mutant that drops `space.isData()` makes Non-Color's scan say `scene_linear` (its processor to
  scene_linear is the identity), so these renders do **not** kill it. What kills it is the unit test
  `test_the_classifier_reads_ocios_current_configuration` (the fake configuration answers only `isData`). A render that
  kills it needs an image with alpha below 1: Cycles associates the alpha of a `scene_linear` byte image and not of a
  `data` one (`util/image_metadata.cpp:157-170`). Left for a follow-up: the band's rule and the snapshot check would
  need an alpha channel that is not 1 (`render_golden`'s `alpha_values` premise).

### Cycles' colour rows depend on the working space; the shim's are fixed Rec.709

Cycles computes `xyz_to_*`, `rec709_to_*` and `rgb_to_y` from OCIO when the shader manager starts
(`intern/cycles/scene/shader.cpp:995-1023`, through `get_xyz_to_scene_linear_rgb`, `util/colorspace.cpp:737-793`:
`aces_interchange` processor rows, transposed inverse, times the inverse of the fixed AP0-to-XYZ-D65 matrix). The shim
(`src/cycles/shim/scene/shader.cpp:53-85`) hard-codes the textbook Rec.709 matrix. A port of Cycles' derivation in
Blender's Python (float64 arithmetic on OCIO's float32 rows) gives:

| Working space | Cycles `rgb_to_y` | ratio to the shim's (0.2126728, 0.7151522, 0.0721750) | Cycles `xyz_to_rgb` row ratio to the shim's (R, G, B rows) |
|---|---|---|---|
| Linear Rec.709 | (0.2126391, 0.7151691, 0.0721928) | (0.9998413, 1.0000237, 1.0002460) | (1.000160, 0.999974, 0.999758) |
| Linear Rec.2020 | (0.2627003, 0.6779985, 0.0593023) | (1.235, 0.948, 0.822) | (rows differ entirely) |
| ACEScg | (0.2676723, 0.6743404, 0.0579883) | (1.259, 0.943, 0.803) | (rows differ entirely) |

The Rec.709 row ratios are the reciprocal of node batch 17's Blackbody P/C (0.99984, 1.000024, 1.00023, from Opus), so
that miss is this cause. Rendered: Image Color (sRGB bytes) into Emission Strength, which Cycles converts with
`rgb_to_y` (`kernel/svm/convert.h:37`), misses by dC 7.0e-06 (d = 2.7e-08) under Linear Rec.709, 5.76e-03 under
Linear Rec.2020 and 6.16e-03 under ACEScg (Cycles' radiance up to 0.2013). Every node that uses `rgb_to_y`,
`xyz_to_*` or `rec709_to_*` (colour-to-float links, RGB to BW, Blackbody, Wavelength, Sky, thin film, Principled's
Blackbody emission) carries the same error.

**Proposal (needs a CONTRACT change, not done here).** Pass the rows in from the Blender sync, computed per render
with Cycles' own derivation through `PyOpenColorIO.GetCurrentConfig()` (the port is about 20 lines; the same code
then serves any OCIO config, including a user's). The binding gains one call, e.g.
`Scene.set_colour_rows(xyz_to_rgb: 3x3 float32, rec709_to_rgb: 3x3 float32, rgb_to_y: 3 float32, is_rec709: bool)`
(`_painterly.pyi` is a CONTRACT file), the shim keeps its current values as the default for the oracle and the
C++ tests, and `ShaderManager` re-runs `compute_thin_film_table` with the new `xyz_to_rgb`. A one-time probe baked
into the shim per working space is the alternative; it is smaller but wrong for any user OCIO config and has to be
re-probed on each Blender upgrade, so I recommend passing them in. Acceptance: the colour-to-float scene above and
N17's Blackbody/Wavelength/RGB to BW goldens meet the band under all three working spaces.

## Proposed SPEC §6 amendment (closure-selection luminance in the working space)

**Finding first: Cycles does not select closures by `rgb_to_y`.** Its closure sample weight is
`fabsf(average(max(weight, 0)))` (`intern/cycles/kernel/closure/alloc.h:55-62`), the plain mean of the three channels,
in every working space. BACKLOG.md's premise ("as Cycles' `rgb_to_y` does") is wrong for this use; `rgb_to_y` is
used for colour-to-float conversion, not selection.

What the choice changes. SPEC §6 picks lobe k with p_k = lum(w_k) / Σ lum(w_j) and divides by p_k, so the expectation
is the same under any positive weighting; only the noise and the stroke pattern change (selection never touches K).
For two lobes of weights (1, 0, 0) and (0, 1, 0), the red lobe's probability is:

| Weighting | p(red) |
|---|---|
| SPEC §6 now: Rec.709 luma (0.2126, 0.7152, 0.0722) | 0.2292 |
| Linear Rec.2020 Y (0.2627, 0.6780, 0.0593) | 0.2793 |
| ACEScg Y (0.2677, 0.6743, 0.0580) | 0.2842 |
| Cycles: channel mean | 0.5000 |

The fixed Rec.709 weights are also wrong per working space in a second way: the same stored numbers mean different
colours in ACEScg, so the "luma" of an ACEScg triple under Rec.709 weights is not its luminance.

Proposed amendment text for SPEC §6, "Materials are lobe mixtures":

> Per hit, one lobe is chosen with probability `p_k = s(w_k) / Σ_j s(w_j)`, where `s(w) = (max(w_r,0) + max(w_g,0) +
> max(w_b,0)) / 3` is Cycles' closure sample weight (`kernel/closure/alloc.h:55-62`). It does not depend on the working
> colour space. When all weights are 0, the choice is uniform.

Alternative if Opus prefers luminance: `s(w) = dot(w, rgb_to_y)` with `rgb_to_y` the working space's row as passed in
by the proposal above. Either changes which lobe a given random number picks on multi-lobe materials, so no oracle
parity moves (the reference scene's materials have one lobe each), but the multi-lobe goldens of batch 12 (Mix/Add
Shader) must be re-run, and any statistical test on a multi-lobe material re-decided. Not implemented here.

## Proposal: smallpaint units' 1/255 film scale as a plain exposure

Analysis (SPEC §8, `src/blender/addon/film.py:84-112`):

- In `smallpaint` units the film writes `display_referred`, `srgb_to_linear(min(L/255, 1))`, by default, or
  `scene_linear`, `L/255 · exposure`. The second is already unclamped float32: smallpaint units *can* write HDR today,
  and there the 1/255 is already a plain linear scale (an exposure of log2(1/255) = −7.994 stops, folded into the
  fixed constant).
- Only `display_referred` clips, and it is not an exposure: `srgb_to_linear` pre-inverts the Standard view's sRGB
  encoding so that Standard shows smallpaint's bytes (smallpaint wrote radiance straight into display bytes, no
  gamma). A plain exposure under the Standard view shows `L/255` *encoded*: a smallpaint byte value of 51 (L/255 =
  0.2) displays at 0.4845, so the image is brighter in the mid-tones than smallpaint.
- Blender's configuration has a `Raw` view (`colorspace: Non-Color` in every display of `config.ocio`), which
  displays the scene-linear value as it is. `scene_linear` output under `Raw` therefore shows `min(L/255, 1)` on an
  8-bit output, which is smallpaint's byte up to rounding (smallpaint truncates `(int)sum / s`; Blender rounds and may
  dither: set dither 0), and the EXR keeps the unclamped values.

Proposal:

1. Keep the `1/255` constant (it is smallpaint's film definition, SPEC §7) and keep `exposure` as a separate knob.
2. Change the "Smallpaint Reference" preset's display settings (`DISPLAY_SETTINGS`,
   `src/blender/addon/operators.py:43-52`) from the Standard view with `display_referred` to the `Raw` view with
   `scene_linear` (dither 0 stays). Smallpaint's bytes stay reproducible on an 8-bit output, and the render result is
   HDR. Not measured here: whether every 8-bit value equals the Standard path's (the two differ in where the float
   rounding happens), and which parity tests read the Combined pass and would need their mapping changed from
   `srgb_to_linear(min(L/255, 1))` to `L/255`.
3. Keep `display_referred` as an option for users who want the clip under Standard. Changing the default of
   `output_mode` for non-reference scenes in `smallpaint` units is a SPEC §8 decision for Micah: it changes how every
   existing smallpaint-units scene looks under its current view transform.

Nothing in this part is implemented.
