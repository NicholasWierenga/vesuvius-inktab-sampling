# Export and reopen an InkTab map pair on Linux

Generate a 49 × 33 sheet, export both depth orders as PNGs with a score CSV, then compare the same point before and after copying the files. **The walkthrough needs no model, NumPy or npm install.** Its two prediction requests use fixed stand-in arithmetic.

## Prepare the reader

Use little-endian Linux, Bash, native CPython **3.12.3 or 3.12.16** and Node **26.13.1**. Start in this repository’s root. The [builder](build_source.py) needs `prepare.py`, `planner.mjs` and `LICENSE` there. Leave the 12 files in [kit/](kit/) unchanged.

Supply a separate pristine [InkTab checkout at 3d55d7247aa55248738a15c35e01be9cd0f0383a](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a). Preserve LF line endings in **both** checkouts. Use direct executables, including a singly linked file named `node`. Both runtimes must start without inherited library-path settings or warnings on stderr.

Replace the three paths below with canonical absolute local paths. Quote values containing spaces. Avoid links, wildcards and commas. Run the blocks in the same clean Bash session.

~~~bash
set -eu
umask 077
PY=/absolute/path/to/python3.12
NODE=/absolute/path/to/node
INKTAB=/absolute/path/to/inktab
E="$(pwd -P)/export"
WORK=$(mktemp -d /tmp/inktab-export.XXXXXXXX)
printf 'Private workspace %s\n' "$WORK"
"$PY" -I -B "$E/build_source.py" "$INKTAB" "$WORK/prepared"
CORE="$WORK/prepared/js/core.js"
~~~

The builder checks the original reader and notices, then integrates the exact block planner. Both export modes require the **prepared** 45,632-byte core, SHA-256 `b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af`. The internal “Unsupported stock core” check expects this prepared file. Keep its notices with the private build.

## Export the generated sheet

~~~bash
P="$WORK/packet"
JOB="$WORK/standin"
"$PY" -I -B "$E/host/fixture.py" "$P"
"$PY" -I -B "$E/host/inktab.py" standin \
  --node "$NODE" --kit "$E/kit" --core "$CORE" \
  --mesh "$P/mesh" --blocks "$P/blocks" --volume "$P/volume.json" \
  --k 1 --job "$JOB" > "$WORK/verdict.json"
~~~

Continue only after host exit zero. Keep the original stdout verdict separately. On failure, preserve the attempt privately and use a fresh workspace after diagnosis. A `ready` directory can survive a failed export.

## Open and verify in one command

[Open export](consumer/open_export.py) checks the expected mode, verdict and job records, then scans the CSV and both PNGs. Keep all new pages, ledgers and other files **outside the job** so it can be verified again.

~~~bash
PIN=$("$PY" -I -B -S "$E/consumer/open_export.py" --job "$JOB" \
  --seal "$WORK/verdict.json" --standin --x 10 --y 12 \
  --html "$WORK/original.html" --ledger "$WORK/ledger.json" --pin-only)
printf 'Ledger SHA-256 %s\nOpen locally %s\n' "$PIN" "$WORK/original.html"
~~~

Open the printed HTML path locally. Expect a generated stand-in label and the **flipped map first**, with 1,617 hits versus zero in mesh order. The 17 × 17 crops mark column 10, row 12, counting from zero. For the selected file use `artifact.files.primaryName` in `completed.json`.

## Reopen a copy

Keep the printed digest independently with the job ID and sample point, including radius 8. The checked opener writes a v2 ledger with the counts, file identities, mode, call count and, for model jobs, graph digest and size. Keep the original job and verdict private.

~~~bash
READY=("$JOB"/out/inktab-??????/ready)
[[ ${#READY[@]} == 1 && -d ${READY[0]} ]] || exit 1
mkdir "$WORK/copy"
cp -R -- "${READY[0]}" "$WORK/ledger.json" "$WORK/copy/"
"$PY" -I -B -S "$E/consumer/portable/portable.py" open \
  --ready "$WORK/copy/ready" --ledger "$WORK/copy/ledger.json" --pin "$PIN" \
  --x 10 --y 12 --html "$WORK/comparison.html"
printf 'Open verified copy locally %s\n' "$WORK/comparison.html"
~~~

The [copied pair](consumer/README.md) should show the same order and crops. **Sender reports** identifies the source information carried by the ledger. A trusted digest ties that statement to the copy. It cannot independently prove execution. Preserve all three filenames. The lower-level `portable.py save` writes a v1 ledger without source information. Old readers cannot open v2. The graph fingerprint in a v2 report or ledger can identify a model, so check sharing permissions first.

## Optional missing-block check

The checker samples without inference. Try the generated packet, then a separate empty directory to demonstrate an undeclared gap without changing the packet.

~~~bash
CHECK="$E/check-blocks.cjs"
inspect_export_blocks() {
  "$NODE" --permission --no-addons --allow-fs-read="$CHECK" \
    --allow-fs-read="$E/kit" --allow-fs-read="$CORE" \
    --allow-fs-read="$P/mesh" --allow-fs-read="$1" \
    --allow-fs-read="$P/volume.json" "$CHECK" \
    "$CORE" "$P/mesh" "$1" "$P/volume.json" 1
}
inspect_export_blocks "$P/blocks"
mkdir "$WORK/no-blocks"
if inspect_export_blocks "$WORK/no-blocks" 2>"$WORK/missing.json"
then
  exit 1
else
  [[ $? -eq 2 ]]
fi
"$PY" -I -B -S -c '
import json, sys
d = json.load(sys.stdin)
if (d["status"], d["block"], d["modelCalls"]) != ("missing", [0, 0, 0], 0):
    raise SystemExit("Unexpected block diagnostic")
print(json.dumps(d))' < "$WORK/missing.json"
~~~

Expect `readable`, then `missing` at block `[0,0,0]`, both with zero model calls. A generic `refused` does not identify a missing block. The check adds a sampling pass and covers only reached requests.

## Run a model

Continue with the [CPU host guide](host/README.md) for a fresh job using a trusted Argus V3 graph and its [independently verified digest](host/GUARDS.md). On the same generated sheet, a CPU run with the documented INT8 graph gave 1,256 mesh-order hits and 984 flipped hits. These counts illustrate that run only. A configured graph with zero calls performed no inference.

For your own sheet, supply a matching unmasked mesh, [local CT blocks and volume profile](volume/README.md). The reader assembles compatible multi-strip TIFF planes in memory, saving a separate conversion of the three coordinate files.

On generated sheets of 257 × 257 and 1,025 × 257 pixels, the earlier single-strip input check refused both multi-strip meshes. With the current reader, direct multi-strip input and a one-strip repack produced matching prediction transcripts, PNGs and CSVs for each size. The TIFFs were produced by the [Villa TiffWriter](https://github.com/ScrollPrize/villa/blob/c8f498097390750cf514c4029281f332ed863a15/vc_reader/src/cpp/sources/image_write.cpp) directly. The generated coordinates and metadata came from a test program. All four jobs reported zero hits in both directions. These examples do not measure detection accuracy.

Credit to the InkTab authors for the reader and normalization. This AI-assisted export code uses the [repository license](../LICENSE). Respect the separate terms for data and weights.
