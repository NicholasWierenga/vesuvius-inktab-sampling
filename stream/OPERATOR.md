# Register and check a local inspection

Use this experimental command for one [17-layer CT deck](../inspect/FORMAT.md). It plans from the registered mesh and streams decoded blocks to the renderer, which keeps them in memory. The [ordinary workflow](../workflow/README.md) is preferable when you need the decoded files for reuse or diagnosis. This guide describes a developer interface. The supplied check uses generated inputs. The distribution includes no scan, labels, model or prepared reader.

## Prepare a new job

Continue in the same Bash session after [reader preparation](../export/README.md#prepare-the-reader) and [source verification](VALIDATOR.md). Keep `ROOT`, `PY`, `NODE`, `CORE`, `WORK` and `SOURCES_SHA256`. With a separately prepared reader, start at the checkout root, set `PY`, `NODE` and `CORE` to their trusted absolute paths and set `WORK` to an existing private directory outside the checkout and inputs. Use the same source verification step. No shell exports are needed.

Use `BIN` and `BUILD_SHA256` from the [streaming build](BUILD.md). The ordinary inspector has a different receipt. **If you built through the one-command demo instead**, its shell variables are local to the script. Set `DEMO` to the successful demo directory and recover the two values in your current shell.

```bash
unset BIN BUILD_SHA256
: "${DEMO:?Set DEMO to the successful demo directory}" &&
  digest=$(sha256sum < "$DEMO/binset/build.json") &&
  digest=${digest%% *} &&
  printf '{"buildSha256":"%s","built":true}\n' "$digest" | cmp -s - "$DEMO/build.json" &&
  BIN="$DEMO/binset" &&
  BUILD_SHA256=$digest &&
  printf '%s\n' "$BUILD_SHA256"
```

For demo reuse, require exit zero and a printed digest matching `buildSha256` in `$DEMO/result/verified.json`. Keep the complete `IBP1-build-v2` tree unchanged.

Use a copy of the [generated job](EXAMPLE.md) as a template. The one-command demo leaves the original at `$DEMO/input/job.json` and the manual example uses `$WORK/stream-input/job.json`. Leave the original untouched. Save a new UTF-8 file at `$WORK/direct-job.json` and replace all example paths, identities, dimensions and coordinates. Review the [13 required fields](../workflow/contract.py) below. Use integers, lowercase SHA-256 digests and at most 64 KiB.

| Fields | Required values |
| --- | --- |
| `format`, `mode` | `"local-inspect-v1"`, `"direct"` |
| `step`, `sign`, `shift` | `20`, `1`, `0` |
| `meshPath`, `meshSha256` | Absolute mesh directory and an object mapping each of `meta.json`, `x.tif`, `y.tif`, `z.tif` to its file digest. |
| `groupPath`, `group` | Absolute volume group root and an object with `name` equal to the directory basename, `groupSha256` for `zarr.json`, `arraySha256` for `0/zarr.json` and `codec` equal to `"raw"` or `"vc-delta3d"`. |
| `shape` | Full level-zero voxel counts `[Z,Y,X]`, each 1–262,144. |
| `target` | Object with `x` right and `y` down from the zero-based parent pixel origin, and `width`, `height` each 1–1,536. The rectangle must fit. Each parent axis has `1 + 20 × (knots − 1)` pixels. |
| `buildSha256` | Verified `BUILD_SHA256` of `$BIN/build.json`. |
| `packetSha256` | Independently trusted [packet digest](../workflow/README.md#register-your-own-inputs) for this request, or JSON `null` if unavailable. If a trusted digest fails, stop. Never replace it with `null`. |

Set `MESH` and `GROUP` to the approved, non-nested directories. Compare the file hashes with trusted records before finalizing the job.

```bash
: "${MESH:?Set MESH}" "${GROUP:?Set GROUP}" "${BIN:?Set BIN}" &&
  sha256sum -- "$MESH/meta.json" "$MESH/x.tif" "$MESH/y.tif" "$MESH/z.tif" \
    "$GROUP/zarr.json" "$GROUP/0/zarr.json" "$BIN/build.json"
```

Verify volume identity, origin, axes, alignment and winding independently. Use stationary, read-only inputs at canonical absolute paths without links. The [unmasked four-file mesh](../inspect/native/README.md#limits-and-trust) needs matching Float32 grids and scale `0.05` or `[0.05,0.05]`. Metadata is limited to 64 KiB. Combined files and decoded XYZ must each fit 96 MiB. Never remove masks or sidecars to qualify.

Use the [supported local OME-Zarr v3 profile](../workflow/README.md#register-your-own-inputs) with level-zero uint8 voxels, 64³ cubes and 1024³ shards. Raw needs no plugin. The optional compressed path requires the fast predictor and quantization 1. For stored compressed blocks the producer’s `"$PY" -I -B` environment must already provide trusted `vc-delta3d==0.3.2`, distribution metadata and native dependencies. Retain the virtual environment’s executable path. A request can select at most 6,144 cubes, 64 shards and 3 GiB of encoded bodies.

## Run and check

Reserve fresh paths in private storage outside the checkout, inputs and build. Keep both captures outside `NEW_DIR`. Supervise the entire process tree.

```bash
: "${ROOT:?Set ROOT}" "${WORK:?Set WORK}" "${PY:?Set PY}" "${NODE:?Set NODE}" \
  "${CORE:?Set CORE}" "${BIN:?Set BIN}" "${BUILD_SHA256:?Check the build}" \
  "${SOURCES_SHA256:?Verify the checkout}" &&
  [[ $WORK == /* && $WORK != / && -d "$WORK" && $(realpath -e -- "$WORK") == "$WORK" ]] &&
  JOB="$WORK/direct-job.json" NEW_DIR="$WORK/direct-out" &&
  STDOUT="$WORK/stream.json" STDERR="$WORK/stream.stderr" &&
  JOB_SHA256=$(sha256sum < "$JOB") &&
  JOB_SHA256=${JOB_SHA256%% *} &&
  (
    umask 077
    set -o noclobber
    [[ ! -e "$STDOUT" && ! -L "$STDOUT" && ! -e "$STDERR" && ! -L "$STDERR" ]] &&
    "$PY" -I -B -S "$ROOT/entry/run.py" local "$NODE" "$CORE" \
      "$JOB" "$JOB_SHA256" "$NEW_DIR" "$BIN" >"$STDOUT" 2>"$STDERR" &&
    test -f "$STDERR" && test ! -s "$STDERR" &&
    cat "$STDOUT" &&
    "$PY" -I -B -S "$ROOT/stream/check_result.py" \
      "$JOB" "$JOB_SHA256" "$STDOUT" "$NEW_DIR" &&
    sha256sum -- "$NEW_DIR/verified.json" "$NEW_DIR/result/inspection/deck.itd"
  )
```

Require exit zero, empty diagnostics and clean shutdown. The [checker](check_result.py) cannot recover the original process status. A deck can survive a failed run.

1. Expect the runner’s `complete: true`, `mode: "direct"`, then the checker’s `checked: true`. Both lines must agree on `bytes`, `supported` and `deckSha256`.
2. Compare the final two hashes with the runner’s `verifiedSha256` and `deckSha256` respectively. In `verified.json`, check `jobSha256`, `buildSha256` and `sourcesSha256` against your original digests.
3. If any check fails, [withhold the entire directory](REFUSAL.md). Only an index in a present shard can declare a fill. A missing required shard stops the job. With `preboundPacket: false`, `producer.packetSha256` records the observed packet without proving freshness.

Keep results private. Open `result/inspection/deck.itd` in the [local viewer](../inspect/viewer.html) only after verification. Support means that at least one of 17 rounded samples is nonzero. It cannot identify ink.
