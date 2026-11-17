# R2 — Render performance: benchmark, per-hit costs, and the optimisations measured against it

Research note for TQ.7's CORE-5 (the whole `ShaderData{}` zeroing per node-material hit, docs/audits/TQ.7.md) and for
render speed in general, because the interactive viewport makes it user-visible. Branch `burst/v1x-core5`.

## The benchmark

`src/test/bench_render.cpp` builds `painterly_bench`, a standalone executable. It is not a test: no doctest, no ctest
entry, and `EXCLUDE_FROM_ALL` in `src/test/CMakeLists.txt`, so `make build`, `make test` and `make check` do not build
or run it. Run it with `make bench`, and pass options through `BENCH_ARGS`:

    make bench BENCH_ARGS="--mode render --scene nodes --reps 7"
    make bench BENCH_ARGS="--mode profile --scene cornell"

Options: `--mode render|profile`, `--scene smallpaint|nodes|cornell` (default: all three), `--size N` (default 128),
`--passes N` (default 8), `--threads N` (default 1; 0 = all cores), `--reps N` (default 7).

The three scenes are built in code; no `.blend` is read (the user's `tests/*.blend` are never used).

- `smallpaint`: SPEC §9's reference scene with its constant lobe materials and reference knobs (spiral frame, depth 20,
  diffuse gain 0.1, emission gain 2, ray epsilon 1e-4), built by `build_smallpaint`.
- `nodes`: the same geometry, with the six planes as UV-mapped quad meshes and every material a node graph. Walls are an
  Image Texture into a Principled BSDF's Base Color, with an Image Texture into a Math (multiply) node into Roughness;
  the metal and glass spheres and a blue sphere are Principled BSDFs; the light is an Emission node.
- `cornell`: a Cornell box in the style of the user's scene (millimetre coordinates, open front, two rotated boxes, a
  quad emitter of strength 100 under the ceiling, a 45 mm perspective camera, black world). Every material is a Diffuse
  BSDF or Emission node graph, as the add-on exports a Blender material.

Modes:

- `render` times `PainterlyDeviceScene::device_update` and `PainterlyPathTrace::render_passes` (the work `Session.start`
  does), `--reps` times, on a fresh device scene each time. It prints every run, the median, min, max and spread
  (`(max - min) / median`), the process CPU time per run, and an FNV-1a hash of the combined film and the K counts. Every
  rep must produce the same hash (the run exits 1 otherwise), and the hash lets two builds be compared bit for bit.
- `profile` runs one thread. A copy of `painterly_trace_pixel`'s walk times each phase (camera ray, intersection, normal
  and material lookup, hit material, lobe selection, bounces, backward evaluation) between two `rdtsc` reads; the walk
  is checked against `painterly_trace_pixel` bit for bit on every pixel, and the node-material hits it records are then
  re-run with each step of `painterly_hit_material` timed apart: the ShaderData zeroing (whole, and before the closure
  array only), the setup, `svm_eval_nodes` and the collect. The timer overhead per region is printed (10 to 30 ns).

The reported numbers use the defaults unless stated: 128 by 128 pixels, 8 passes, one thread.

## Measurement conditions

The host is shared: while these runs were taken the load average was 63 to 75 on 32 cores, and other sessions' builds and
renders ran alongside. Wall-clock times therefore spread widely (a 7-run spread of 30 to 80 percent). The process CPU
time spreads less (about 12 to 20 percent) but is also inflated by contention, and at `--threads 1` it is about half the
wall time, which is the same contention. Read the **relative** costs (the profile shares, and the zeroing against the
setup) as the stable result, and the absolute times as upper bounds. Repeat any timing on a quiet host before a
decision that depends on a few percent.

## Baseline (base commit 2904f6b, before any change in this note)

Render, 7 runs each, 128 px, 8 passes, one thread (`make bench` on the base tree, 2026-11-16):

| scene | wall median (min, max; spread) | CPU median (min, max) | hash (film + K) |
|---|---|---|---|
| smallpaint | 0.6264 s (0.3424, 0.7486; 64.8%) | 0.2998 s (0.2756, 0.3117) | 6f1b4286a5a2501e |
| nodes | 2.7510 s (1.5908, 3.7657; 79.1%) | 1.5981 s (1.5309, 1.8731) | 20badef65ed83d32 |
| cornell | 0.3962 s (0.3334, 0.4517; 29.8%) | 0.1799 s (0.1730, 0.2198) | e5afad9cba98d593 |

`device_update` is 0.02 ms (smallpaint), 0.27 ms (nodes) and 0.18 ms (cornell): it is not a cost at this size.

Profile, one thread, 128 px, 8 passes (131072 paths; the walk equals `painterly_trace_pixel` on every pixel):

| phase | smallpaint ns/path (share) | nodes ns/path (share) | cornell ns/path (share) |
|---|---|---|---|
| camera ray | 53 (0.9%) | 30 (0.2%) | 28 (1.5%) |
| intersect (Embree + analytic) | 1936 (31.2%) | 4931 (27.9%) | 688 (36.1%) |
| normal + material lookup | 338 (5.4%) | 249 (1.4%) | 34 (1.8%) |
| hit material (constant / node) | 311 (5.0%) | 9127 (51.6%) | 526 (27.6%) |
| select lobe | 319 (5.1%) | 482 (2.7%) | 26 (1.3%) |
| diffuse bounce (sampling, K) | 1595 (25.7%) | 1226 (6.9%) | 177 (9.3%) |
| mirror / glass / transparent bounce | 51 (0.8%) | 51 (0.3%) | 0 (not in the box) |
| backward evaluation | 64 (1.0%) | 89 (0.5%) | 14 (0.8%) |
| total per path | 6206 | 17703 | 1904 |
| hits per path | 18.57 | 18.64 | 2.42 |

Per-call cost of the node-material hit, from `profile` (ns per call; the steps are timed on the recorded hits in a
separate pass, so they do not sum exactly to the phase line):

| step | nodes (1.63 closures/hit) | cornell (0.99 closures/hit) |
|---|---|---|
| zeroing, whole (`*sd = ShaderData{}`) | 162.1 | 159.6 |
| zeroing, fields before `closure[]` only (336 of 6480 bytes) | 15.6 | 10.9 |
| `painterly_svm_shader_setup` | 14.4 | 12.5 |
| `svm_eval_nodes` | 208.0 | 25.7 |
| `painterly_svm_collect` | 15.0 | 10.8 |
| hit material, node (phase line, for comparison) | 489.5 | 217.0 |

What this says, before any change:

1. **CORE-5 is the largest single per-hit cost of a Cornell-style scene.** The whole zeroing is about 160 ns per node
   hit. In the cornell profile that is 74 percent of the node-hit phase (217 ns) and about 20 percent of the whole path
   (2.42 hits per path, about 390 ns per path of 1904). In `nodes` it is about 17 percent of the path (162 ns times 18.64
   hits). The zeroing of the fields before the closure array costs 11 to 16 ns, so clearing only those fields saves
   about 145 ns per node hit.
2. **In `nodes`, the SVM evaluation is the second cost** (208 ns per hit, 1.63 closures per hit; Image Texture, Math and
   Principled). It is the vendored Cycles SVM and is not changed in this note.
3. **The bounce sampler is a visible cost in `smallpaint`** (98 ns per diffuse bounce call, about 26 percent of the
   path). The bit-reversal in `painterly_bitrev23` is one of its parts and is measured by a separate change below.
4. **The intersection dominates `cornell` and `smallpaint`** (28 to 36 percent). Embree is not changed in this note.

## Optimisations

Each optimisation is its own commit, measured against the commit before it with the same benchmark, and is committed only
if the film hash and the K counts are unchanged on every scene (bit-identical), and the suite passes. Sections below are
added as each lands.

### 1. CORE-5: clear only the fields before `closure[]` (`painterly_svm_shader_data_clear`)

`painterly_hit_material` (hit_material.h) and `painterly_svm_background_setup` (background_shader.h) no longer write
`*sd = ShaderData{}`, which zeroes 6480 bytes. They call `painterly_svm_shader_data_clear` (shader_data.h), which zeroes
the 336 bytes before `closure[]` and leaves the closure array alone. The SVM writes each closure before it reads it
(closure_alloc, kernel/closure/alloc.h:22-26; the loop over existing closures stops at `num_closure`), and upstream's CPU
ShaderData is never cleared either (kernel/geom/shader_data.h:47-134). `test_svm_path.cpp` ("a poisoned closure array
changes no lobe") evaluates every reference graph on a ShaderData poisoned with 0xff and 0x5a bytes and checks the lobes
against a fresh ShaderData. `test_svm_world.cpp` checks the world shader on a 0xff-poisoned ShaderData.

Measured against the base commit (2f04823's parent, 2904f6b's kernel) with one binary per tree, interleaved, 15 rounds,
one render each per round (`--mode render --reps 1`). The load average fell from about 30 to 7 during the runs:

| scene | base median (min) | CORE-5 median (min) | median change | film + K hash, base and CORE-5 |
|---|---|---|---|---|
| smallpaint | 0.2077 s (0.1740) | 0.2248 s (0.1637) | none expected (no node hits); the difference is noise | 6f1b4286a5a2501e, equal in all 30 runs |
| nodes | 1.0655 s (0.9048) | 0.9807 s (0.6837) | -8% median, -24% min | 20badef65ed83d32, equal in all 30 runs |
| cornell | 0.1263 s (0.1054) | 0.0831 s (0.0729) | -34% median, -31% min | e5afad9cba98d593, equal in all 30 runs |

The spread of each series is 90 to 160 percent of its median, so these are the direction and rough size, not a precise
figure. The per-hit profile (zeroing about 160 ns per node hit, reduced to about 11 to 16 ns) predicts a larger gain in
`nodes` than the wall-clock median shows; the difference is within this noise.

Verification of this commit: see the commit message.

### 2. Diffuse bounce: skip the normalization blend when alpha = 0 (`painterly_diffuse_bounce`)

With the default `alpha` = 0 the blend d <- d * pow(|d|, -alpha) is d * 1, which is d bit for bit (pow(x, -0) = 1 for
every x, C11 F.10.4.4; x * 1 = x for every double). The change skips the `pow` and `len` for alpha = 0
(bounce.h, `p.alpha != 0.0`). The zero-length branch is unchanged for alpha > 0.

Measured against section 1's tree (b841afc), 15 interleaved rounds, one render each per round, the load average 31 to 18:

| scene | before median (min) | after median (min) | median change | hash |
|---|---|---|---|---|
| smallpaint | 0.4074 s (0.2765) | 0.3764 s (0.2425) | -8% median, -12% min | 6f1b4286a5a2501e, equal in all 30 runs |
| nodes | 1.5168 s (1.2854) | 1.5467 s (1.2189) | +2% median, -5% min (noise) | 20badef65ed83d32, equal in all 30 runs |
| cornell | 0.1529 s (0.1195) | 0.2221 s (0.1182) | +45% median, -1% min (noise) | e5afad9cba98d593, equal in all 30 runs |

The smallpaint gain is consistent with the profile: about 16 diffuse bounces per path at roughly 30 ns each is about 8
percent of its 6206 ns per path. The cornell median is dominated by contention (its min is unchanged, and the
profile predicts about 4 percent); the change is not shown to help cornell. Spreads are 52 to 96 percent.

### 3. Bit reversal in five steps (`painterly_bitrev23`, sampler.h)

The 23-step bit loop is replaced by the divide-and-conquer reversal of all 32 bits (swap adjacent bits, pairs, nibbles,
bytes, half-words), followed by a shift by 32 - 23 = 9. It returns the same integer for every input (the bits above 23
are dropped by the shift, as before). `test_sampler.cpp` checks `painterly_vdc` against smallpaint's Halton::next() for
every K in [1, 2^23) (per the commit's comment), so the vdc value is checked, not only the sample.

Measured against section 2's tree (dd2d7fd), 15 interleaved rounds, one render each per round, load average 25 to 27:

| scene | before median (min) | after median (min) | median change | hash |
|---|---|---|---|---|
| smallpaint | 0.1851 s (0.1639) | 0.1666 s (0.1455) | -10% median, -11% min | 6f1b4286a5a2501e, equal in all 30 runs |
| nodes | 0.7627 s (0.6805) | 0.7440 s (0.6525) | -2% median, -4% min | 20badef65ed83d32, equal in all 30 runs |
| cornell | 0.0797 s (0.0691) | 0.0739 s (0.0645) | -7% median, -7% min | e5afad9cba98d593, equal in all 30 runs |

Spreads are 26 to 58 percent. The gain is small in absolute terms (about 20 ns per call, one call per bounce and per
pixel sample), and the nodes and cornell changes are within the spread.

Figures in this note come from one shared machine; they are indicative, and the film hashes are the exact result.
