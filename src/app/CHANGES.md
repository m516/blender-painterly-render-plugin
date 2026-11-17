# smallpaint_oracle: changes relative to the original

Base: `third_party/smallpaint/smallpaint_painterly/smallpaint_painterly.cpp` (306 lines, CRLF). Line numbers below are
the original's. "new" means code with no original line. `trace()`, `Vec`, `Ray`, `Obj`, `Plane`, `hemisphere()` and the
glass and mirror branches are unchanged except where listed.

1. **Line endings.** CRLF converted to LF for the whole file (original lines 1-306). Original tabs kept.
2. **Header.** Original lines 1-8 (MIT header comment) unchanged. New line after them:
   `// Modified by the Painterly project: headless reference oracle (see src/app/CHANGES.md).`
3. **Includes.** Removed `#include <ctime>` (line 14, `time()` is no longer used) and `#include "../src_gui/main.h"`
   (line 18, GUI). Added the standard headers `<algorithm> <atomic> <cerrno> <chrono> <cmath> <cstdint> <filesystem>
   <thread>` and `"smallpaint_oracle_hash.h"`. New `// clang-format off` before the includes; it is closed at the end of
   the file (the whole file is excluded from clang-format so that the original formatting is kept).
4. **Random seed and RND macros removed.** Original lines 22-31: `unsigned int seed = time(NULL);`, `RND` and `RND2`
   (`rand_r` on Linux, `rand` on Windows). Jitter uses the stateless RNG instead (item 14). `srand(time(NULL))` in
   `render()` (line 242) is removed too (item 13).
5. **Kept.** `PI`, `MIN`, `MAX`, `width`/`height`, `inf`, `eps`, `using namespace std`, `pl` (original lines 33-41).
6. **Knob globals.** New after line 41: `GhostPolicy`, `U2Mode`, `SceneKind`, `ChainKind` enums; `g_halton_exact`,
   `g_ghost`, `g_alpha`, `g_u2`, `g_continue_after_emitter`, `g_scene`, `g_jitter` (default `DEFAULT_JITTER`, which is
   `1.0 / 700.0`, the original `RND / 700` of lines 291-292; item 23); `PathContext` and `thread_local g_path` (item 4
   of the card). All are set once in `main` before any thread starts.
7. **Vec, Ray, Obj, Plane** (original lines 43-92). Unchanged.
8. **Sphere::intersect** (lines 100-109). The original body (lines 101-108) is now the branch taken for `--ghost all`
   and for `--ghost lights` on emitters (`emission > 0`). Otherwise the new `intersect_exact()` runs: the SPEC §5 exact
   quadratic, with eps tests on the undivided roots and division by `2a`. The new `intersect_exact()` has no original
   line.
9. **Sphere::normal** (lines 111-113). GUI formula `(p0 - c).norm()` unchanged. With `--scene standalone` it returns
   `(P - c) / r` (standalone source lines 107-111).
10. **Scene::index_of** (new, after line 144). Scene-list index of an object, used for `object_id.npy` (SPEC §9).
11. **Halton** (lines 147-169).
    - New `halton_vdc2()` before line 147: SPEC §2 `vdc(K) = bitrev23(K mod 2^23) * 2^-23`, bit-reversal loop.
    - New members `int base_` and `uint64_t index` (the K counter). `number(i, base)` sets `index = i`, `next()` does
      `index++`.
    - Exact branch (`g_halton_exact` and base 2) in `number()`, after original line 152, and in `next()`, after
      `index++` and before original line 160. Incremental mode runs the original lines 150-167 unchanged.
12. **camcr** (lines 171-179). `tan(fovx)` (line 176) becomes `tan((double)fovx)`, and `tan(fovy)` (line 177) becomes
    `tan((double)fovy)`. The shipped GCC 5.4 binary evaluated tan in double. Current libstdc++ resolves `tan(float)` to
    the float overload, which folds to exactly 1.0f for pi/4 (SPEC §7).
13. **trace** (lines 189-239).
    - New `--continue-after-emitter no` return after the emission line 200. The return fires when `emission > 0`.
    - Line 205, `ray.d = (N + hemisphere(hal.get(), hal2.get()));`, becomes:
      - `u2` selection: `hal2.get()` for `same` and `base3`; `rng_unit(seed, PURPOSE_U2, depth, row, col, pass)` for
        `independent`. `hal.next()` and `hal2.next()` (lines 203-204) are unchanged.
      - The same line with `hemisphere(hal.get(), u2)`.
      - New line `ray.d = ray.d * pow(ray.d.length(), -g_alpha);` (`--alpha`; exact no-op at 0). It is skipped when
        `ray.d` is the zero vector (item 22).
    - The remaining lines (depth limit 190, intersection 192-200, diffuse gain 209-211, mirror 214-220, glass 222-238)
      are unchanged.
14. **render()** (lines 240-305) is replaced by the functions below. Its statements map as follows:
    - Lines 243-262, scene construction: `build_scene()`. GUI values unchanged. The right sphere (line 253, GUI
      r 0.5 and c (2.05, 2.0, -3.7)) and the light radius (line 262, GUI r 0.5) differ from standalone (source lines 224,
      234: r 0.45 at (2.05, 0.8, -3.7), and r = eps for the light). Both are selected by `--scene`.
    - Lines 264-265, `params["refr_index"]` and `params["spp"]`: kept, in `oracle_main()`.
    - Lines 267-268, `width`/`height`: set in `oracle_main()` from `--size`.
    - Lines 270-273, `pix` allocation: replaced by `Film` (see item 16).
    - Lines 275-278, `hal`/`hal2` creation: replaced by the chain drivers `run_chain()`.
    - Line 280, `running`, and line 298, `smallpaint::isRunning`: removed (GUI).
    - Line 283, `#pragma omp parallel for`: replaced by `run_units()` (`std::thread` workers, `--threads`).
    - Lines 289-293, the camera: the jitter `cam.x = cam.x + RND / 700` (lines 291-292) becomes
      `cam.x + rng_signed(seed, PURPOSE_JITTER_X, 0, row, col, pass) * g_jitter`, and y likewise with `PURPOSE_JITTER_Y`.
    - Line 294, `trace(...)`: called from `take_sample()`, after `g_path` is set.
    - Lines 295-297, `pix[j][i] += c`: `film.sum` at `[row][col] = [i][j]` (item 15). The sum is taken per pass in
      increasing pass order.
    - film: standalone accumulates `pix += c·(1/spp)` and writes `min((int)pix,255)`; for power-of-two passes (default 8)
      this equals the GUI mapping bit for bit (SPEC §9).
    - Lines 302-303, `imageOutput`: removed (GUI). The outputs are written by the functions in item 17.
15. **Image index order.** `pix[j][i]` (original lines 295-297) is stored as `[row][col] = [i][j]` in `film.sum`, `film.k_consumed`
    and `film.object_id`, with `row = i` and `col = j` (`camcr(i, j)` gives `row = i`, as in the original).
16. **Film** (new). `sum` (float64, three per pixel), `k_consumed` (uint64, the `hal.index` deltas over all passes) and
    `object_id` (int32, from the unjittered primary ray, `compute_object_ids()`).
17. **Outputs** (new). `write_npy()` (NumPy v1.0, header padded to 64 bytes), `write_ppm()` (`min((int)sum / passes, 255)`,
    SPEC §7), `write_meta()` (`meta.json`, `oracle_version` "1"; "2" since T3.25, item 23).
18. **Chains** (new, `take_sample()`, `run_chain()`; SPEC §3). `image`, `row`, `lane:L`, `omp-restart:T`, `pixel-major`
    and `pixel-major-omp:T`. Each unit is one chain. Units run on `--threads` workers with `run_units()`, and each worker
    has its own copy of `params`.
19. **CLI and main** (new). `oracle_main()` parses the options and rejects unknown flags with status 2 and usage text.
    Scene defaults (SPEC §9): gui 400 / 50 / 1.5 with `--chain image`; standalone 900 / 8 / 1.9 with `--chain pixel-major`.
    Each applies unless given. `--out DIR` is required. `int main()` (global scope) calls `oracle_main()`.
20. **Thread-safety.** `trace()` uses `params["refr_index"]`, and `unordered_map::operator[]` is not safe to share. Each
    worker copies `params` (item 18). The knobs in item 6 are read-only once the workers start.
21. **Knobs added by T3.4.** Each default is the literal it replaces, so default output is unchanged. Since T3.25 each
    default is a named constant (item 23). `sum.npy` for `--size 64 --passes 2 --seed 7` is byte-identical to the build
    before T3.4, and `test_new_knobs_default_identity` checks that explicit defaults reproduce omitted defaults.
    - `--diffuse-gain X` (double, default `0.1`, `smallpaint_painterly.cpp:209-211`). Global `g_diffuse_gain` replaces the
      `*0.1` in the three diffuse lines of `trace()` (item 13). The expression keeps its shape,
      `cost*(tmp.x*cl.x)*g_diffuse_gain`.
    - `--emission-gain X` (double, default `2`, `smallpaint_painterly.cpp:200`). Global `g_emission_gain` replaces the `* 2`
      on the emission line of `trace()`.
    - `--max-depth N` (int, default `20`, `N >= 1`, `smallpaint_painterly.cpp:190`). Global `g_max_depth` replaces
      `depth >= 20` at the top of `trace()`. N = 0 would return before any intersection, so it is rejected.
    - `--ray-epsilon X` (double, default `1e-4`, `X > 0`, `smallpaint_painterly.cpp:39`). The global `eps` is no longer
      `const`. Every use of `eps` now reads the flag: the plane test, both sphere branches (item 8), `Scene::intersect`
      (`painterly.cpp:138`, SPEC §5), and the standalone light radius. X <= 0 removes the offset that keeps a ray from
      re-hitting its origin surface, so it is rejected.
      - **Coupling.** Under `--scene standalone`, `--ray-epsilon` also sets the light radius `add(new Sphere(eps, ...))` in
        `build_scene()` (item 14). smallpaint uses the same `eps` for the light radius, so the flag moves the scene
        geometry too. The core's `ray_epsilon` socket (SPEC §6, parametric along d) does not change the scene. The two
        therefore agree on the ray tests only.
    - `oracle_main()` sets `eps`, `g_diffuse_gain`, `g_emission_gain` and `g_max_depth` before `build_scene()` and before any
      worker thread starts. They are read-only afterwards, like the knobs in item 6.
    - Values parse with `parse_double_arg()` (`strtod`, correctly rounded, finite values only) or `parse_int_arg()`. Any double
      printed with `%.17g` parses back to itself, so a float32 socket value such as `0.1` (0.100000001490116119...) passed as
      text reproduces the same double.
    - Until T3.25, `meta.json` did not record the new knobs, so its fields were the same as before T3.4. Since T3.25 it
      records them (item 23).
22. **Zero-length diffuse direction (T3.19, SPEC §4).** The `--alpha` line of item 13 runs only when `ray.d` is not the
    zero vector:
    `if (ray.d.x != 0 || ray.d.y != 0 || ray.d.z != 0) ray.d = ray.d * pow(ray.d.length(), -g_alpha);`
    - Cause. With `--halton exact`, the draw at K ≡ 0 mod 2^23 is `halton_vdc2(K) = 0` (SPEC §2), so u1 = u2 = 0 and
      `hemisphere(0, 0)` is (1, 0, 0). On the bottom plane, whose normal is (-1, 0, 0) (SPEC §9), `N + hemisphere(...)`
      is then (0, 0, 0). For alpha > 0, `pow(0, -alpha)` is inf, so the line computed 0 * inf = NaN in all three
      channels of the pixel. Example: `--size 64 --passes 129 --seed 7 --chain image --halton exact --alpha 0.5` held
      NaN at pixel (row 12, col 11), from the draw K = 2^23 in pass 128 at depth 9.
    - Now d stays (0, 0, 0), the cost `ray.d.dot(N)` is 0, the bounce adds nothing, and the path continues as for
      alpha = 0. The rule itself draws nothing. Before T3.19 the NaN direction missed every object and ended the path;
      now the path continues, so an alpha > 0 `--halton exact` render can consume more draws after a zero draw whose
      hit point lies inside a sphere (the left and right spheres reach x = 2.55, through the bottom plane at x = 2.5).
      In the example above it does not: `k_consumed.npy` is unchanged.
    - Default output is unchanged. For alpha = 0, `pow(0, -0) = 1` already left d unchanged, and `--halton incremental`
      never draws exactly 0 (SPEC §4). `sum.npy` and `k_consumed.npy` for `--size 64 --passes 2 --seed 7` are
      byte-identical to the build before T3.19.
23. **Knob defaults and a self-describing `meta.json` (T3.25, TQ.1 F22).**
    - One source per default. New constants between the original lines 38 (`inf`) and 39 (`eps`), each citing its
      original line: `DEFAULT_RAY_EPSILON = 1e-4` (line 39), `SMALLPAINT_JITTER_DIVISOR = 700` and
      `DEFAULT_JITTER = 1.0 / SMALLPAINT_JITTER_DIVISOR` (lines 291-292, `RND / 700`), `DEFAULT_DIFFUSE_GAIN = 0.1`
      (lines 209-211), `DEFAULT_EMISSION_GAIN = 2` (line 200) and `DEFAULT_MAX_DEPTH = 20` (line 190). The globals
      `eps`, `g_jitter`, `g_diffuse_gain`, `g_emission_gain` and `g_max_depth` (items 5, 6 and 21), the `Options`
      members and the usage text take their defaults from them. Each value is the literal it replaces.
    - Usage text. `usage_text` is now the printf format `usage_format`, and `usage_error()` prints it with the five
      defaults (`%g`, and `%d` for the depth). The printed text is unchanged except the `--ray-epsilon` default, which
      reads `0.0001` instead of `1e-4`.
    - `meta.json` version 2. `oracle_version` is the new constant `ORACLE_VERSION`, `"2"`. Four keys follow `jitter`:
      `diffuse_gain`, `emission_gain` and `ray_epsilon` (`%.17g`, like `jitter`) and `max_depth` (`%d`). Version "1"
      files, written before T3.25, lack them. `ORACLE_VERSION` in `analysis/painterly_analysis/experiment.py` is the
      same value. The experiments' render-cache key does not hash it, so renders cached with an older oracle binary
      stay valid for that binary.
    - Default output is unchanged. `sum.npy`, `k_consumed.npy`, `object_id.npy` and `image.ppm` for
      `--size 64 --passes 2 --seed 7` are byte-identical to the build before T3.25.
24. **omp-dynamic:T and --dyn-cost (experiment 025).** The original's pass loop is `#pragma omp parallel for
    schedule(dynamic) firstprivate(hal,hal2)` over the rows of each pass (`smallpaint_painterly.cpp:283-284`). The new
    chain `omp-dynamic:T` (`ChainKind::omp_dynamic`, `run_chain()`) emulates it with T virtual threads. Each pass,
    every thread starts at K = 0 with clock 0. Rows 0..T-1 go to threads 0..T-1 at time 0. Each later row goes to the
    thread whose current row finishes first (ties: lowest id) and starts at that time. The row's cost is set by
    `--dyn-cost`: `vertices` (default) counts the ray segments the row's paths trace, the camera ray included, through
    the thread-local `g_traced_segments` counter that `trace()` increments past the depth limit; `k` is the row's
    `hal.index` delta. The schedule is simulated in row order inside one unit, so the output is deterministic for a
    seed and does not depend on `--threads`. The chain is a model of the original's schedule, not a measurement of it.
    `meta.json` records `dyn_cost` only for this chain. The other chains are unchanged: `sum.npy`, `k_consumed.npy` and
    `image.ppm` for `image` and `omp-restart:8` at 64 passes, seed 0, are byte-identical to the build before this item.
25. **--dyn-noise (experiment 026).** An option of the omp-dynamic chain only, default `0`, which is 024-025's behaviour.
    `--dyn-noise E` (E >= 0) multiplies each row's cost by `1 + E*u`, rounded to an integer, where
    `u = rng_unit(seed, PURPOSE_GUI_TIMING, 0, row, 0, pass)` in [0, 1). `PURPOSE_GUI_TIMING` = 6 (SPEC §2; it was 5 when added, to
    `smallpaint_oracle_hash.h` (the other purposes are unchanged). `--dyn-noise uniform` gives each row after the first
    T a thread t = floor(T * u) from the same hash, and that thread's K continues. The schedule and the image are
    deterministic for a seed. `meta.json` records `dyn_noise` for this chain. The default is unchanged: `sum.npy`,
    `k_consumed.npy` and `image.ppm` for `omp-dynamic:8` (vertices) and `image` at 64 passes, seed 0, are byte-identical
    to the build before this item.
