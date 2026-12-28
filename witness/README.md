# Did Find ink use the selection I clicked?

Compare a clean InkTab checkout with the separately prepared ordinary update. The fixture deliberately holds the first A reply while the user switches A → B → A and selects the second item. It also stops work with one tile outstanding and again with every tile claimed. No model files, scans, browser, downloads or package installation are needed.

## Windows PowerShell

Use Python 3.10 or later and Node 26. [Build a separate folder](../operator/README.md#build-a-separate-folder) using the ordinary profile. Keep the printed folder names. For example, the two directories `inktab` and `run-ordinary` worked with Node 26 on Windows, while `inktab` and `inktab-local` caused a read error on the same machine.

Use only the trusted repository, a dedicated upstream folder containing only the five listed inputs copied from a trusted checkout and the verified ordinary copy. Keep them stationary and free of links and unrelated files. Start PowerShell in their common parent directory. The test runs the supplied scripts in memory with read permissions limited to those two application folders and the witness.

Verification checks the nine files and returns the trusted ordinary digest. The strict profile is excluded.

```powershell
$ErrorActionPreference = 'Stop'
$builder = (Resolve-Path -LiteralPath '.\vesuvius-inktab-sampling\operator\build.py').ProviderPath
$kit = (Resolve-Path -LiteralPath '.\vesuvius-inktab-sampling\witness').ProviderPath
$stock = (Resolve-Path -LiteralPath '.\inktab').ProviderPath
$updated = (Resolve-Path -LiteralPath '.\run-ordinary').ProviderPath
if ($env:NODE_OPTIONS -or $env:NODE_PATH -or $env:NODE_V8_COVERAGE -or $env:NODE_COMPILE_CACHE) {
    throw 'Use a clean Node session'
}
$node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source
$version = & $node --version
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^v26\.') { throw 'Use Node 26' }
$pin = python -I -B $builder --verify $updated --witness-pin
if ($LASTEXITCODE -ne 0 -or $pin -isnot [string] -or $pin -cnotmatch '^[0-9a-f]{64}$') {
    throw 'Ordinary verification failed'
}
$flags = @('--permission','--no-addons','--single-threaded','--v8-pool-size=1','--max-old-space-size=256')
& $node @flags "--allow-fs-read=$kit" "--allow-fs-read=$stock" "--allow-fs-read=$updated" (Join-Path $kit 'witness.cjs') $stock $updated $pin
if ($LASTEXITCODE -ne 0) { throw 'Witness failed' }
```

Require an exit code of zero and a final PASS line. The twelve rows reflect six controlled schedules on two script pairs using generated inputs. The fixture exercises handlers in memory. It never measures a live browser or a model.

## Read the table

The generated lists contain `first` and `chosen` in that order. The last explicit choice before Go is always `chosen`. The click column shows the label displayed when Go was pressed. In the before case, the late reply has already changed the stock label. In the during case, the stock label still shows the intended choice at Go. Compare both with the mesh opened and the CSV row captured in memory.

| Case | Stock | Ordinary update |
|---|---|---|
| clean | Opens and saves chosen | Same |
| before | Old reply resets the visible selection before Go | Keeps chosen |
| during | Still shows chosen at Go, then opens and saves first | Opens and saves chosen |
| switch | During loading a segment change redirects the launch. After completion a model change relabels the CSV | Keeps the Go selection and model |
| stop | Saves an incomplete 8/9 sheet | No exportable row, shown as a dash |
| late | Finishes and saves 8/8 | Saves 8/8 and reports a stopped run |

This runs the supplied app handlers, tile scheduler and score aggregation. A small in-memory DOM drives enabled controls. The harness supplies generated listings, volume and sheet access, pauses model loading and replaces tile predictions in memory. In the nine-tile case, the first eight supported sites vote forward and the ninth does not. The stock partial can therefore look like a perfect score. These controlled event orders do not measure frequency, model accuracy or browser behavior. Ignoring superseded replies, retaining the click-time choices and checking completion predict the same outcomes.
