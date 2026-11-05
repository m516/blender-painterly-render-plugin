# Experiment 016: does compiler math explain the vendored SVM's differences from Blender's Cycles? (EXP-016)

Status: pre-registered. Background, Hypothesis and Method are committed before any render of this experiment. The
results go in a later commit.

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

Pending.

## Conclusion

Pending.
