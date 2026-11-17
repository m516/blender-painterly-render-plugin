# Binding revision 3: IES light profiles (`Scene.add_ies`, for Opus's steward commit)

Drafted 2026-11-17 by Haiku for card `docs/tasks/V1X/NODES-batch-29-ies.md` (`ShaderNodeTexIES`, Cycles' `IESLightNode`).
`src/blender/_painterly.pyi` is a CONTRACT file and is **not edited here**. The diff below applies to this branch's
`_painterly.pyi` (it already carries binding revisions 1 and 2) with `git apply`; `ruff check` and `ruff format --check`
pass on the result. The card names this file `binding-revision-ies.md`; this proposal uses the name the coordinating
session gave, `binding-revision-3-ies.md`. Steward step name: `steward: binding-3`.

## Why

Painterly has no IES slot. Cycles' `ShaderNodeTexIES` (`blender/shader.cpp:1115-1131`) reads an IES file (EXTERNAL,
`filepath` made absolute) or a Text datablock (INTERNAL), and `IESLightNode::get_slot` (`scene/shader_nodes.cpp:1446-1458`)
turns the text into a slot of `LightManager`'s table (`add_ies_from_file` `scene/light.cpp:1533-1549`, `add_ies`
`:1551-1589`). The kernel reads that table in `svm_node_ies` (`kernel/svm/ies.h:15-31`) through `kernel_ies_interp`
(`kernel/util/ies.h:58-`). The binding has no call that gives the core an IES table, and no reserved parameter that
names one for a shader node. Painterly's image slots are the model: `Scene.add_image` returns an index, and an image
node's `image` parameter names it (`_painterly.pyi`, `add_shader`; `sync/shader/export.py:189-230`, `_export_images`).

## Corrections to the card

The card's Cycles reading is right in its shape, and three points differ from the source. The steward and the second
task should use these, not the card's wording.

1. **An empty or unparsable table is 100 times Strength, not zero.** `kernel_ies_interp` returns `100.0f` for a slot
   whose offset is `-1` (`kernel/util/ies.h:65-66`), and `device_update_ies` writes `-1` for every slot whose table is
   empty (`scene/light.cpp:1643-1652`). An unreadable external file takes this path: `add_ies_from_file` logs
   "Could not read IES file from ..." and passes empty content (`light.cpp:1533-1548`), and an empty text does not
   parse (`util/ies.cpp:118-121`). So card step 3's "a zero table" is wrong: the slot gives `Fac = 100 * Strength`
   wherever the table is invalid. A lookup outside the table's angular range is zero (`kernel/util/ies.h:80-84`), which
   is the zero the card had in mind.
2. **Slots are shared by content, not by file.** `add_ies` looks for an equal content hash (`scene/light.cpp:1556-1563`).
   Two nodes share a slot when their text is equal, whichever file or Text datablock it came from. Card step 2's
   "two nodes with the same file share one slot" is the special case.
3. **The parameter name.** Cycles' `IESLightNode` has socket members `ies` (the text) and `filename`
   (`scene/shader_nodes.cpp:1406-1421`). A Painterly parameter named `ies` would be the text, and `add_shader` rejects a
   parameter the core does not know. This proposal names the reserved parameter `ies_slot`, an int, so the text never
   crosses `add_shader`.

Cycles' `slot` and `vector_offset` are not parameters: `Vector` is a linkable input and `Strength` a float socket
(`svm_node_ies`'s `strength`, `kernel/svm/node_types.h:873-881`), as in the image row (`node_table.py:1251-1253`).

## The diff

Semantics, in the style of the pyi comments:

| Item | Value |
|---|---|
| `Scene.add_ies(text: bytes) -> int` | The raw bytes of an IES file. Bytes, not `str`: Cycles reads the file as bytes (`path_read_text`) and hashes them, and a `str` would be re-encoded by nanobind (choice 1 below). Returns the slot, dense from 0 for each distinct text. Equal bytes return the same slot. An empty or unparsable text takes an invalid slot. `TypeError` for non-bytes. `clear()` removes every slot. |
| `Scene.ies_is_valid(slot: int) -> bool` | True when the slot's table parsed. `ValueError` for an index `add_ies` did not return. Lets the add-on warn once for an unparsable table (choice 2). |
| `add_shader` reserved parameter `ies_slot` | On `ies_light` only, an `add_ies` index. Absent: the invalid table (`100 * Strength`). An out-of-range index is `ValueError`; a non-int is `TypeError`. |
| Cycles source | `scene/light.cpp:1533-1589` (add), `:1611-1657` (device table), `util/ies.cpp:20-28` (load), `kernel/util/ies.h:58-84` (lookup), `kernel/svm/ies.h:15-31` (node) |

```diff
--- a/src/blender/_painterly.pyi
+++ b/src/blender/_painterly.pyi
@@ -90,6 +90,12 @@
     # `Scene.add_image` index: the node samples that image. `pass_index` is the Material Index
     # output of Object Info (KernelShader.pass_id; Cycles' Shader::pass_id, scene/shader.cpp:79,
     # default 0). It is stored as a signed int, as Blender's Material.pass_index is.
+    # An `ies_light` node (`ShaderNodeTexIES`) takes its reserved parameter `ies_slot`, a
+    # `Scene.add_ies` index: the node reads that table (Cycles' IESLightNode::get_slot,
+    # scene/shader_nodes.cpp:1446-1458; the add-on resolves the slot before the graph is added).
+    # Cycles' own members `ies` and `filename` are not parameters here. Without `ies_slot` the node
+    # reads the invalid table, so its Fac is 100 times Strength (kernel/util/ies.h:65-66). An
+    # out-of-range index raises ValueError, a non-int TypeError.
     def add_shader(
         self,
         nodes: list[tuple[str, dict[str, object], dict[str, object]]],
@@ -160,6 +166,20 @@
         extension: ImageExtension = "clip",
         converted: npt.NDArray[np.float32] | None = None,
     ) -> int: ...
+    # --- IES light profiles (V1X-NODES batch 29; Cycles' LightManager::add_ies,
+    # scene/light.cpp:1551-1589) ---
+    # `text` is the raw bytes of an IES file (LM-63 text). Cycles reads the file as bytes
+    # (path_read_text) and hashes them, so the bytes are passed as they are. The core parses the
+    # text with the vendored IESFile (util/ies.cpp:20-28) and keeps the table in the device
+    # scene's ies_lights. Returns the slot, dense from 0 for each distinct text: equal bytes give
+    # the same slot (Cycles keys slots by a hash of the content, light.cpp:1556-1563), so two
+    # nodes that read one file share one table. An empty or unparsable text still takes a slot,
+    # and that slot is invalid (ies_is_valid is False). TypeError for a text that is not bytes.
+    # clear() removes every slot.
+    def add_ies(self, text: bytes) -> int: ...
+    # True when the slot's table parsed (the table of an empty or unparsable text is the
+    # invalid one). ValueError for an index that add_ies did not return.
+    def ies_is_valid(self, slot: int) -> bool: ...
     # The defaults of color, alpha, pass_index and random_id are Cycles' socket defaults
     # (scene/object.cpp:82-85). They are what Object Info reads (Color, Alpha, Object Index,
     # Random). `random_id` is Cycles' unsigned Random ID (a negative one raises ValueError);
```

## The python.cpp stub (the steward commit must carry it)

`tests/core/test_api_contract.py` compares every pyi name, parameter and default with what nanobind reports
(`test_every_public_name_and_parameter_matches_the_pyi`, `test_every_public_default_matches_the_pyi`, `:141` and `:151`).
So `src/blender/python.cpp` must gain, beside `add_image` (`:1641`):

- `.def("add_ies", ...)` taking one `nb::object text`, which is `bytes` or raises `TypeError` ("Scene.add_ies: text must be
  bytes"), and calling the core's `add_ies` (below); the registration takes no default.
- `.def("ies_is_valid", ...)` taking `int slot`.
- The `add_shader` reserved name `ies_slot` is read beside `kImageParameter` (`python.cpp:952-958`), before the socket
  lookup, and is an error on every node that is not `ies_light`.

Until the core's IES table exists (the second task), the stub's `add_ies` may return the slot of the bytes without
parsing and `ies_is_valid` may return `False`; the stub must not change what a scene without IES does.

## The core and the sync side (the second task implements these)

- **Core (shim).** A reduced `LightManager` in `src/cycles/shim/scene/light.{h,cpp}` holds the slots (a hash per slot,
  `users` not needed: nothing removes a slot before `clear()`), parses with the vendored `IESFile`, and packs the table as
  `device_update_ies` does (`scene/light.cpp:1611-1657`) into `DeviceScene`'s `ies_lights`, copied as the image arrays are
  (`src/painterly/scene/device_scene.cpp:144-146`). `Scene` (`src/cycles/shim/scene/scene.h`, beside `image_manager`)
  owns it. The kernel's `ies` array must be in the kernel globals; vendor checks decide that.
- **Sync (add-on).** A module `src/blender/addon/sync/ies.py` (the shape of `sync/image.py`) with `ies_bytes_of(node)`:
  INTERNAL reads the node's Text datablock (Cycles: `get_text_datablock_content`, `blender/util.h:511`, read through
  `b_node.id` at `shader.cpp:1123`); EXTERNAL reads `bpy.path.abspath(filepath)` in binary mode. An unreadable file warns
  once per path and gives `b""`, as Cycles gives empty content (`light.cpp:1538-1541`). `export.py` gets `_export_ies`, the
  shape of `_export_images`: the first time a text is seen it calls `add_ies` and replaces the node's `ies` entry by
  `ies_slot`; a repeated text reuses its index, so a sync calls `add_ies` once per distinct text.
- **Node row** (second task): `"ShaderNodeTexIES": NodeRow("ies_light", ("Vector", "Strength"), ("Fac",), _ies_texture_parameters)`
  with the parameters function returning `{"ies": <bytes>}` for `_export_ies` to replace. The `Vector` default (the
  card says: the normal) is not checked against Blender's declaration here; the second task checks it with the bpy probe.

## Tests (the second task adds them; this proposal only names them)

- Core, `tests/core/test_add_ies.py`: equal bytes share a slot; different bytes take the next dense slot; `str` raises
  `TypeError`; empty text is invalid and an `ies_light` with it renders `100 * Strength`; `clear()` removes slots; an
  unknown index raises `ValueError` in `ies_is_valid` and in `ies_slot`. The two new names are covered by the contract
  tests above.
- Doctest, `src/test/test_scene_ies.cpp`: `svm_node_ies` against `kernel_ies_interp` on a hand-written fixture table
  under `tests/data/` (8 directions), exact.
- Sync, `tests/blender/test_sync_ies.py`: external and internal modes, a shared text, and a missing file (one warning,
  and the node's Fac is `100 * Strength`).

## Choices for Opus

1. **`bytes`, not `str`.** Cycles hashes the file's bytes, and an IES file is not guaranteed UTF-8. `bytes` keeps the hash
   and the parse on the same bytes. The alternative `str` is simpler to call from Blender's Text datablock, at the cost of
   a decode the core does not do.
2. **`ies_is_valid`.** Without it the add-on cannot tell an unparsable table from a valid one, so it cannot warn for the
   parse error Cycles logs ("Could not parse IES file, invalid content", `light.cpp:1579-1581`). It adds a method to
   the contract. Dropping it keeps the contract smaller and loses only that warning.
3. **A reserved `ies_slot`, not an `ies` text parameter.** The image precedent is an index, and an index keeps the
   table's bytes out of `add_shader`'s node tuples, which take no bytes value (the parameter types are listed at
   `_painterly.pyi`, `add_shader`). The alternative, the text as a parameter, would make the core call the parser from
   inside the graph build and would need a new value type.
4. **Invalid means 100 times Strength.** That is Cycles' behaviour (`kernel/util/ies.h:65-66`), so the card's zero
   (correction 1) is rejected here. A card that says otherwise for an unreadable file should be corrected, not the core.

## Cards that depend on this commit

`docs/tasks/V1X/NODES-batch-29-ies.md` (the second task, steps 1-3 and the tests). Card 32 (Scene Time) needs its own
binding revision (time and frame), and is not covered here.

No SPEC change: `docs/spec.md` has no whole-word "IES" (`grep -n -w -i ies docs/spec.md` prints nothing). No golden
is part of this proposal.
