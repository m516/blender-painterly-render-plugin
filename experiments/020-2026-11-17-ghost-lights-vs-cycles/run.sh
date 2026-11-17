#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
# Experiment 020: ghost point and spot lights against Cycles. Build the scenes, render Cycles and Painterly,
# model the bounce from the SPEC, measure, and decide the hypotheses.
#
# Run from a checkout (or worktree) after `make extension` (or the host's make.sh equivalent) has written
# build/extension/zip_path.txt. Blender is the cached 5.2.2 build of the checkout's parent (the main checkout).
# Outputs: out/ (git-ignored: scenes, renders, trace.json) and results.json (committed).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKOUT="$(git -C "$HERE" rev-parse --show-toplevel)"
MAIN="$(dirname "$(git -C "$CHECKOUT" rev-parse --path-format=absolute --git-common-dir)")"
BLENDER="${BLENDER:-$MAIN/.cache/blender/blender-5.2.2-linux-x64/blender}"
PY="${PY:-$MAIN/.venv/bin/python}"
ZIP_PATH_FILE="$CHECKOUT/build/extension/zip_path.txt"
OUT="$HERE/out"
PROFILE="$OUT/blender-user"
BFLAGS=(-b --factory-startup --disable-autoexec --python-exit-code 1)

[ -x "$BLENDER" ] || { echo "run.sh: no Blender at $BLENDER" >&2; exit 2; }
[ -f "$ZIP_PATH_FILE" ] || { echo "run.sh: no extension zip; run make extension first" >&2; exit 2; }
ZIP="$(cat "$ZIP_PATH_FILE")"

rm -rf "$OUT/scenes" "$OUT/cycles" "$OUT/painterly" "$OUT/trace.json" "$PROFILE"
mkdir -p "$OUT/scenes" "$PROFILE"

# 1. Scenes.
"$BLENDER" "${BFLAGS[@]}" --python "$HERE/build_scenes.py" -- "$OUT/scenes"

# 2. Cycles renders.
"$BLENDER" "${BFLAGS[@]}" --python "$HERE/render_cycles.py" -- "$OUT/scenes" "$OUT"

# 3. Painterly renders, through the extension installed into an isolated profile.
BLENDER_USER_RESOURCES="$PROFILE" "$BLENDER" --command extension install-file -r user_default -e "$ZIP" >/dev/null
BLENDER_USER_RESOURCES="$PROFILE" "$BLENDER" "${BFLAGS[@]}" --python "$HERE/render_painterly.py" -- "$OUT/scenes" "$OUT"

# 4. The SPEC model of the bounce (numpy, the project's Python).
PYTHONPATH="$CHECKOUT/analysis" "$PY" -P -s "$HERE/trace_spot.py" "$OUT"

# 5. Measure and decide.
PYTHONPATH="$CHECKOUT/analysis" "$PY" -P -s "$HERE/measure.py" "$OUT" "$HERE/results.json"
echo "run.sh: done; see $HERE/results.json"
