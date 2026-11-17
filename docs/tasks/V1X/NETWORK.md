# V1X task network (v1.x waves 1 to 4)

Written 2026-11-16 by Sonnet from `docs/decisions/V1X-rulings-2026-11-16.md` and the coordinator's live task list. Status
is as of this commit; the coordinator updates the live copy after each landing and re-checks this table.

Rule (Micah, 2026-11-16): every task whose prerequisites are complete has an agent on it. After each landing, re-check the
table and dispatch every newly ready task. Workers are Haiku (workers run in parallel: Micah lifted the limits on
2026-11-05; the host has 125 GB; each task's checks stay fast, and the coordinator gates every head); Sonnet plans and
orchestrates; Opus gives rulings, makes the steward commits (SPEC, CONTRACT files) and lands branches.

Conventions:

- A **prerequisite** is a task id from this table. `steward: SPEC §n` and `steward: binding` are the steward steps below: the
  card must not start until Opus's commit has landed on `v1x`, because the card is written against the amended text.
- An **order hint** (in the Notes section) is not a prerequisite. It names two cards that edit the same file, so the second
  rebases over the first; each card says what to skip if the other has not landed.
- Every card carries its own acceptance: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it`
  when it changes rendering or goldens), mutation tests in scratch copies, and the deterministic gate
  (`bash .tmp/haiku/gate.sh <worktree> <targets>`), whose JSON the worker pastes into its report. Standing rules for every
  card: `.tmp/haiku/burst-brief.md` and CLAUDE.md. A task is `done` when its branch has landed on `burst/v1x-integ` and `v1x`
  is fast-forwarded.

## The table

| id | title | prerequisites | status | card or where |
|---|---|---|---|---|
| L0 | Gate `187f85a` (v1.0 merged into v1x plus the Mix ladder fix), then fast-forward `v1x` | none | gate running | coordinator |
| preset | R7: the smallpaint preset sets scene-linear output and the Raw view | none | running | worktree `t-preset` |
| camdata | R12: Camera Data View Vector and View Z Depth provided (out of `UNPROVIDED_OUTPUTS`, with goldens) | none | running | worktree `t-camdata` |
| animated | Image animation read as Cycles reads it | none | running | worktree `t-animated` |
| exp018 | R9.1: experiment 018, centred references, the band re-measured with `measure_levers` | none | running | worktree `t-exp018` |
| meshbake | R9.2: a single-user mesh's transform baked into world-space vertices in Cycles' `transform_point` order | none | running | worktree `t-meshbake` |
| packed | R4: Cycles' `packed_normal` encoding of smooth-mesh normals at device update | none | running | worktree `t-packed` |
| smoothflag | R4 follow-up: a per-triangle smooth flag (smooth planes packed, flat triangles use `Ng`) | steward: binding-2, packed | blocked | `SMOOTHFLAG-per-triangle-smooth.md` |
| llmrss | Local-LLM runner peak-RSS statistic | none | running | coordinator |
| cards | This wave: rulings, SPEC and binding proposals, cards, this table | none | done at this commit | this branch (`task/cards`) |
| svmp | R9.3: the SVM's P from (u, v) by `triangle_point_from_uv` | meshbake | blocked | worktree `t-svmp` ready |
| steward-spec-0 | Opus applies S0-1 (SPEC §0, R11) | cards | blocked | `docs/proposals/spec-v1x-amendments.md` |
| steward-spec-4 | Opus applies S2-2 and S4-1 (SPEC §2 shift bullet, §4 draw, cycles-sampled lobes, shaped closures: D1, D2, D4) | cards | blocked | same file |
| steward-spec-6 | Opus applies S2-1 and S6-1 to S6-4 (SPEC §2 closure hash, §6 termination, selection, layering, lobe normal, path state, back faces, extras: D3, D5 to D8, D10, R1, R2, R3, R5) | cards | blocked | same file |
| steward-spec-7 | Opus applies S7-1 and S7-2 (SPEC §7 camera clip and deferred film alpha: R8, D7) | cards | blocked | same file |
| steward-spec-8 | Opus applies S8-1 (SPEC §8 `transparent_max_depth`: D5) | cards | blocked | same file |
| steward-spec-6b | Opus applies S6-1b (SPEC §6 transparent termination on the next surface: D5, Cycles' rule) | cards | blocked | `docs/proposals/spec-transparent-termination.md` |
| steward-spec-6c | Opus applies S6-1c (SPEC §6 `max_depth` ends a path as Cycles' `max_bounce` in `bounce = cycles`) | cards | blocked | `docs/proposals/spec-max-bounce.md` |
| steward-binding | Opus applies binding revision 1 (`_painterly.pyi` and the `python.cpp` stubs: R10, R6, R8, Vector Curves) | cards | blocked | `docs/proposals/binding-revision-1.md` |
| steward-binding-2 | Opus applies binding revision 2 (`_painterly.pyi` `add_mesh(tri_smooth=None)` and the `python.cpp` stub) | cards | blocked | `docs/proposals/binding-revision-2.md` |
| lobenormal | R1: each lobe carries its closure's shading normal (both modes) | steward: SPEC §6 | blocked | `LOBENORMAL-lobe-shading-normal.md` |
| backface | R3: the SVM sees Cycles' back-face convention | steward: SPEC §6 | blocked | `BACKFACE-cycles-back-face-convention.md` |
| lightpath | R2: the Light Path node and the path state of a node graph | steward: SPEC §6 | blocked | `LIGHTPATH-path-state.md` |
| select | R5: closure selection by Cycles' sample weight in `bounce = cycles` | steward: SPEC §6 | blocked | `SELECT-closure-sample-weight.md` |
| colourrows | R6: the working space's colour rows from OCIO | steward: binding | blocked | `COLOURROWS-working-space-rows.md` |
| camclip | R8: the camera clip for F12 and the viewport | steward: SPEC §7, steward: binding | blocked | `CAMCLIP-camera-clip.md` |
| meshattr | R10: named mesh attributes, UV maps and UV tangents | steward: binding | blocked | `MESHATTR-mesh-attributes.md` |
| objinfo | R10: Object Info's Color, Alpha, Object Index, Material Index, Random | steward: binding | blocked | `OBJINFO-object-info.md` |
| viewportedits | R10: incremental viewport edits (`set_object_transform`, `remove_object`) | steward: binding | blocked | `VIEWPORTEDITS-incremental-edits.md` |
| veccurves | The Vector Curves row (`VECTOR_ARRAY` parameters; NODES batch 21) | steward: binding | blocked | `NODES-vector-curves.md` |
| attrs | Named attributes, named UV maps and the Vertex Color node | meshattr | blocked | `ATTRS-named-attributes-vertex-color.md` |
| normalmap | Tangent-space Normal Map and UV-map Tangent with real tangents | meshattr, lobenormal | blocked | `NORMALMAP-tangent-space.md` |
| bump | D8: Bump through Cycles' compact ray differentials | lobenormal, steward: SPEC §6 | blocked | `BUMP-ray-differentials.md` |
| dispbump | Material Output Displacement as Cycles' `bump_from_displacement` (method BUMP; DISPLACEMENT and BOTH warn, v2) | bump, lobenormal, steward: SPEC §6 | blocked | `DISPBUMP-displacement-as-bump.md` |
| glossy | D1, D2: Cycles-sampled glossy closures in `bounce = cycles` (builds the closure index, `p_k` and the draw helper) | steward: SPEC §4, steward: SPEC §6, select, backface | blocked | `CLOSURES-glossy.md` |
| transmission | D2: Cycles-sampled glass and refraction | glossy, steward: SPEC §4 | blocked | `CLOSURES-transmission.md` |
| sheentoon | D4: Cycles-sampled sheen, velvet, toon, translucent, Oren-Nayar | glossy, steward: SPEC §4 | blocked | `CLOSURES-sheen-toon.md` |
| transpdepth | D5: `transparent_max_depth` and the closure hash's vertex index | steward: SPEC §6, steward: SPEC §8 | blocked | `CLOSURES-transparent-depth.md` |
| transpdepthc | D5: the transparent budget terminates on the next surface, as Cycles (replaces the -b rule) | steward: SPEC §6 transparent termination, transpdepthb | blocked | `CLOSURES-transparent-termination.md` |
| maxbounce | `max_depth` ends a path as Cycles' `max_bounce` in `bounce = cycles` (last hit adds emission, passes transparent) | steward: SPEC §6 max bounce, transpdepthc | blocked | `CLOSURES-max-bounce.md` |
| lightpaths | Filter Glossy (`blur_glossy`) and the Caustics toggles read from the scene and acting as Cycles' in `bounce = cycles` | glossy, transmission, steward: SPEC §6 filter glossy, steward: contract-lightpaths | blocked | `LIGHTPATHS-filter-glossy-caustics.md` |
| steward-contract-lightpaths | Opus applies the three sockets to SPEC §8, `tests/core/test_api_contract.py` (and `types.h` only if the card's fallback is needed) and the SPEC §6 text | cards | blocked | same card |
| volumepass | D6: a volume-only material is a transparent boundary | steward: SPEC §6 | blocked | `CLOSURES-volume-passthrough.md` |
| holdout | D7: Holdout renders black; EEVEE-only nodes dropped as Cycles drops them | steward: SPEC §6 | blocked | `CLOSURES-holdout.md` |
| v2warn | D10, M2: hair, subsurface and volume closures warn once per material | steward: SPEC §6 | blocked | `CLOSURES-deferred-warnings.md` |
| nodes22 | Nodes Cycles drops (Script, Squeeze, Line Style Output, UV Along Stroke, Light Output) dropped as Cycles drops them; AOV Output dropped with a warning | none | ready | `NODES-batch-22-dropped.md` |
| nodes23 | Metallic BSDF row (F82 and physical conductor; the kernel half exists) | none | ready | `NODES-batch-23-metallic.md` |
| nodes24 | Vector Transform (needs Opus's ruling on the refusal example) | steward: refusal example (the card's step 0) | blocked | `NODES-batch-24-vector-transform.md` |
| nodes25 | Wireframe and Particle Info | none | ready | `NODES-batch-25-wireframe-particle.md` |
| nodes26 | Geometry's True Normal, Pointiness and Random Per Island leave `UNPROVIDED_OUTPUTS` | smoothflag, meshattr | blocked | `NODES-batch-26-geometry-outputs.md` |
| nodes27 | Sky Texture: Preetham and Hosek-Wilkie | none | ready | `NODES-batch-27-sky-analytic.md` |
| nodes28 | Sky Texture: Nishita single and multiple scattering | nodes27 | blocked | `NODES-batch-28-sky-nishita.md` |
| nodes29 | IES Texture | steward: binding-ies | blocked | `NODES-batch-29-ies.md` |
| steward-binding-ies | Opus applies the IES binding proposal (`Scene.add_ies`) | nodes29 card | blocked | `docs/proposals/binding-revision-ies.md` (written by the nodes29 worker) |
| nodes30 | Ambient Occlusion and Bevel (a feasibility probe first) | none | ready | `NODES-batch-30-ao-bevel.md` |
| nodes31 | Raycast | nodes30 | blocked | `NODES-batch-31-raycast.md` |
| nodes32 | Scene Time | steward: binding-scene-time | blocked | `NODES-batch-32-scene-time.md` |
| steward-binding-scene-time | Opus applies the scene-time binding proposal (`Scene.set_time`) | nodes32 card | blocked | `docs/proposals/binding-revision-scene-time.md` (written by the nodes32 worker) |
| nodes33 | Ray Portal BSDF (needs Opus's ruling and a SPEC step) | steward: SPEC portal, lightpath, glossy | blocked | `NODES-batch-33-ray-portal.md` |
| steward-spec-portal | Opus rules on Ray Portal's transport and applies the SPEC §6 text | nodes33 card | blocked | `NODES-batch-33-ray-portal.md`, step 0 |
| land-each | Gate and merge each finished task into `burst/v1x-integ`, then fast-forward `v1x` | each task | as they finish | coordinator |
| gitea | Painterly repository and a scoped token on localhost:3000 | Micah | blocked (human) | none |
| push-v1.0 | Test, then push the branch and `v1.0.0-dryrun.1` | Micah | blocked (human) | none |
| viewport-check | Manual Rendered-viewport test of the v1.x preview | Micah | blocked (human) | none |

Decided and needing no task: D3 (SPEC text only, in S6-3), D9 (a report line in `glossy` and `sheentoon`: the lag profile,
no assertion), M1 and M2 (inside the cards above), the deferred binding items (film into a caller buffer, the asynchronous
snapshot).

## Order hints (shared files)

- `path.h` and `hit_material.h`: lobenormal, backface, lightpath, glossy, transmission, sheentoon, transpdepth, holdout all
  edit them. Suggested landing order when several are ready at once: select, backface, lobenormal, lightpath, glossy,
  transpdepth, transmission, sheentoon, holdout. Each card says what to skip if an earlier card has not landed.
- `viewport.py`: camclip, then viewportedits.
- `node_table.py` and `export.py`: objinfo, attrs, normalmap, bump, holdout, v2warn, lightpath each touch different
  entries; expect trivial conflicts only.
- `node_table.py`, `export.py`, `svm_nodes.toml`, `VENDORED.toml`: the nodes22 to nodes32 cards each add rows, cases and vendor
  entries; expect only adjacent-line conflicts, and the later card rebases over the earlier. nodes24 and nodes22 both touch the
  `unsupported` list's refusal example (`NODE_AOV_START`): land nodes22 first.
- `lobe.h`: select, then glossy (glossy needs select's weights in `p_k`).
- `types.h` and `globals.h` (CONTRACT): lobenormal (one field of `KernelPainterlyLobe`), camclip (two camera fields),
  bump (two ray fields), transpdepth (one integrator field). Each card names the one field it may add; the others are
  untouched.

## What each steward step carries

- **steward-spec-n**: copies the replacement text of the listed amendments from `docs/proposals/spec-v1x-amendments.md`
  into `docs/spec.md` and answers the five questions at the top of that file. One commit per row, so a card can start as
  soon as its own row lands.
- **steward-binding**: applies the diff of `docs/proposals/binding-revision-1.md` to `src/blender/_painterly.pyi`, adds the
  `python.cpp` stubs it lists so `tests/core/test_api_contract.py` passes, and runs `make.sh check test-blender
  vendor-check audit`, as the V1X-PASSES steward commit (`fcc428a`) did.

## Critical path

`cards` -> `steward-binding` -> `meshattr` -> `normalmap` (and `attrs`); `cards` -> `steward-spec-6` -> `select` + `backface`
-> `glossy` -> `transmission` and `sheentoon`. The longest chain is the second: five cards deep after the steward step, each
of 4 to 6 hours of Haiku time.
