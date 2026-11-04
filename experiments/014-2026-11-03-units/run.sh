#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
# Experiment 014 (EXP-UNITS): build the scenes, render Cycles and Painterly, measure R, decide H1-H4.
#
# Run from a checkout (or worktree) of the repository, after `make extension reference-blend` (or the
# host's make.sh equivalent) has written build/extension/zip_path.txt and build/scenes/smallpaint_reference.blend.
# The two input .blend files are NOT in git. They are read from the main checkout (the parent of the git common
# directory), by the paths below, and their SHA-256 is checked first. Nothing is written to the inputs.
#
# Outputs: out/ (git-ignored: scenes, renders, anchor.json) and results.json (committed, deterministic fields).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKOUT="$(git -C "$HERE" rev-parse --show-toplevel)"
MAIN="$(dirname "$(git -C "$CHECKOUT" rev-parse --path-format=absolute --git-common-dir)")"
BLENDER="${BLENDER:-$MAIN/.cache/blender/blender-5.2.2-linux-x64/blender}"
PY="${PY:-$MAIN/.venv/bin/python}"
CORNELL="$MAIN/.cache/downloads/cornell-box/Blender files/Cycles.blend"
INDIRECT="$MAIN/tests/indirect-lighting.blend"
CORNELL_SHA="f29e06f286a23d877c70fc2f403c561c88d34dc8490b28a36d317e4147655862"
INDIRECT_SHA="90ac4d6cc229d0a157e436f9050d6ae003c459aeeb972d2a3a768cf5f8f40f85"
OUT="$HERE/out"
USER_RES="$OUT/blender-user"
ZIP_PATH_FILE="$CHECKOUT/build/extension/zip_path.txt"
REF_BLEND="$CHECKOUT/build/scenes/smallpaint_reference.blend"

# 0. Inputs: present, and the pinned hashes.
for f in "$CORNELL" "$INDIRECT"; do
  [ -f "$f" ] || { echo "run.sh: missing input $f" >&2; exit 2; }
done
echo "$CORNELL_SHA  $CORNELL" | sha256sum -c --status || { echo "run.sh: Cornell box hash mismatch" >&2; exit 2; }
echo "$INDIRECT_SHA  $INDIRECT" | sha256sum -c --status || { echo "run.sh: indirect-lighting hash mismatch" >&2; exit 2; }
[ -x "$BLENDER" ] || { echo "run.sh: no Blender at BLENDER=$BLENDER" >&2; exit 2; }
[ -f "$ZIP_PATH_FILE" ] || { echo "run.sh: no extension zip; run make extension first" >&2; exit 2; }
[ -f "$REF_BLEND" ] || { echo "run.sh: no reference blend; run make reference-blend first" >&2; exit 2; }
ZIP="$(cat "$ZIP_PATH_FILE")"

mkdir -p "$OUT"
rm -rf "$OUT/scenes" "$OUT/cycles" "$OUT/painterly" "$OUT/anchor.json" "$USER_RES"
mkdir -p "$USER_RES"
TIMINGS="$OUT/timings.txt"
: > "$TIMINGS"
stamp() { echo "$1 $(date +%s)" >> "$TIMINGS"; }

BFLAGS=(-b --factory-startup --disable-autoexec --python-exit-code 1)

# 1. Install the extension into an isolated Blender profile.
BLENDER_USER_RESOURCES="$USER_RES" "$BLENDER" --command extension install-file -r user_default -e "$ZIP" >/dev/null

# 2. Scenes from the inputs.
stamp build_start
"$BLENDER" "${BFLAGS[@]}" --python "$HERE/build_scenes.py" -- "$CORNELL" "$INDIRECT" "$OUT"
stamp build_end

# 3. Cycles renders.
stamp cycles_start
"$BLENDER" "${BFLAGS[@]}" --python "$HERE/render_cycles.py" -- "$OUT/scenes" "$OUT/cycles"
stamp cycles_end

# 4. Painterly renders through the installed extension.
stamp painterly_start
BLENDER_USER_RESOURCES="$USER_RES" "$BLENDER" "${BFLAGS[@]}" --python "$HERE/render_painterly.py" -- "$OUT/scenes" "$OUT/painterly"
stamp painterly_end

# 5. Scale anchor: the reference .blend's existing parity tests (tests/blender_it/test_reference_blend.py).
stamp anchor_start
set +e
ANCHOR_LOG="$OUT/anchor.log"
(cd "$CHECKOUT" && BLENDER="$BLENDER" "$PY" -P -s -m pytest tests/blender_it/test_reference_blend.py -m slow -q -rA) > "$ANCHOR_LOG" 2>&1
ANCHOR_RC=$?
set -e
"$PY" -P -s -c "
import json, sys
log = open(sys.argv[1], encoding='utf-8').read().splitlines()
tail = [line for line in log if line.strip()][-1:]
json.dump({'test': 'tests/blender_it/test_reference_blend.py (-m slow)', 'exit_status': int(sys.argv[2]),
           'summary': tail, 'log': 'out/anchor.log'}, open(sys.argv[3], 'w'), indent=2)
" "$ANCHOR_LOG" "$ANCHOR_RC" "$OUT/anchor.json"
stamp anchor_end

# 6. Measure and decide.
stamp measure_start
PYTHONPATH="$CHECKOUT/analysis" "$PY" -P -s "$HERE/measure.py" "$OUT" "$HERE/results.json"
stamp measure_end
echo "run.sh: done; see $HERE/results.json and $TIMINGS"
