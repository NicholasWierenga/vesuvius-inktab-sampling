#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Run via Bash. All generated files stay in the newly claimed directory.
set -euo pipefail
umask 077
fail() { printf '%s\n' "$1" >&2
  exit 2
}
[[ $# == 3 ]] || fail 'Usage: bash example.sh NODE CORE NEW_RUN_DIR'
NODE=$1
CORE=$2
RUN=$3
KIT=$(cd -P -- "$(dirname -- "$0")" && pwd -P)
for path in "$KIT" "$NODE" "$CORE" "$RUN"; do
  [[ $path == /* && $path != */ && $path != *','* && $path != *'?'* &&
     $path != *'*'* && $path != *[[:cntrl:]]* ]] || fail 'Use direct absolute paths.'
done
[[ -x $NODE && -f $NODE && -f $CORE && ! -L $CORE && ! -L $NODE &&
   -z ${NODE_OPTIONS-} && -z ${NODE_PATH-} ]] || fail 'Check the runtime and reader.'
PARENT=$(cd -P -- "$(dirname -- "$RUN")" && pwd -P)
[[ $PARENT == "$(dirname -- "$RUN")" && $PARENT != / &&
   $RUN != "$KIT" && $RUN != "$KIT/"* ]] || fail 'Use an existing private parent outside the kit.'
mkdir -m 700 -- "$RUN" || fail 'A fresh example directory is required.'

BASE=("$NODE" --permission --no-addons --allow-fs-read="$KIT" --allow-fs-read="$RUN")
WRITE=("--allow-fs-write=$RUN")
CLI=("--allow-fs-read=$CORE" "$KIT/desktop/cli.mjs")
MESH="$RUN/mesh"
output=$("${BASE[@]}" "${WRITE[@]}" "$KIT/example/phantom.mjs" "$RUN" 2>&1) ||
  fail 'Example input creation failed.'
[[ -z $output ]] || fail 'Unexpected generator diagnostic.'
plan=$("${BASE[@]}" "${WRITE[@]}" "${CLI[@]}" plan "$CORE" "$MESH" \
  64 128 128 9 11 103 67 "$RUN/request" 2>&1) || fail 'Example planning failed.'
render=$("${BASE[@]}" "${WRITE[@]}" "${CLI[@]}" render "$CORE" "$MESH" \
  "$RUN/request/request.json" "$RUN/cubes/cubes.txt" "$RUN/result" 2>&1) ||
  fail 'Example deck generation failed.'
"${BASE[@]}" "$KIT/example/confirm.mjs" "$RUN" "$plan" "$render"
