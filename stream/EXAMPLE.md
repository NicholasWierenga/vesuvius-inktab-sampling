# Inspect a generated sheet

Follow the [Linux requirements](BUILD.md#requirements), [reader preparation](../export/README.md#prepare-the-reader) and [source verification](VALIDATOR.md). Keep `ROOT`, `PY`, `NODE`, `CORE`, `WORK` and `SOURCES_SHA256` in the same Bash session. If the reader is already prepared, set these explicitly. Use absolute physical paths and an existing private writable directory for `WORK` outside the checkout. This generated raw example needs no scan, model or compression plugin.

## 1. Run the complete example

The command creates a fresh private directory under `HOME` and builds the tools there. If needed, set `BUILD_PARENT` to an existing, writable absolute directory on a filesystem that permits execution. Keep it outside the checkout. Supervise the whole process tree.

```bash
unset PARENT DEMO
: "${ROOT:?Set ROOT}" "${PY:?Set PY}" "${NODE:?Set NODE}" "${CORE:?Set CORE}" \
  "${WORK:?Set WORK}" "${SOURCES_SHA256:?Set SOURCES_SHA256}" &&
  [[ $ROOT == /* && $PY == /* && $NODE == /* && $CORE == /* &&
     $WORK == /* && $WORK != / && -d $WORK && -w $WORK && -x $WORK &&
     $(realpath -e -- "$WORK") == "$WORK" ]] &&
  : "${BUILD_PARENT:-${HOME:?Set HOME or BUILD_PARENT}}" &&
  [[ ${BUILD_PARENT:-$HOME} == /* && -w ${BUILD_PARENT:-$HOME} && -x ${BUILD_PARENT:-$HOME} ]] &&
  PARENT=$(mktemp -d "${BUILD_PARENT:-$HOME}/inktab.XXXXXXXX") &&
  DEMO="$PARENT/demo" &&
  bash "$ROOT/stream/demo.sh" "$PY" "$NODE" "$CORE" "$DEMO" "$SOURCES_SHA256"
```

Require exit zero, empty stderr, clean shutdown and exactly this line.

```json
{"bytes":69674,"deckSha256":"610c2ce4783d4569a24ccb5293b3214d7538b25392d84deebd0329e51938aae9","matched":true,"supported":3589}
```

The [runner](demo.sh) verifies sources, builds into `$DEMO/binset`, and creates `$DEMO/input/job.json`. The job records the new build digest and `packetSha256: null`. It contains no prior plan or expected answer. The entry’s original reply is `$DEMO/stdout.json`, the receipt is `$DEMO/result/verified.json` and the deck is **`$DEMO/result/result/inspection/deck.itd`**. Both `result` components are intentional.

## 2. Understand the check

The [file checker](check_result.py) reopens the six result files and checks them against the job and saved reply. It cannot recover a past exit status. The separate [example reference](reference.py) has no project imports. It reconstructs the knot positions, four required block addresses, depth masks and expected packet digest. It checks the header, checksum, support mask and every byte of all 17 layers. The wrapper then compares the deck hash with the [published answer](../workflow/README.md#try-a-generated-volume).

For the 73 × 53 rectangle, three blocks hold increasing values and the fourth is indexed fill. The lower-right 28 × 10 pixels are unsupported. In the [local viewer](../inspect/viewer.html), pin parent X 11, Y 13 and press `0`. Expect 63, then 64 after pressing `]`. These checks cover this generated raw example only.

## 3. Optional manual route

Use this instead of step 1 when you already have a verified [streaming build](BUILD.md) with `BIN` and `BUILD_SHA256`. Use fresh private paths. Keep the generated inputs stationary. Run the [generator](example.py) and compare its `jobSha256` to the second line before continuing.

```bash
unset JOB JOB_SHA256 NEW_DIR
: "${ROOT:?Set ROOT}" "${PY:?Set PY}" "${NODE:?Set NODE}" "${CORE:?Set CORE}" \
  "${WORK:?Set WORK}" "${SOURCES_SHA256:?Set SOURCES_SHA256}" &&
  [[ $ROOT == /* && $PY == /* && $NODE == /* && $CORE == /* &&
     $WORK == /* && $WORK != / && -d $WORK && -w $WORK && -x $WORK &&
     $(realpath -e -- "$WORK") == "$WORK" ]] &&
  : "${BIN:?Set BIN}" "${BUILD_SHA256:?Set BUILD_SHA256}" &&
  JOB="$WORK/stream-input/job.json" &&
  NEW_DIR="$WORK/stream-result" &&
  "$PY" -I -B -S "$ROOT/stream/example.py" "$WORK/stream-input" "$BUILD_SHA256" &&
  JOB_SHA256=$(sha256sum < "$JOB") &&
  JOB_SHA256=${JOB_SHA256%% *} &&
  printf '%s\n' "$JOB_SHA256"
```

Require exit zero, empty stderr and `created: true`. Run the streaming entry and both checks. Keep the captures outside `NEW_DIR`.

```bash
: "${ROOT:?Set ROOT}" "${PY:?Set PY}" "${NODE:?Set NODE}" "${CORE:?Set CORE}" \
  "${WORK:?Set WORK}" "${SOURCES_SHA256:?Set SOURCES_SHA256}" &&
  [[ $ROOT == /* && $PY == /* && $NODE == /* && $CORE == /* &&
     $WORK == /* && $WORK != / && -d $WORK && -w $WORK && -x $WORK &&
     $(realpath -e -- "$WORK") == "$WORK" ]] &&
  : "${BIN:?Set BIN}" "${BUILD_SHA256:?Set BUILD_SHA256}" \
    "${JOB:?Create the job}" "${JOB_SHA256:?Hash the job}" "${NEW_DIR:?Set NEW_DIR}" &&
(
  umask 077
  set -o noclobber
  STDOUT="$WORK/example.stdout.json"
  STDERR="$WORK/example.stderr"
  [[ ! -e "$STDOUT" && ! -L "$STDOUT" && ! -e "$STDERR" && ! -L "$STDERR" ]] &&
  "$PY" -I -B -S "$ROOT/entry/run.py" local "$NODE" "$CORE" \
    "$JOB" "$JOB_SHA256" "$NEW_DIR" "$BIN" >"$STDOUT" 2>"$STDERR" &&
  test -f "$STDERR" && test ! -s "$STDERR" &&
  cat "$STDOUT" &&
  "$PY" -I -B -S "$ROOT/stream/check_result.py" "$JOB" "$JOB_SHA256" "$STDOUT" "$NEW_DIR" &&
  "$PY" -I -B -S "$ROOT/stream/reference.py" "$NEW_DIR" &&
  sha256sum -- "$NEW_DIR/verified.json" "$NEW_DIR/result/inspection/deck.itd"
)
```

Require clean shutdown, no diagnostics and five lines. The first must show `complete: true` and `mode: "direct"`, the second `checked: true` and the third the exact line in step 1. All three must agree on `bytes`, `supported` and `deckSha256`. Compare lines four and five with the first line’s `verifiedSha256` and `deckSha256`, respectively.

On any failure or mismatch, [withhold the whole attempt](REFUSAL.md). Preserve its files and choose fresh paths after correcting the cause.
