# V1X-BUMP: Bump through Cycles' compact ray differentials (D8)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 6 hours, about 450 lines changed. Checkpoint: commit after step
4 (the differentials and their doctests, with the Bump warning still in place) so that a stop leaves a green tree.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` D8 and M1
("Bump is implemented with Cycles' ray differentials (option (b)); until it lands, the warning stays");
`docs/decisions/V1X-closures.md` D8; `docs/tasks/V1X/NODES-batch-19.md`.

## Goal

Bump is a no-op today: `sd->dP = 0`, so `Rx = Ry = 0` and `svm_node_set_bump` returns `N`
(`src/painterly/kernel/svm/shader_data.h:46-53`). After this card the camera ray carries Cycles' compact differentials
(`dP`, `dD`), they are transferred to each hit and widened at each bounce as Cycles widens them, and `ShaderData::dP`,
`dI`, `du`, `dv`, `dPdu`, `dPdv` are set as `shader_setup_from_ray` sets them. The Bump node's own Filter Width applies
unchanged. With V1X-LOBENORMAL the bump changes the lighting in both modes (M1). They do not depend on `jitter` or on K.
Oracle and T5.4 parity unchanged (the reference scene has no node material).

## Read first

- SPEC §6 as amended (S6-4, the ray-differentials bullet), `docs/decisions/V1X-closures.md` D8.
- Cycles: `kernel/camera/camera.h:100-121` and `:150-166` (camera differentials, `kernel_data.cam.dx/dy`,
  `differential_scale`), `kernel/geom/shader_data.h:129-132` and `:204-212` (`dP`, `dI`, `du`, `dv`, `dPdu`, `dPdv`),
  `kernel/util/differential.h:118-160` (`differential_make_compact`, `differential_transfer_compact`,
  `differential_incoming_compact`, `differential_dudv_compact`), `kernel/closure/bsdf.h:77-87` (`bsdf_widen_dD`),
  `kernel/integrator/shade_surface.h:580-595`, `kernel/svm/displace.h:20-98`, `kernel/svm/attribute.h:181-187`,
  `scene/integrator.cpp:270` (`differential_widen_scale = min(1.0f, filter_glossy)`; Blender's `filter_glossy` default 1.0).
- Painterly: `src/painterly/kernel/globals.h:86-89` (`PainterlyRay`, CONTRACT), `src/painterly/kernel/camera/camera.h`,
  `src/painterly/kernel/svm/shader_data.h` (the zeroed differentials), `src/painterly/kernel/integrator/path.h`,
  `src/painterly/kernel/geom/triangle.h`, `src/painterly/kernel/closure/bounce.h`, `src/painterly/kernel/types.h`
  (`KernelPainterlyCamera`).
- Export side: `src/blender/addon/sync/shader/export.py:371-423` (the Bump warning texts and conditions),
  `tests/blender/test_sync_shader_batch_19.py`, `tests/blender_it/golden_batch_19_scenes.py`.

## Create / Modify

- Modify: `src/painterly/kernel/globals.h` (CONTRACT: `PainterlyRay` gains `float dP; float dD;`, the compact differentials
  (Cycles' `ray->dP`, `ray->dD`), and nothing else; every aggregate initialisation `PainterlyRay{o, d}` stays valid with
  zero defaults: give the new members default initialisers `= 0.0f`), `src/painterly/kernel/types.h` (CONTRACT: only if the
  camera needs fields for `dx`, `dy` and the differential scale; prefer deriving them from `raster_to_camera`), 
  `src/painterly/kernel/camera/camera.h`, `src/painterly/kernel/svm/shader_data.h`, `src/painterly/kernel/integrator/path.h`
  (carry `dP`, `dD` along the path and widen at each bounce), `src/painterly/kernel/closure/bounce.h` (the lobe's average
  roughness squared: from the closure for node materials; 0 for constant lobes), `src/painterly/kernel/svm/collect.h` (return
  each lobe's roughness squared, as Cycles' `bsdf_avg_roughness_squared`, `kernel/closure/bsdf.h`), 
  `src/blender/addon/sync/shader/export.py` (narrow the Bump warning: it stays until this lands; this card removes it for
  Bump and keeps the Displacement-method warnings), `tests/blender/test_sync_shader_batch_19.py`,
  `tests/blender_it/golden_batch_19_scenes.py`, `tests/blender_it/test_golden_batch_19.py`, `src/test/test_svm_shader_data.cpp`,
  `src/test/test_camera.cpp`.
- Create: `src/test/test_ray_differentials.cpp` (registered in `src/test/CMakeLists.txt`), `tests/blender_it/test_bump_it.py` (slow).
- Do not touch: `_painterly.pyi`, `third_party/`, the oracle, `docs/spec.md`.

## Steps

1. Preconditions (quote): `PainterlyRay`'s uses (`grep -rn "PainterlyRay{" src`: each must still compile); the lines of
   `shader_data.h` that zero the differentials; the Bump warning conditions in `export.py`.
2. Camera differentials, in float as Cycles does: `Dcenter = camera_to_world * Pcamera`; `dD.dx = normalize(Dcenter + dx) -
   normalize(Dcenter)`, `dD.dy` likewise, with `dx`, `dy` = the camera-space steps of one raster pixel (Cycles
   `scene/camera.cpp:291-321`: `transform_perspective_direction(&rastertocamera, (1, 0, 0))` for orthographic-free
   perspective, the positional difference for orthographic), `ray.dP = 0`, `ray.dD = differential_make_compact(dD) *
   differential_scale`. Quote Cycles' `differential_scale` (camera.cpp:~495) and use it. The smallpaint camera gets zero
   differentials (the reference never reads them). The jittered and unjittered rays share them.
3. Hit setup. In `painterly_svm_shader_setup`, for a triangle hit set `sd->dP = differential_transfer_compact(ray.dP,
   ray.d, ray.dD, ray_length)`, `sd->dI = differential_incoming_compact(ray.dD)`, `sd->dPdu`/`dPdv` from the triangle
   (`triangle_dPdudv`: the vendored function on the object-space vertices, transformed by `object_dir_transform` as
   `shader_data.h:204-212`, negated on back faces as `:239-240`), and `du`, `dv` with `differential_dudv_compact`. Analytic
   hits keep zeros (their normals have no UV).
4. Bounces. After a lobe is sampled, the next ray's `dP = differential_make_compact(sd->dP)` and `dD = bsdf_widen_dD(prev
   dD, avg_roughness_squared)` with the widen scale `1.0f` (named `PAINTERLY_DIFFERENTIAL_WIDEN_SCALE`, Cycles' default
   `filter_glossy` 1.0, `scene/integrator.cpp:270`). Doctests (`test_ray_differentials.cpp`): the camera `dD` of a centre
   pixel for a known projection equals the hand value; `sd->dP` on a fronto-parallel plane at distance 5.5 equals
   `5.5 * dD` (to float round-off); `bsdf_widen_dD` for roughness 0 returns `prev_dD` and for roughness 0.5 returns
   `max(prev, sqrt(0.25))`; every parity table (`bounce = smallpaint`, constant materials, analytic) is bit-identical to
   `main`. **Checkpoint commit here** (the warning still present, Bump still visible only to doctests).
5. Bump. Run a Bump node on a plane with a Noise or Checker height through Painterly and read the closure normal
   (V1X-LOBENORMAL): `svm_node_set_bump` now returns a perturbed `N` whose angle to the plane's normal matches Cycles'
   within the golden band. Remove the "bump is lost" warning for Bump nodes and for Output Displacement evaluated as bump
   when the differentials are on (always, after this card); keep the warnings for the displacement methods Painterly does
   not do (`DISPLACEMENT` and `BOTH`): update the message tests.
6. Goldens (`golden_batch_19_scenes.py`): a Bump scene was impossible before (the identity); add `bump_plane` (Checker
   height, Strength 0.5, lit through an emission-facing normal read as a value: Bump's Normal output into a Vector Math
   Dot with a fixed vector, scaled into the band) and `bump_sphere` (smooth sphere). The Cycles-vs-Painterly difference
   measured by the golden rule goes into the commit; a scene that misses the band goes in a Golden gaps table, not a red
   test. The value read from `Normal` must be the closure-independent `Normal` output, so it does not need V1X-LOBENORMAL.
7. Slow test (`test_bump_it.py`): a bump-mapped plane (Checker height) lit by a point light, `bounce = cycles`, n = 8 seeds
   at 256 passes vs Cycles 8 seeds at 512 (Clamp 0); keys: eroded mean of the plane's lit and unlit squares;
   `compare_ensembles` at alpha 0.01 with the power guard; also assert the flat plane differs (power check). Needs
   V1X-LOBENORMAL. Quote runtime and ratios.
8. Mutations (scratch copies; each fails): `dP` not transferred (zeros); `dD` not widened; the widen scale 0; `du` and `dv`
   swapped; the camera `dD` not scaled by `differential_scale`.
9. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; oracle, T5.4, goldens unchanged except the new scenes. 2. Doctests pass; every mutant fails.
3. The slow test passes. 4. The Bump warning is gone for Bump and kept for DISPLACEMENT and BOTH. 5. Gate green for the
committed HEAD.

## Prerequisites

V1X-LOBENORMAL (the perturbed normal must reach the bounce); `steward: SPEC §6` (S6-4).

## Commit

`V1X-BUMP: Bump through Cycles' compact ray differentials (SPEC §6, D8)`, with the golden numbers and the mutant table.
