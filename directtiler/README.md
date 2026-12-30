# Plan four direct InkTab inspections

Split one rectangle into four jobs on the original pixel grid. Each side of the request can span 4–3070 pixels. Each job fits the direct controller’s 1536-pixel limit per side. Neighbors share two columns or rows for a later comparison.

Keep `directtiler/` beside `stream/`. The separate `stitchcase/` example is optional. The jobs target the direct workflow at revision `49f2022ce20635f728409925c51a5271702af093`. The parent’s release checker leaves this add-on outside its inventory. Use a trusted copy.

## Try the invented request

From `directtiler/`, choose one shell below with CPython 3.12 and its standard library. Set `WORK` (PowerShell `$env:WORK`) to the absolute path of an existing private local directory outside the checkout and source trees. Use ordinary directories without symlinks. The `four-regions` child must be absent. Preserve the LF bytes in [EXAMPLE.json](EXAMPLE.json). Its paths and source hashes are invented. No mesh, volume or renderer is needed. Keep these example jobs for planning only.

```bash
(
  set -eu
  request="$(pwd -P)/EXAMPLE.json"
  pin=3bc68971f5dcf3380de9ab9f8fdfe2259dc47647c512eb752a37246a3e4588b6
  expected=6f05899e19f3b9a02baa64c85aed4c2c724dae3429c7fc4f4b5589d160f381e4
  out="${WORK:?Set WORK first}/four-regions"
  python3 -I -B -S tiler.py "$request" "$pin" "$out"
  python3 -I -B -S check_plan.py "$request" "$pin" "$out" "$expected"
)
```

Alternatively, in Windows PowerShell for planning and verification only,

```powershell
& {
  $ErrorActionPreference = 'Stop'
  $request = (Get-Item -LiteralPath './EXAMPLE.json').FullName
  $pin = '3bc68971f5dcf3380de9ab9f8fdfe2259dc47647c512eb752a37246a3e4588b6'
  $expected = '6f05899e19f3b9a02baa64c85aed4c2c724dae3429c7fc4f4b5589d160f381e4'
  $out = Join-Path $env:WORK 'four-regions'
  python -I -B -S tiler.py $request $pin $out
  if ($LASTEXITCODE -ne 0) { throw 'Planning failed' }
  python -I -B -S check_plan.py $request $pin $out $expected
  if ($LASTEXITCODE -ne 0) { throw 'Verification failed' }
}
```

Require exit zero, a printed `planSha256` equal to `expected`, and `{"ok":true,"jobs":4,"planOnly":true}`. The checker hashes the saved plan against the fixed example digest and independently reconstructs the job bytes, coverage and pins. For the 2999 × 1297 example at (182, 104), inspect `plan.json` for shared parent columns 1680–1681 and rows 751–752. On failure, preserve the directory and disregard all partial files.

## Review your own plan

Use an independently trusted request SHA-256. `parent.w` and `parent.h` count mesh knots. At step 20 the pixel extent is `1 + 20 × (knots − 1)` on each axis. Use the 13-field `local-inspect-v1` template under `job` with global pixel coordinates, direct mode, sign +1, shift 0 and 17 depths from −8 to +8. Only the four resulting jobs go to the controller. The template can exceed its single-job limit.

Leave `job.packetSha256` null. Supply four independently trusted top-level packet hashes for `nw.json`, `ne.json`, `sw.json` and `se.json`, in that order. Use four nulls only if none are available. Stop on a partial set or mismatch. The job files contain local paths. Keep them private.

Use `tiler.py REQUEST REQUEST_SHA256 JOBS` with a fresh output directory. Retain the approved `planSha256` outside it. Use `check_plan.py REQUEST REQUEST_SHA256 JOBS PLAN_SHA256` with the same request, absolute paths and the independently retained pins. Keep the interpreter flags shown above.

The plan records the expected reader, controller, source manifest and result checker hashes. The job pins the native build. Independently confirm the installation and the same immutable CT snapshot behind `ctSha256`, including cube contents and known-empty declarations. Planning checks metadata only. It cannot establish donor availability, successful rendering or matching overlap pixels. See the [direct operator guide](../stream/OPERATOR.md) for separate per-job result checks.

© 2026 Exact Chunk Planner contributors. Original code developed with AI assistance under the [project MIT license](../LICENSE). [Separate dependency notices](../stream/CREDIT.md).
