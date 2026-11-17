#!/usr/bin/env bash
# Experiment 023: one showcase render of a diag-src variant (mode painterly-cycles) into test-builds/look-6a1a221/showcase023.
# usage: run_showcase023.sh <scene> <variant> <seed> <passes> [ENV=val ...]
# The diag-src extension zip is named by $SCR_ZIP_FILE (default: the file written by the 023 setup).
PY=/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin/.venv/bin/python
OUT=/scratch/code/little-puzzles/43-blender-smallpaint/test-builds/look-6a1a221/showcase023
HERE="$(cd "$(dirname "$0")" && pwd)"
ZIPF=${SCR_ZIP_FILE:?set SCR_ZIP_FILE to a file holding the diag-src zip path}
scene=$1; var=$2; seed=$3; passes=$4; shift 4
mkdir -p "$OUT"
f=$(printf "%s/%s__%s__s%02d__p%d.png" "$OUT" "$scene" "$var" "$seed" "$passes")
[ -f "${f%.png}.npy" ] && { echo "skip $f"; exit 0; }
env SHOWCASE_ZIP_PATH_FILE="$ZIPF" "$@" $PY -I "$HERE/showcase_seeded.py" "$scene" painterly-cycles \
  --passes "$passes" --samples 64 --seed "$seed" --out "$f" | grep -v '^showcase: stats'
echo "done showcase $scene $var seed $seed passes $passes"
