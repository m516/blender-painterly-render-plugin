#!/usr/bin/env bash
# X-colour (experiment 013; card T6.8, run by card B10). Blender 5.2.2 only: no oracle, no painterly render.
#
# probe_blender.py runs H1-H4 and the measurements in Blender and writes results.json (next to this file)
# and the generated files under out/ (git-ignored). $BLENDER, when set, names the executable (card B10 step 2).
set -uo pipefail

EXP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$EXP_DIR/../.." && pwd)"
VENV_PY="$REPO/.venv/bin/python"

BLENDER="${BLENDER:-$("$VENV_PY" "$REPO/tools/fetch_blender.py" --print-path-only)}"
[[ -x "$BLENDER" ]] || { echo "run.sh: no Blender executable; set BLENDER or run make blender" >&2; exit 1; }

mkdir -p "$EXP_DIR/out"
cd "$EXP_DIR" || exit 1
"$BLENDER" -b --factory-startup --python-exit-code 1 --python probe_blender.py -- results.json \
  > "out/run.log" 2>&1
code=$?
cat "out/run.log" | grep -E "X-COLOUR|Traceback|Error" || true
exit $code
