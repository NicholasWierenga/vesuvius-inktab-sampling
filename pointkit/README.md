# Export selected InkTab samples as napari Points

Use a previously checked [49f2022 direct streaming result](https://github.com/NicholasWierenga/vesuvius-inktab-sampling/blob/49f2022ce20635f728409925c51a5271702af093/stream/OPERATOR.md). This optional Python command converts chosen parent pixels and signed depths into continuous level-zero Z,Y,X coordinates. It reads the receipt, request, packed geometry and your selections. It never opens a volume, mesh, image, deck or detector.

## Establish the original result

Only use a job with independently verified clean exit, empty diagnostics, complete shutdown and successful saved-result check. Preserve its original entry stdout, accepted job digest and the deck you actually inspected. The command cannot establish these facts. The wrapper's final reference line is different from entry stdout.

Keep these source paths available under `RESULT`. A private read-only subset with the same layout suffices after the original checks.

```text
verified.json
plan/request/request.json
plan/grid.sk20
```

Take `VERIFIED_SHA` and `DECK_SHA` from the trusted entry fields `verifiedSha256` and `deckSha256`. Use the original approved `JOB_SHA`. Require lowercase SHA-256 in each case. Compare the particular inspected deck's bytes against `DECK_SHA` independently. A digest recomputed from untrusted files alone establishes no authority.

## Select points

In the [viewer](https://github.com/NicholasWierenga/vesuvius-inktab-sampling/blob/49f2022ce20635f728409925c51a5271702af093/inspect/viewer.html), pin a location with a click or **Go**. Transcribe X, Y and depth from the active probe line under the profile. Draft edit fields may differ. Copy the **parent** X and Y as shown. They already include the crop origin. Do not add it again or use screen coordinates. A zero-based mesh knot number is not a parent pixel.

Each selection is `[parentX, parentY, signedDepth]`. Layer 1 means −8, layer 9 means 0 and layer 17 means +8. Use JSON integers, writing 1 for +1. Repeated selections are kept in the supplied order. An invalid or unprojectable selection refuses the entire batch. A valid but mistyped coordinate cannot be detected automatically.

## Export

Use trusted CPython 3.12 or later. The export uses the standard library only. Set `KIT`, `RESULT` and `WORK` to physical absolute paths. Use a fresh private directory for `WORK` outside the software and result. In this Bash example, replace the illustrative triples with your actual checked selections before running. Set the three trusted digests first. The example uses Bash and a trusted directory with single-link files and no symlinks.

```bash
set -eu
umask 077
set -o noclobber
: "${KIT:?}" "${RESULT:?}" "${WORK:?}" "${VERIFIED_SHA:?}" "${DECK_SHA:?}" "${JOB_SHA:?}"
cat > "$WORK/picks.json" <<JSON
{
  "verifiedSha256": "$VERIFIED_SHA",
  "deckSha256": "$DECK_SHA",
  "jobSha256": "$JOB_SHA",
  "points": [[40, 25, 0], [41, 25, -3], [41, 25, 2]]
}
JSON
python3.12 -I -B -S "$KIT/points.py" "$RESULT" "$VERIFIED_SHA" \
  "$WORK/picks.json" "$WORK/markers.csv" --checked \
  >"$WORK/export.json" 2>"$WORK/export.err"
test ! -s "$WORK/export.err"
cat "$WORK/export.json"
```

`--checked` confirms that you verified the original result. Use 1–4,096 triples, UTF-8 without a BOM and at most 256 KiB. Require successful exit, empty stderr, complete shutdown and a single `extracted:true` reply. Match the point count and original identities. Compare `selectionsSha256` with the exact selection file you intended. Preserve the approved `csvSha256` independently. A file left behind after failure is unusable. Use a fresh destination after correcting the error.

The command verifies the receipt, request and grid, then replays all Float32 rays and their validity mask before writing. For each pick it checks the four geometry corners, a nonzero direction, level-zero scan bounds and a planned block at that signed depth for each contributing trilinear neighbor. A zero-intensity site can still be geometrically valid. A contributing block can be fill. The tool cannot tell whether even one of the 17 samples is nonzero.

## Check the CSV

Each row is one sample center. With position P and stored step N, the position is P + signedDepth × N. The file uses fractional **Z, Y, X**, in that order. Keep the original blended step. Do not normalize it. Only an untransformed level-zero Z,Y,X array in the same registration accepts these coordinates directly. Cropped, scaled, transposed or differently registered displays require their own verified mapping. These are voxel indices with no physical units attached.

The [napari built-in reader](https://github.com/napari/napari/blob/v0.6.6/src/napari_builtins/io/_read.py#L276-L310) drops the CSV index. Check the original bytes as well as the loaded positions. The optional headless check below targets an existing trusted napari 0.6.6 environment. It uses the built-in CSV reader without launching a viewer. Set `CSV_SHA` to the separately saved export reply’s `csvSha256`. Keep the source and file stationary.

```bash
"$NAPARI_PY" -I -B - "$KIT" "$WORK/markers.csv" "$CSV_SHA" <<'PY'
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
import sys
if version("napari") != "0.6.6":
    raise ValueError("expected napari 0.6.6 for this check")
folder, path = map(Path, sys.argv[1:3])
pin = sys.argv[3]
if not 0 < path.stat().st_size <= 2 << 20:
    raise ValueError("unexpected CSV size")
raw = path.read_bytes()
if sha256(raw).hexdigest() != pin:
    raise ValueError("CSV changed")
sys.path.insert(0, str(folder))
from points_csv import verify_csv
from napari_builtins.io import csv_to_layer_data
layer = csv_to_layer_data(str(path), require_type="points")
verify_csv(raw, pin, layer)
if path.read_bytes() != raw:
    raise ValueError("CSV changed during import")
print("Verified points", len(layer[0]))
PY
```

Keep the files private. Properties carry parent X,Y, signed depth, step X,Y,Z, the number of distinct contributing blocks and five tagged identities for the receipt, deck, job, request and grid. A contributing block may be indexed fill. These tags cannot decide whether the intended deck was in view. Read [alternatives and limitations](ALTERNATIVES.md) before interpreting coordinates. The original code uses the [MIT license](LICENSE). No reader, input material or registration data is bundled.
