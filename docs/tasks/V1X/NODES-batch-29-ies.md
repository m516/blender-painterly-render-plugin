# V1X-NODES batch 29: IES Texture

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 220 lines; prerequisite: a binding revision.

## Scope

`ShaderNodeTexIES`, Cycles `IESLightNode` (`ies_light`, `scene/shader_nodes.cpp:1406-1500`).

## What Cycles does

- `blender/shader.cpp:1115-1131`: `mode` EXTERNAL reads `filepath` (made absolute), INTERNAL takes a Text datablock's
  content. Inputs `Vector` (default: the normal), `Strength` (1); output `Fac`.
- `IESLightNode::compile` (`:1460-1478`) gets a slot from `LightManager::add_ies` / `add_ies_from_file`
  (`scene/light.cpp:1533-1560`), which parses the IES text and stores a table in `dscene->ies_lights`. `svm_node_ies`
  (`kernel/svm/ies.h:14-35`) reads it with `kernel_ies_interp` (`kernel/util/ies.h:58-`): `v_angle = acos(-v.z)`,
  `h_angle = atan2(v.x, v.y) + pi`.

## Prerequisite: steward binding

Painterly has no IES slot. The add-on must pass the IES text (or the parsed candela table) to the core and the
shim must hold `dscene->ies_lights`. That is a CONTRACT change (`_painterly.pyi`), so it is Opus's. **Proposed
amendment** (write it in `docs/proposals/binding-revision-ies.md`; Opus applies it): `Scene.add_ies(text: str) -> int`
returning the slot, parsed by the vendored `IESFile` (`util/ies.cpp`, `scene/light.cpp:1551-1600`); the node's `slot`
parameter is that int (the node table's getter calls `add_ies` through the export path as images do: `_export_images`).

## Steps (after the steward step)

1. Vendor `kernel/svm/ies.h`, `kernel/util/ies.h`, `util/ies.cpp` and the `IESLightNode` fragments through `vendor_sync.py`;
   `NODE_IES` case.
2. Row `ShaderNodeTexIES`: inputs `Vector`, `Strength`, output `Fac`; the getter reads the Text datablock or the file
   and calls the binding; two nodes with the same file share one slot.
3. Add-on: an unreadable external file warns once and the slot is the "empty" IES (Cycles logs a parsing error and uses
   a zero table: quote `light.cpp:1551-1600`).

## Tests, goldens, mutations

- Export: external and internal modes; a shared slot; a missing file.
- Doctest: `svm_node_ies` against `kernel_ies_interp` for a small IES table (a fixture text under `tests/data/`, licence
  free: write one by hand), 8 directions.
- Goldens: Strength 1 on a plane's Color from Generated as the `Vector`, with the fixture IES; compare under the band.
- Mutations: swap `h_angle` and `v_angle`; drop the `+ pi`; skip the Strength multiplication.

## Corrections to this card (binding revision 3, `docs/proposals/binding-revision-3-ies.md`)

The steward commit (`binding-3`) is applied: `src/blender/_painterly.pyi` (the proposal's diff, nothing else) and the
`python.cpp` bindings. The three corrections below replace the card's wording, as the proposal says:

1. **An empty or unparsable table is 100 times Strength, not zero.** `kernel_ies_interp` returns 100 for offset -1
   (`kernel/util/ies.h:65-66`), and an unreadable file or an empty text is that table. A lookup outside the angular range
   is zero (`kernel/util/ies.h:80-84`). The node with no `ies_slot` reads the invalid table after the last slot.
2. **Slots are shared by content, not by file.** Two nodes whose text is equal share one slot, whichever file or Text
   datablock it came from (`LightManager::add_ies`, `scene/light.cpp:1556-1563`).
3. **The parameter is `ies_slot`, an int**, not an `ies` text parameter; the text never crosses `add_shader`.

The card's other wording differs from the source in two places, found while building (not corrections the proposal made):

- The Vector default is Blender's socket default, **zero** (probed: `inputs["Vector"].default_value == (0, 0, 0)`), not
  the normal. Cycles' `zero_float3()` (`scene/shader_nodes.cpp:1417-1419`) is the same value.
- The row lists the linkable inputs in Cycles' order, `Strength` then `Vector` (the `node_table.py` guard checks it).

## Results (2026-11-17, Haiku worker)

What landed:

- **Vendoring** (`tools/vendor_sync.py` only): `util/ies.cpp`, `util/ies.h`, `kernel/util/ies.h`, `kernel/svm/ies.h`;
  fragments `kernel/svm/svm.h` `svm_case NODE_IES`; `scene/shader_nodes.cpp` `node_define IESLightNode`,
  `member IESLightNode::IESLightNode` and `member IESLightNode::compile` (SVMCompiler). `src/cycles/svm_nodes.toml`
  gains `kernel/svm/ies.h` and `NODE_IES`.
- **One patch, `third_party/cycles/patches/0001-ies-light-slot.patch`**, not foreseen by the card. The vendored
  `IESLightNode` keeps its slot private and Cycles sets it only in `get_slot()`, which needs the file loader. The patch
  adds the public `set_ies_slot(int)` to `scene/shader_nodes.h` (marked "Modified by the Painterly project"). The
  alternative, a side table keyed by node pointer, was rejected. **Opus to rule** on the patch.
- **Shim** (`src/cycles/shim/scene/`): `light.h`/`light.cpp`, the IES part of `LightManager` (`add_ies`, `ies_is_valid`,
  `slot_count`, `absent_slot`, `device_table`, `clear`), with the vendored `device_update_ies` layout (one offset per
  slot, the packed profiles, the invalid entry last). `ies_light_node.cpp`: `get_slot` (the absent slot),
  `set_ies_light_slot`, the destructor, `clone` and the OSL compile, which throws. `Scene` owns `light_manager`.
- **Core**: `PainterlyScene::add_ies`, `ies_is_valid`, `ies_count`; `device_update` builds the table and binds it as the
  kernel's `ies` array (`cycles_ies`, `device_scene.cpp`). `python.cpp`: `Scene.add_ies` (bytes only), `ies_is_valid`, and
  the `ies_slot` parameter of `ies_light` (`ValueError` out of range, `TypeError` for a non-int, refused on every other
  node).
- **Add-on**: `src/blender/addon/sync/ies.py` (`ies_bytes_of`: EXTERNAL reads the file, INTERNAL the Text datablock's
  lines, each followed by a newline, as `get_text_datablock_content`; a missing file warns once per path and gives `b""`).
  Row `ShaderNodeTexIES` (`node_table.py`). `export.py` `_export_ies` replaces `ies` by `ies_slot` in `export_material`
  and `export_world`. The per-sync cache the proposal mentions is not built: the core already returns the same slot for
  equal bytes, so each node calls `add_ies`.
- **Ruling applied**: the tests that used ShaderNodeTexIES as the unsupported example now use ShaderNodeAmbientOcclusion
  (its output is `AO`): `test_sync_node_materials.py`, `test_sync_lights_materials.py`, `test_sync_shader_batch_22.py`,
  `test_sync_shader_export.py`.

Tests added: `tests/core/test_add_ies.py` (11 tests), `tests/blender/test_sync_ies.py` (9),
`tests/blender/test_sync_shader_batch_29.py` (8), `src/test/test_scene_ies.cpp` (5 doctests: slots, the device table,
svm_node_ies against kernel_ies_interp exact in eight directions at two Strengths, the invalid table and the absent slot,
the slot's node type), `tests/blender_it/golden_batch_29_scenes.py` and `test_golden_batch_29.py`. The fixture
`tests/data/ies/painterly_fixture.ies` is hand-written (licence-free; 5 x 5 Type C).

Goldens (Blender 5.2.2, band 2^-30 = 9.313225746154785e-10, measured 2026-11-17 by the golden harness):

| scene | max abs(P - C) under the rule | Cycles radiance max | distinct Cycles colours | result |
|---|---|---|---|---|
| ies_plane_text (INTERNAL) | 0.0 | 0.3732500672340393 | 4095 | PASS |
| ies_plane_file (EXTERNAL) | 0.0 | 0.3732500672340393 | 4095 | PASS |

Strength is 0.1, not 1: at 1 the peak Cycles radiance (120 candela times 0.0706650768394, `util/ies.cpp:131-137`) exceeds
DOMAIN_MAX. Golden gaps: none.

Mutations (each applied with `sed` in the worktree, the build and the named tests run, then restored from a copy with
`touch`; every mutant was killed):

| mutant | killed by |
|---|---|
| M1 `kernel_ies_interp` h and v swapped (`kernel/svm/ies.h`) | `scene ies: svm_node_ies equals ...` (14 assertions failed) |
| M2 `+ M_PI_F` dropped from h (`kernel/svm/ies.h`) | same (14 failed) |
| M3 `strength *` dropped (`kernel/svm/ies.h`) | same (9 failed) |
| M4 invalid table 100 becomes 0 (`kernel/util/ies.h`) | `an invalid table and a node with no slot give 100 times Strength` (2 failed) |
| M5 slots not shared by content (`shim/scene/light.cpp`) | the doctests of `test_scene_ies.cpp` (6 failed) |
| M6 absent slot read as slot 0 (`shim/scene/ies_light_node.cpp`) | the absent-slot doctest (2 failed) |
| M7 EXTERNAL and INTERNAL swapped (`sync/ies.py`) | `test_sync_ies.py` and `test_sync_shader_batch_29.py` (9 failed) |
| M8 row output renamed `Fac` to `Factor` (`node_table.py`) | `test_sync_shader_batch_29.py` and `test_sync_shader_node_table.py` (2 failed) |
| M9 `ies_slot` constant 0 (`export.py`) | `test_two_nodes_that_read_one_text_share_one_slot` (1 failed) |

Not run: the full `make.sh check test-blender vendor-check audit`, `blender-it` and `gate.sh` (the coordinator gates the
head).
