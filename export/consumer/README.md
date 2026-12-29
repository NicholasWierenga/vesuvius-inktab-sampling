# Reopen an InkTab export

Have a ledger, three files and a trusted digest? [Open the copy](#open-a-transferred-pair).

**Check the source before interpreting scores.** The stand-in and different ONNX graphs share the `argus-v3` label in filenames and CSV.

## Check the original job

Require [host exit zero](../host/README.md#confirm-completion). Keep the original stdout verdict outside the job, separate from stderr. Record the exit status independently. The reader cannot reconstruct it.

Continue in the [Linux quick-start shell](../README.md). Omit `--ledger` for local use only or `--html` to skip the page.

~~~bash
"$PY" -I -B -S "$E/consumer/open_export.py" \
  --job "$WORK/standin" --seal "$WORK/verdict.json" --standin \
  --x 10 --y 12 --html "$WORK/checked-point.html" \
  --ledger "$WORK/checked-ledger.json"
~~~

For the [CPU model example](../host/README.md#run-the-cpu-model), change **all three** job options to `--job "$WORK/model" --seal "$WORK/model-verdict.json" --graph-sha256 "$GRAPH_SHA256"`. Choose fresh output names. After the model subshell ends, `JOB` and `PIN` still refer to the stand-in.

In a new shell, set `PY` to the Python 3.12 executable, `E` to the installed `export` directory and `WORK` to the private workspace. Use the matching reader installation and canonical absolute paths without links. Keep the original job at its recorded path. **Never add files anywhere inside it.** Even a page from a secondary reader can invalidate the next check. Write only to unused paths in existing private directories outside the job.

The reader checks the verdict against the exact `completed.json` bytes, follows the recorded hashes through the plan, terminal, result, `out/receipt.json` and `out/pins.json`, and reads both PNGs and the CSV. The report has `origin` set to `host`.

| Checked source | What the calls mean |
|---|---|
| `standin` | Two synthetic calls. No graph or inference. |
| `model` with zero calls | A graph was configured. No predictions were made. |
| `model` with positive calls | The host reports CPU inference. Match `source.graphSha256` and `source.graphBytes` to your independent graph record. |

Set `GRAPH_SHA256` to the independently verified digest in 64 lowercase hex digits. Check [software, graph and input provenance](../host/GUARDS.md) separately.

## Read the comparison

After reader exit zero, inspect the JSON and open the optional page locally. Count from zero at the upper left, x rightward and y downward. On the 49 × 33 example, (10, 12) gives crop `[2, 4, 17, 17]` in left, top, width, height order. Orange outlines the point. Pale blue means unsupported. Choose any in-bounds point. `--radius` accepts 0–32 and defaults to 8.

**For the stand-in only**, expect 1,617 supported sites, hits `[0, 1617]`, choice `1` and flipped first. The CSV lists `ink_fraction` for mesh order and `reversed_fraction` for flipped. Both use the same support count. A site may count in both. HTML and JSON `samples` show the preferred map first.

Use the larger whole-sheet integer hit count. Five-decimal scores can hide a lead, and gray 42 can fall on either side of the threshold. Ties select mesh order. With `no-support` this is only a convention. A crop cannot confirm ink.

## Open a transferred pair

The original checker’s `--ledger` writes v2. Retain `ledgerSha256` separately with the job ID. `--pin-only` prints just this digest. Share only authorized material. The ledger, report and page can disclose the graph fingerprint.

Copy the ledger and the folder named by `artifact.files.directory` in the verified `completed.json`. Keep both PNG names, CSV name and all bytes intact. You may rename the outer directory and ledger.

On the receiving machine, set `PY` and `E` as above. Set `MAPS` to the copied folder, `LEDGER` to the ledger outside it and `PIN` to the original digest received independently.

~~~bash
"$PY" -I -B -S "$E/consumer/portable/portable.py" open \
  --ready "$MAPS" --ledger "$LEDGER" --pin "$PIN" --x 10 --y 12
~~~

For an expected model add `--graph-sha256 "$GRAPH_SHA256"`. It requires a matching v2 model, including a configured graph with zero calls. With v2, `origin` is `sender`. Compare `source` and the decision with what you expected. The pin binds a sender’s statement to the pair. It cannot independently prove execution or identify a unique run.

Legacy v1 and direct `review.py` checks show `origin` as `unavailable`. They verify the pair only. The separate `portable.py save` command creates v1. A v1 reader cannot open v2.

**Withhold results on any failure.** Require exit zero before using any files or report. A late failure may leave a folder, page or ledger. Preserve the attempt. Never regenerate a missing pin from suspect files or retry a refused v2 as v1.
