# InkTab operator kit

Build a separate InkTab copy that requests the full sampling neighborhood, keeps the latest segment choice, and excludes interrupted sheets from scores and exports. The source kit contains no upstream application, scan or model. Keep the entire kit together.

**Need Reader V5 or the direct reference planner?** Use the [root sampler](../README.md), which keeps the upstream interface and can copy matching optional V5 assets. The operator build uses the exact planner and omits optional V5 assets. It reuses six pinned files from the repository root, including `prepare.py`, `LICENSE`, `comparison.html`, `planner.mjs`, `strict-index.js` and `SPLICES.json`. Keep the whole repository together.

## Build a separate folder

Use Python 3.10 or newer. The builder uses the standard library and runs offline. Obtain a clean local copy of [InkTab at the supported revision](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a). Its root must contain `index.html`, `LICENSE`, `js/app.js`, `js/core.js` and `js/reader-v5.js`. Input checks allow CRLF line endings.

Start **every command in the parent of the repository**. Use a short, writable local folder containing `./vesuvius-inktab-sampling` and the clean upstream folder `./inktab` side by side. Leave `./run-ordinary` and `./run-strict` absent. Keep all upstream copies, outputs, downloads and scratch folders outside the repository. Treat the assembled copies as private working files.

```sh
python -I -B "./vesuvius-inktab-sampling/operator/build.py" "./inktab" "./run-ordinary"
python -I -B "./vesuvius-inktab-sampling/operator/build.py" --verify "./run-ordinary"
```

The default is ordinary mode. To build a strict copy, use a second fresh destination.

```sh
python -I -B "./vesuvius-inktab-sampling/operator/build.py" "./inktab" "./run-strict" --strict-index
python -I -B "./vesuvius-inktab-sampling/operator/build.py" --verify "./run-strict" --strict-index
```

Both steps should report nine verified files. On Windows you can substitute `py -3` for `python` if the Python launcher is available. Check `$LASTEXITCODE` in PowerShell after each step. A successful command returns zero.

Use ordinary, single-link files in local folders without symlinks or junctions. Choose a destination that does not yet exist, even as an empty folder. Keep the folders unchanged during the build. Do not use a partial output. If you verified with the wrong mode, repeat verification with the matching flag. For a failed build or an `INCOMPLETE` marker, leave that output aside and choose another new destination after resolving the issue.

Keep the nine files together. Verification expects the five paths above plus `comparison.html`, `selection.json`, `PLANNER-LICENSE.txt` and `js/original.js`. Keep `app.js` and `core.js` from the same build. The original reader is for comparison only. Start from a clean upstream source. Extra input files are ignored. **Reader V5 is unavailable** despite its script and menu entry.

**Trying [depth reuse](../tail/README.md)?** Keep this complete ordinary build as the baseline. The separate six-file copy has its own verifier and `fast-tail.json`. Use the original nine-file ordinary directory for the segment-selection and Stop witness.

## Choose how to handle missing data

Both modes request all in-volume blocks contributing to each finite trilinear sample. Both refuse a missing body for a listed block.

* **Ordinary** preserves upstream handling of missing shard indices. An unavailable index can look empty and stay cached. Check access and reopen the app before retrying a suspicious blank.
* **Strict** requires readable indices for every touched shard. It checks the supported layout, index checksum and block lengths. Explicit empty entries remain fill. An intentionally absent whole shard can stop a sheet. Investigate before drawing conclusions.

Use a stable, matching full-resolution scan. Neither mode registers the mesh or verifies source accuracy.

## Check the copy and run

Open `./run-ordinary/comparison.html` in the new output folder for the offline sampling example. In strict mode use `./run-strict/comparison.html`. The root template lacks the prepared reader scripts. Compare the first sample in all 17 layers. **Uniform** should change 150 to 200. **One block** should change 0 to 50 and restore support. **Empty** should stay zero with no support. This generated example checks sampling only.

Open `./run-ordinary/index.html` or `./run-strict/index.html` for the full app. It needs network access and a WebGPU-capable browser such as current Chrome or Edge. Even a local mesh uses remote resources.

In `index.html`, select a source. For **Published segments**, wait for the current scroll’s list and confirm the segment, even after switching back to a previous scroll. For local meshes select `x.tif`, `y.tif`, `z.tif` and `meta.json` together. Confirm the intended volume, model and depth before **Find ink**.

**Stop** lets ongoing work settle. Completed sheets remain eligible. Interrupted previews have no score row. Save wanted files before starting another run.

## Keep each run’s exports together

1. Create a fresh download folder outside the repository and builds for each run, even for a retry. Different sheets can produce identical filenames across runs.
2. Wait for the run to settle. Save the final CSV and wanted PNGs together before starting over. Keep earlier snapshots separate. If you restart from scratch, use the final complete CSV by itself. Combining snapshots can count a completed sheet twice even after removing identical rows.
3. Import the CSV by header with support for quoted commas, doubled quotes and embedded line breaks. Keep `id` and `shifts` as text.
4. Within that folder, match `sheet3` in a PNG name to `sheet_index` 3. Sorting can move it to another row. Check `id`, `volume`, `model` and `shifts` against the intended job.
5. Check `run_state` and `completed_sheets` against `total_sheets`. Each exported sheet should have `done` equal to `total`. Treat scores with zero `supported_pixels` as unavailable.
6. Keep a note identifying the selection. For ordinary and strict operator copies retain `selection.json`. For the depth reuse derivative, follow [its receipt guidance](../tail/README.md#keep-the-two-builds-distinct). The receipt identifies the software only.

## Read the exports

**Save scores (CSV)** captures the current list. Read all 19 columns by header, using a CSV parser that handles quoted commas, quotes and line breaks.

* The first eight remain `id`, `model`, `volume`, `x`, `y`, `z`, `ink_fraction` and `reversed_fraction`. The fractions count supported pixels scoring above 0.7. Treat both zeros as unavailable when `supported_pixels` is zero.
* `shifts` gives the depth schedule separated by vertical bars. `done` and `total` count tile positions. Use `sheet_index` to match snapshots within a run despite sorting.
* `run_state` records `running`, `complete`, `stopped` or `failed`. Read the repeated batch counts once per snapshot. They are `completed_sheets`, `total_sheets`, `interrupted_sheets` and `failed_sheets`.
* At 12 completed atlas sheets and thereafter, refitting can exchange earlier scores. `orientation_swapped` gives each row’s current direction relative to its original run order. A later refit can change it. Save a final snapshot after the run settles. If orientation fails, the app withholds the verdict and further score CSVs. Earlier downloads remain on disk. A preview drawing failure alone can leave scores available.

Mesh PNG filenames identify the selected direction. The larger unrounded fraction wins, with mesh order on ties. Published-map agreement can place a different view first. Treat these outputs as review aids, never as proof of text.

## Optional offline installation test

From the same parent, supply an existing private `./scratch` folder alongside the repository and upstream copy. This PowerShell example resolves the required absolute paths. The test builds separate local copies and checks both profiles and refusal paths without starting InkTab. Keep the retained copies private.

```powershell
$source = (Resolve-Path -LiteralPath './inktab' -ErrorAction Stop).ProviderPath
$scratch = (Resolve-Path -LiteralPath './scratch' -ErrorAction Stop).ProviderPath
python -I -B "./vesuvius-inktab-sampling/operator/test_cli.py" --upstream $source --scratch $scratch
if ($LASTEXITCODE -ne 0) { throw 'Installation test failed' }
```

## Check segment choice and Stop

To compare the original handlers with your ordinary copy, follow the [offline test](../witness/README.md). Start in the same parent folder. The command verifies all nine files and obtains the expected receipt digest. This check excludes strict builds.

See [Methods](METHODS.md) for verification limits and receipt fields, and [Notices](NOTICES.md) for attribution.
