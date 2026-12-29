# Export one sheet on the CPU

Start with the [Linux quick start](../README.md#prepare-the-reader). Its stand-in accepts only the generated 49 × 33 packet at `--k 1`. Two arithmetic requests give 1,617 supported pixels and hits `[0,1617]`, with flipped first. This checks the handoff without loading weights. Model mode has additional dependencies.

## Run the CPU model

Continue in the **same Bash session** with `E`, `P`, `PY`, `NODE`, `CORE` and `WORK` from the successful quick start. Check the [Python packages and optional tested graph](GUARDS.md#cpu-model-requirements). Replace the first two values below with your authorized graph's absolute path and its independently verified digest. Quote paths containing spaces.

Run the entire block. It reuses the generated input, creates a separate model job and verdict, then checks the exported pair. All three new paths must be absent.

~~~bash
GRAPH=/absolute/path/to/graph.onnx
GRAPH_SHA256=REPLACE_WITH_64_LOWERCASE_HEX_DIGITS
(
  set -euC
  JOB="$WORK/model"
  SEAL="$WORK/model-verdict.json"
  "$PY" -I -B "$E/host/inktab.py" model \
    --node "$NODE" --kit "$E/kit" --core "$CORE" \
    --mesh "$P/mesh" --blocks "$P/blocks" --volume "$P/volume.json" \
    --graph "$GRAPH" --graph-sha256 "$GRAPH_SHA256" \
    --k 1 --max-calls 2 --timeout 180 --job "$JOB" > "$SEAL" &&
  "$PY" -I -B -S "$E/consumer/open_export.py" \
    --job "$JOB" --seal "$SEAL" --graph-sha256 "$GRAPH_SHA256" \
    --x 10 --y 12 --html "$WORK/model-comparison.html"
)
~~~

Require exit zero. Expect the review to show `mode` = `model`, two calls and 1,617 supported pixels. Open `$WORK/model-comparison.html` locally to inspect (10, 12). The tested graph put mesh order first on this generated sheet. Other graphs can give different results. This example establishes neither accuracy nor equivalence between models.

After the subshell exits, `JOB` still points to the stand-in. To reopen the model job, use `$WORK/model`, `$WORK/model-verdict.json` and the same trusted graph digest.

## Use another sheet

Reserve `P` for the quick start. Set `MESH` to the [complete original mesh directory](GUARDS.md#mesh-and-blocks), `CT` to the [prepared volume selection](../volume/README.md) and `K` to 1, 5 or 7. Confirm the level, axes and origin match. Replace the corresponding options together with `--mesh "$MESH" --blocks "$CT/blocks" --volume "$CT/volume.json" --k "$K"`. Supply each option once. Choose an in-bounds point and fresh job, verdict and HTML paths.

For each output edge L, count `1 + ceil(max(0, L − 256) / 128)` origins. Set `--max-calls` to at least twice the product of the two counts and k. The cap must be positive, even and below 2³¹. One origin needs 2 calls budgeted at k = 1, 10 at k = 5 or 14 at k = 7. The default is 2. A 385 × 385 sheet at k = 5 needs 90. A blank ends that origin's shifts early. Each supported window uses two calls.

`--timeout` accepts 1–86,400 seconds and defaults to 180. Raising it leaves both [90-second limits](GUARDS.md#if-a-run-stops) unchanged.

## Confirm completion

Require host exit zero and retain its single stdout verdict outside the job. Keep stderr separate. A failed run can leave an empty verdict or even a completed file. Never reconstruct a missing verdict.

[Open export](../consumer/README.md) checks the verdict against the exact completion bytes, job ID, mode, exit flags, exchange, receipt and pins, then reads both PNGs and the CSV. For model mode supply the trusted digest. For the stand-in use its own verdict and `--standin`. Retain the trusted graph digest separately. The v2 ledger records the sender’s graph identity. A v1 ledger carries no predictor identity.

In `completed.json`, `artifact.files.directory` locates the three files and `artifact.files.primaryName` names the selected map. Equal hit counts select mesh order. A `no-support` result supplies no directional evidence. Preserve failed attempts and diagnose them before starting a fresh job.

