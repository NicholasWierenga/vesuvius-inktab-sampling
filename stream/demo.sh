#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Run from a trusted checkout in a bounded Linux process scope.
set -euo pipefail
umask 077
set -o noclobber
fail() {
    printf 'Demo stopped at %s. Withhold all files from this attempt.\n' "$1" >&2
    exit 1
}
if (( $# != 5 )); then
    printf 'Usage: bash stream/demo.sh PY NODE CORE NEW_DEMO_DIR SOURCES_SHA256\n' >&2
    exit 2
fi
PY=$1 NODE=$2 CORE=$3 DEMO=$4 PIN=$5
ROOT=$(CDPATH= cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
[[ $PIN =~ ^[0-9a-f]{64}$ && $PY == /* && -x $PY &&
   $NODE == /* && -x $NODE && $CORE == /* && -f $CORE ]] || fail inputs
[[ $DEMO == /* && $DEMO != "$ROOT" && $DEMO != "$ROOT/"* &&
   ! -e $DEMO && ! -L $DEMO && $(realpath -m -- "$DEMO") == "$DEMO" ]] || fail destination
# No parent creation, reuse, downloads, repairs or implicit retries.
mkdir -m 700 -- "$DEMO" || fail destination

step() {
    local name=$1
    shift
    "$PY" -I -B -S "$@" >"$DEMO/$name.json" 2>"$DEMO/$name.err" || fail "$name"
    [[ -s $DEMO/$name.json && -f $DEMO/$name.err && ! -s $DEMO/$name.err ]] || fail "$name"
}
expect() {
    printf '%s\n' "$2" | cmp -s - "$DEMO/$1.json" || fail "$1 receipt"
}
digest() {
    local out
    out=$(sha256sum < "$1") || return 1
    printf '%s\n' "${out%% *}"
}

step source "$ROOT/stream/verify_release.py" "$PIN"
expect source '{"ok":true,"files":89,"pythonFiles":47,"sourcesSha256":"'"$PIN"'"}'

BIN="$DEMO/binset"
step build "$ROOT/entry/build.py" "$BIN"
BUILD_SHA=$(digest "$BIN/build.json") || fail 'build hash'
expect build '{"buildSha256":"'"$BUILD_SHA"'","built":true}'

JOB="$DEMO/input/job.json"
step example "$ROOT/stream/example.py" "$DEMO/input" "$BUILD_SHA"
JOB_SHA=$(digest "$JOB") || fail 'job hash'
expect example '{"created":true,"jobSha256":"'"$JOB_SHA"'"}'

OUT="$DEMO/result"
step stdout "$ROOT/entry/run.py" local "$NODE" "$CORE" "$JOB" "$JOB_SHA" "$OUT" "$BIN"
step check "$ROOT/stream/check_result.py" "$JOB" "$JOB_SHA" "$DEMO/stdout.json" "$OUT"

# Only the generated comparison uses the published answer. No expectation
# is passed to the inspector, whose checked deck already exists.
step reference "$ROOT/stream/reference.py" "$OUT"
HASH=$(digest "$OUT/result/inspection/deck.itd") || fail 'deck hash'
[[ $HASH == 610c2ce4783d4569a24ccb5293b3214d7538b25392d84deebd0329e51938aae9 ]] || fail 'published example'
expect check '{"bytes":69674,"checked":true,"deckSha256":"'"$HASH"'","supported":3589}'
expect reference '{"bytes":69674,"deckSha256":"'"$HASH"'","matched":true,"supported":3589}'
cat -- "$DEMO/reference.json"
