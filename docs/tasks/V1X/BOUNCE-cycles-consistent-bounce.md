# V1X-BOUNCE: the Cycles-consistent diffuse bounce (knob `bounce`)

Approved by Opus on 2026-11-04 (Micah approved the option; experiment 015 chose the design).

## Goal

Add the integrator socket `bounce` (`smallpaint`, the default, or `cycles`) and implement SPEC §4's "Cycles-consistent
bounce" exactly as written there. `bounce = smallpaint` must stay bit-identical: every existing parity test (oracle,
T5.4, golden) passes unchanged.

## Read first

- `docs/spec.md` §2 (purposes: `PURPOSE_BOUNCE_SHIFT = 5`), §3 (chains, K0), §4 (the new subsection), §6, §8's knob table.
- `experiments/015-2026-11-04-cycles-bounce/` (README, `prototype.patch`: the throwaway prototype read the mode from an
  environment variable; the product reads the socket).
- `src/painterly/kernel/closure/bounce.h` (`painterly_diffuse_bounce`), `src/painterly/kernel/integrator/path.h` (the
  caller and the diffuse vertex), `src/painterly/kernel/sample/sampler.h` (`painterly_chain_start`, `painterly_vdc`,
  `painterly_rng_unit`), `src/painterly/kernel/types.h` (`KernelPainterlyIntegrator`, the purpose enum),
  `src/painterly/scene/integrator.{h,cpp}` (sockets; `u2_mode` is the pattern for an enum socket).
- `src/blender/addon/session.py:56-70`: every socket becomes a Blender property automatically, so the add-on needs no
  code. Check that the UI shows it (`tests/blender/test_ui_surface.py`).

## Create / Modify

- Modify: `src/painterly/kernel/types.h` (the `PainterlyBounce` enum, the `bounce` field, `PURPOSE_BOUNCE_SHIFT = 5`),
  `src/painterly/scene/integrator.h`, `src/painterly/scene/integrator.cpp` (the socket "Bounce", default `smallpaint`,
  with a UI description naming SPEC §4), `src/painterly/kernel/closure/bounce.h`, `src/painterly/kernel/integrator/path.h`
  only if the caller must pass the pixel's chain index or the chain kind (prefer computing `base(pixel)` from what the
  bounce already receives plus the integrator data). `src/test/test_bounce.cpp`, `tests/core/test_api_contract.py` (the
  socket list), `tests/blender/test_ui_surface.py` (if it lists the panel's properties).
- Create: `tests/blender_it/test_cycles_bounce.py` (slow, see Acceptance 4).
- Do not touch: the oracle (`src/app/`), `third_party/`, `docs/spec.md`, CONTRACT files. If `_painterly.pyi` must
  change, stop and report: Opus makes the steward commit.

## Steps

1. Preconditions (quote each output): the socket list from `_painterly.integrator_sockets()`; `grep -n PURPOSE_ types.h`;
   `painterly_chain_start`'s signature.
2. Implement the socket and the kernel branch. The branch is selected by `p.bounce`; the smallpaint branch is the
   existing code, untouched. Name every constant (the `2·u1 − 1` map is the uniform-sphere definition: say so in a
   comment; `PI` is `SMALLPAINT_PI`).
3. Doctests in `test_bounce.cpp`:
   - `smallpaint` mode returns exactly what it returns at `main` for a fixed table of inputs (bit equality).
   - `cycles` mode: for fixed (seed, row, col, pass, depth, K0, max_depth), the direction equals SPEC §4's formula
     evaluated in the test (exact double equality), and `cost == 1`; `d = 0` gives `cost = 0`.
   - `base(pixel)` for row, lane and image chains against SPEC §4's three formulas.
   - The draw index does not depend on K: two calls with different `*K` and the same pixel/depth give the same direction.
4. Statistical test (`tests/blender_it/test_cycles_bounce.py`, `@pytest.mark.slow`): rebuild experiment 015's scene
   from `experiments/015-2026-11-04-cycles-bounce/scene.json` with its `make_scene.py`, and render the core with
   `bounce = cycles` (no prototype environment variable). Use 015's 8 keys, eroded masks and Cycles settings
   (Clamp 0, the default filter), n = 8 core seeds against 8 Cycles seeds at 256 passes and 512 samples, compared with
   `compare_ensembles` at alpha 0.01 (its power guard must pass at n = m = 8). Assert no key is rejected. Also assert that `bounce = smallpaint` IS
   rejected on at least one key (the power check that the test can fail). Quote the runtime.
5. Mutations (each must fail a test; report the first failing check): shift shared between u1 and u2; stride removed
   (use `*K`); `z = u1` (hemisphere); `cost = dot(d, N)`; `smallpaint` branch touched (any bit).
6. Run `make.sh check test-blender blender-it vendor-check` and `audit`; T5.4 parity and every golden test unchanged.

## Opus ruling (2026-11-04, after the first run)

`src/test/test_scene.cpp` joins the allowed paths for one change: `"bounce"` is added to `SOCKET_NAMES` in the socket
order of `integrator.cpp`, and `NUM_SOCKETS` follows. Format every changed C++ file with the repo's `.clang-format` (the
first run's lint failed on `test_bounce.cpp`). Join the UI description's string literals onto whole lines. It states the
tested claim: "per-surface mean brightness not distinguished from Cycles on experiment 015's Cornell box (8 keys); SPEC §4".
Commit when green.

## Acceptance

1. `CHECK`, `make test-blender`, `make blender-it` exit 0; audit PASS; oracle parity unchanged.
2. The new doctests pass, and each mutant in step 5 fails one.
3. The socket appears in Blender's Painterly panel with default `smallpaint`.
4. The slow test passes (no key rejected for `cycles`; at least one rejected for `smallpaint`).

## Commit

`V1X-BOUNCE: the Cycles-consistent diffuse bounce (knob bounce, SPEC §4)`, with the mutant table and the slow test's
numbers.
