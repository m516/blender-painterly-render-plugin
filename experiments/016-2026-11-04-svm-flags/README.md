# Experiment 016: does compiler math explain the vendored SVM's differences from Blender's Cycles? (EXP-016)

Status: results recorded (2026-11-05). Background, Hypothesis and Method were committed before any render of this
experiment (2904f6b) and are unchanged.

## Background

The V1X node batches' first runs (2026-11-04) measured golden scenes against B9's band, `max |P − C| ≤ 2^-30` in
painterly's output space (`tests/blender_it/golden_rule.py`):
- Noise Texture at defaults on Generated: 2.6e-8, 27.9 band units. On a constant input (Generated × 0 + (0.25, 0.5,
  0.75)) it was still 8.8e-9, 9.4 band units, so the evaluation itself differs, not only its input. Cycles' own spread
  under B9's one-ulp levers on that scene is 1.6 band units (N13's first run).
- White Noise on a constant input: bit-exact (max |P − C| = 0). On Generated: 1.96e-3, because a one-ulp change of a
  hash's input changes its output completely.
- Magic: 26.1 band units on Generated. Wave (bands): 4.1. Wave (rings): 2.1 (N14's first run).

How the two engines compile the same vendored SVM code:
- **Blender's Cycles** (`intern/cycles/CMakeLists.txt` of Blender v5.2.2, in `.cache/vendor/blender-v5.2.2`):
  - `CYCLES_MATH_FLAGS` (`:163-192`): `-fno-trapping-math -fno-math-errno -fno-signed-zeros -ffp-contract=on
    -freciprocal-math`, plus `-fno-signaling-nans -fno-rounding-math -mfpmath=sse` for GCC.
  - Two CPU kernels. The SSE4.2 kernel is built with `CYCLES_SSE42_FLAGS` (`-msse … -msse4.2`, `:97`); the AVX2 kernel
    with `CYCLES_AVX2_FLAGS` (`… -mavx -mavx2 -mfma -mlzcnt -mbmi -mbmi2 -mf16c`, `:99`), and
    `kernel/device/cpu/kernel_avx2.cpp:16-22` defines `__KERNEL_SSE__` up to `__KERNEL_AVX2__`.
  - `device/cpu/device.cpp:51` selects AVX2 when the CPU has it. This host's CPU (AMD Ryzen AI Max+ 395) has avx2, fma
    and avx512f, so every golden reference so far was rendered by the AVX2 kernel. `scene.cycles.debug_use_cpu_avx2 =
    False` (`blender/addon/properties.py:1100`, read at `blender/python.cpp:69`) selects the SSE4.2 kernel.
  - `-ffp-contract=on` contracts `a·b + c` into an FMA only where the target has an FMA instruction: in the AVX2
    kernel, not the SSE4.2 one.
- **Painterly**: `-ffp-contract=off -fno-fast-math` for every source (`cmake/painterly_embree_config.cmake:34-40`,
  the oracle parity's determinism contract), SSE4.2 flags (`src/cycles/CMakeLists.txt:68-82`), no
  `-freciprocal-math`. The vendored SVM is header-included into the same translation unit as the smallpaint path
  (`src/painterly/kernel/integrator/path.h` → `src/painterly/integrator/path_trace.cpp`).
- Both link the same glibc `libm` on this host, so `sinf`, `powf` and the other library calls give the same results.

## Hypothesis

Derived from the flags above: contraction happens only in Blender's AVX2 kernel; reciprocal-math in both of Blender's
kernels and in neither Painterly build of today.
- **Constant-input scenes** (Method): each node's output depends on no hit-point quantity, so a difference is a
  difference of the evaluation alone.
- **H1** (the kernel matters in Blender): Blender's AVX2 and SSE4.2 kernels differ on at least one of the five
  constant-input node scenes.
- **H2** (Cycles' math flags reproduce the SSE4.2 kernel): Painterly built with `CYCLES_MATH_FLAGS` and
  `CYCLES_SSE42_FLAGS` equals Blender's SSE4.2 kernel bit for bit (max |P − C| = 0) on all five node scenes.
- **H3** (and the AVX2 kernel): Painterly built with `CYCLES_MATH_FLAGS`, `CYCLES_AVX2_FLAGS` and `kernel_avx2.cpp`'s
  `__KERNEL_*__` defines equals Blender's AVX2 kernel bit for bit on all five node scenes.
- **H4** (today's build differs from the SSE4.2 kernel): Painterly's current build differs from Blender's SSE4.2
  kernel on at least one of the five node scenes (the remaining difference, reciprocal-math).
- **Exploratory** (reported, no claim):
  - every combination on the Generated-driven scenes of N13 and N14's first runs;
  - every golden scene that `main`'s `make blender-it` runs, against SSE4.2-kernel references, with Painterly's current
    build.

## Method

**Scenes.** B9's golden harness (`tests/blender_it/golden_scenes.py`, `render_golden.py`, `golden_rule.py`): 64×64,
an emission plane, smallpaint units, max |P − C| over every pixel and channel under the golden rule.
- **Node scenes**, the node's output into the Emission colour (scaled into B9's domain as the batch cards do), its
  Vector input linked to a constant `(0.25, 0.5, 0.75)` made by Vector Math ADD of Generated × 0 and that constant, at
  the batch scenes' parameters:
  - Noise (3D fBM, defaults);
  - Magic (depth 3, scale 4);
  - Wave (bands, diagonal, triangle, scale 1);
  - Wave (rings, spherical, saw, scale 1);
  - Voronoi (3D, F1, euclidean, defaults).

  The node rows come from V1X-N13 and V1X-N14 as landed on `v1x`; this experiment runs after they land.
- **Controls**, which must give max |P − C| = 0 in every combination: White Noise and Math ADD on the same constant
  input. If a control differs, the harness is wrong, and the experiment stops and reports.

**Builds** of the extension, each from `v1x` at the run's commit plus a patch committed here (`build-<name>.patch`), in
throwaway worktrees, each installed into a fresh Blender profile:
- `P0` today's flags;
- `P1`: `-ffp-contract=off -fno-fast-math` replaced by `CYCLES_MATH_FLAGS`, SSE4.2 flags unchanged;
- `P2`: P1 plus `CYCLES_AVX2_FLAGS` for every source, and `kernel_avx2.cpp:16-22`'s defines.

The oracle's parity is not this experiment's concern: P1 and P2 are measurement builds only.

**References**: Blender 5.2.2's Cycles with `debug_use_cpu_avx2 = True` (`C_avx2`) and `False` (`C_sse42`). Each
reference is checked to have run the kernel it names by Cycles' info-level log line `Using <uarch> CPU kernels.`
(`device/cpu/device_impl.cpp:51-52`), quoted per render.

**Measurement**: max |P − C| for each (scene, build, reference), 7 scenes × 3 builds × 2 references; "bit for bit"
means 0. Each value is rendered twice, and both renders must agree bit for bit (determinism); if not, stop.

**Decision, stated in advance:**
- If H2 holds, golden references switch to the SSE4.2 kernel (deterministic on any x86-64 host). The SVM evaluation
  moves to its own translation unit compiled with `CYCLES_MATH_FLAGS` (a card), so the smallpaint path keeps
  `-ffp-contract=off`. If H4 fails at the same time, only the references change.
- If H2 fails, steep scenes get per-scene bands from `measure_levers.py` on SSE4.2-kernel references (B9's domain
  ruling).

**Scripts**: `build_variants.sh` (or `.py`), `render_matrix.py`, `analyse.py`. Outputs: `results.json`; renders go
under `out/` (git-ignored).

## Results

Run on 2026-11-05, Blender 5.2.2 LTS (hash d13f752e3b9c), this host (AMD Ryzen AI Max+ 395), GCC 16 for Painterly.
All numbers are in `results.json` (written by `analyse.py`); 1 band unit = BAND = 2^-30 = 9.313225746154785e-10.

**Run commit.** `v1x` at 2904f6b did not yet hold V1X-N13 and V1X-N14, so the branch merged `haiku/v1x-n13`
(302cb0c) and `haiku/v1x-n14` (8c9006f) first (merge 35288f8; conflicts in `node_table.py`, the guard test and
`golden_scenes.py` resolved by keeping both sides' rows). Every build is that merge plus `build-<name>.patch`.

**Builds** (`build_variants.sh`). The flags of `path_trace.cpp`, the translation unit that header-includes the SVM,
as `build.ninja` records them:
- P0: `-ffp-contract=off -fno-fast-math … -msse … -msse4.2` (empty patch).
- P1: `-fno-trapping-math -fno-math-errno -fno-signed-zeros -ffp-contract=on -freciprocal-math -fno-signaling-nans
  -fno-rounding-math -mfpmath=sse … -msse … -msse4.2`.
- P2: P1's plus `-mavx -mavx2 -mfma -mlzcnt -mbmi -mbmi2 -mf16c`, and `-D__KERNEL_SSE__=` … `-D__KERNEL_AVX2__=`
  (all seven of `kernel_avx2.cpp:16-22`).

The three `_painterly.abi3.so` differ (sha256 f2da5a23…, 76bba7f1…, b03b56dc…; `out/P*/sha256.txt`). Each zip was
installed into its own new profile `out/<build>/profile`.

**Kernels.** Every Cycles render logged its kernel twice; per process (39 scenes): `C_avx2` r1 and r2: `Using AVX2
CPU kernels.` × 78; `C_sse42` r1 and r2: `Using default CPU kernels.` × 78 (`default` is the SSE4.2 kernel's uarch
name, `device/cpu/kernel_function.h:54-65`).

**Determinism.** Repetition 2 equals repetition 1 bit for bit for every scene of all five runs (2 references, 3
builds). **Controls**: White Noise and Math ADD on the constant input give max |P − C| = 0 in all six combinations.

**Pre-registered scenes**, max |P − C| (0 means bit for bit):

| scene | C_avx2 vs C_sse42 | P0 vs C_avx2 | P0 vs C_sse42 | P1 vs C_avx2 | P1 vs C_sse42 | P2 vs C_avx2 | P2 vs C_sse42 |
|---|---|---|---|---|---|---|---|
| Noise | 8.789e-9 (9.44) | 8.789e-9 (9.44) | 0 | 8.789e-9 (9.44) | 0 | 0 | 8.789e-9 (9.44) |
| Magic | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Wave (bands) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Wave (rings) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Voronoi | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| White Noise (control) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Math ADD (control) | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

(band units in brackets.) Cycles' largest radiance on these scenes is 0.4888 (Wave rings), inside the domain.
- **H1 supported**: the kernels differ on Noise (9.44 band units).
- **H2 supported**: P1 = C_sse42 on all five.
- **H3 supported**: P2 = C_avx2 on all five.
- **H4 refuted**: P0 = C_sse42 on all five; reciprocal-math changes none of them. P0 and P1 render bit-identical
  images on every scene except `wave_bands` and `wave_rings` (Generated-driven, below).

**Exploratory: Generated-driven gap scenes** (band units; full values in `results.json`):

| scene | C_avx2 vs C_sse42 | P0/avx2 | P0/sse42 | P1/avx2 | P1/sse42 | P2/avx2 | P2/sse42 |
|---|---|---|---|---|---|---|---|
| noise | 27.88 | 27.88 | 3.125 | 27.88 | 3.125 | 2.812 | 27.88 |
| noise_1d | 0.5 | 1.5 | 2.0 | 1.5 | 2.0 | 1.375 | 1.5 |
| noise_ridged_multifractal | 27.38 | 27.38 | 5.844 | 27.38 | 5.844 | 3.688 | 27.38 |
| noise_unnormalized | 1.555 | 9.125 | 9.844 | 9.125 | 9.844 | 9.125 | 9.531 |
| noise_small_scale | 12.0 | 16.12 | 12.12 | 16.12 | 12.12 | 12.12 | 23.12 |
| voronoi_distance_scaled | 0 | 1.312 | 1.312 | 1.312 | 1.312 | 1.312 | 1.312 |
| magic | 0 | 26.06 | 26.06 | 26.06 | 26.06 | 26.06 | 26.06 |
| wave_bands | 0 | 4.125 | 4.125 | 4.125 | 4.125 | 4.125 | 4.125 |
| wave_rings | 0 | 2.125 | 2.125 | 2.125 | 2.125 | 2.125 | 2.125 |

On these scenes no build matches either kernel: Magic and Wave are identical in both kernels and the same 26.06,
4.125 and 2.125 band units in all six combinations, although their constant-input scenes are bit for bit. The
remaining difference therefore comes from the node's input (Generated), not from its evaluation.

**Exploratory: every `GOLDEN_SCENES` entry, P0 against C_sse42** (the committed goldens of `make blender-it`).
Every scene with a committed golden test still meets the rule: texcoord_generated 0.875, value 0.1875, color
0.4375, math 0.25, vector_math 0.625, color_ramp 0.5, rgb_curves 0.375, texture_coordinate 0.4375, mapping 0.375,
image textures 0, mix_shader 0.3125, add_shader 0.75, white noise (both) 0, Voronoi's committed five 0, checker 0,
brick 0, and gradient 1.0 (against C_avx2: 0.75; 1.0 is exactly BAND, which the rule's `<=` admits). Every
non-Noise golden scene gives the same number against both references except gradient and voronoi_smooth_f1 (0.5
against C_avx2, 0 against C_sse42). Cycles' largest radiance exceeds DOMAIN_MAX only on texcoord_generated
(0.99218756, B9's scene at Strength 1, as before this experiment).

**Deviations.**
1. Run commit: the merge above, because V1X-N13 and V1X-N14 had not landed on `v1x` (the Method assumed they had).
2. Builds ran in throwaway build directories of this experiment's own worktree (`build/exp016-<name>`, given to
   the wrapper as `BUILD_DIR` and to scikit-build-core as `SKBUILD_BUILD_DIR`, removed before each build), with
   the patch applied and reverted around each build, not in throwaway worktrees. `build.ninja` above shows that
   each build compiled with its own flags.
3. P2's `__KERNEL_*__` defines are empty (`-DX=`), as `kernel_avx2.cpp` defines them, so `util/optimization.h`'s
   own `#define`s are identical redefinitions.
4. Cycles fixes its CPU kernels once per process at the first CPU device (`device/device.cpp:515-520`), which the
   add-on creates before it syncs the debug flags (`blender/addon/__init__.py:61-71`), and it syncs them only with
   the Cycles-debug and developer-UI preferences on (`blender/addon/engine.py:126-130`). `render_matrix.py`
   therefore sets those preferences and `debug_use_cpu_avx2`, and calls `_cycles.debug_flags_update` before the
   first render of each process; the log lines above show that the kernel switched.
5. Each scene was built once and saved (`out/scenes/*.blend`); both engines rendered that same file. B9's
   `render_golden.py` renders Cycles on the in-memory scene before its save and reopen.
6. The constant input's Generated × 0 is Vector Math SCALE by 0. The Math ADD control reads the constant's x
   through Vector Math DOT_PRODUCT with (1, 0, 0) and adds 0.25, so no implicit vector-to-float conversion (an
   average, a division by 3) enters the control.
7. Two host resets (about 07:31 and 10:15) killed earlier attempts. Renders from before the second reset were
   deleted and the whole matrix was rendered again; the three builds (made between the resets) were
   reused after their zips and modules matched their recorded sha256, and each was reinstalled into a new
   profile.

## Conclusion

The kernel matters (H1): Blender's AVX2 and SSE4.2 kernels differ on the constant-input Noise scene by 9.44 band
units, and on Generated-driven Noise by up to 27.88. Cycles' math flags reproduce each kernel bit for bit on the
five constant-input scenes (H2, H3). Today's build already equals the SSE4.2 kernel on them (H4 refuted), so
`-freciprocal-math` and `-ffp-contract=on` without FMA change none of them. On constant inputs, the AVX2 kernel
(FMA, and `noise.h`'s `__KERNEL_AVX2__` paths) is the whole difference between Painterly and the references
rendered so far.

By the decision stated in advance (H2 holds, H4 fails): only the references change. Golden references switch to
the SSE4.2 kernel (`debug_use_cpu_avx2 = False`), and no separate SVM translation unit is needed. Under that
switch every committed golden still meets the rule (gradient at exactly 1.0 band unit).

What the decision does not settle (exploratory, no claim): the Generated-driven steep scenes still miss the band
against every build and both kernels: Magic 26.06, Wave 4.125 and 2.125, and Noise 2.0 to 12.1 (P0 against
C_sse42). Their constant-input scenes are bit for bit, so the remaining difference is how the two engines compute
Generated, which a steep node amplifies; texcoord_generated's own 0.875 band units are that difference before
amplification.
