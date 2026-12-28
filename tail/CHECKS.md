# Verify the source and generated checks

## Verify the source files

First set the paths as described in [Start with the ordinary copy](README.md#start-with-the-ordinary-copy). Use an independently trusted revision of `tail/SHA256.txt`. The manifest cannot authenticate its own origin. Do not regenerate it to accept an unexpected checkout.

Run the following in the same PowerShell session. It compares exact bytes, checks names and refuses additional entries, including hidden files. Keep every file in this directory unchanged and preserve LF line endings.

```powershell
$ErrorActionPreference = 'Stop'
$folder = Get-Item -Force -LiteralPath $tail
if (-not $folder.PSIsContainer) { throw 'Expected the tail directory' }
for ($p = $folder; $null -ne $p; $p = $p.Parent) {
    if ($p.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Avoid redirected folders' }
}
$items = @(Get-ChildItem -LiteralPath $tail -Force)
if ($items.Count -ne 17 -or $items.Name -cnotcontains 'SHA256.txt') { throw 'Unexpected inventory' }
foreach ($item in $items) {
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Expected direct regular files'
    }
}
$rows = @(Get-Content -LiteralPath (Join-Path $tail 'SHA256.txt') -Encoding ASCII)
if ($rows.Count -ne 16) { throw 'Expected 16 source entries' }
$seen = @{}
foreach ($row in $rows) {
    if ($row -cnotmatch '^([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]+)$') { throw 'Invalid source entry' }
    $expected = $Matches[1]
    $name = $Matches[2]
    if ($name -eq 'SHA256.txt' -or $seen.ContainsKey($name) -or $items.Name -cnotcontains $name) {
        throw 'Unexpected, missing or repeated name'
    }
    $seen[$name] = $true
    $actual = (Get-FileHash -LiteralPath (Join-Path $tail $name) -Algorithm SHA256).Hash
    if ($actual -ne $expected) { throw "Unexpected source bytes in $name" }
}
'16 source files verified'
```

Return to the [build instructions](README.md#start-with-the-ordinary-copy). Then run the [generated examples](README.md#check-the-generated-examples). The verifier checks the six-file derivative, passes only the two pinned core scripts through a pipe to restricted Node, and verifies the files again. It instruments scheduling functions in memory. Generated blocks and substitute model responses replace external dependencies. No page is opened. Exit zero and a true `passed` field are both required. A failed check leaves the result unconfirmed.

## Expected behavior on generated inputs

| Check | Result on the reviewed build |
|---|---|
| Sloping, cropped surface | Every returned sample and mask matched an independent scalar calculation for one, five and seven shifts. A 576-site region fell to 432 at the center and regained all 144 lost sites. The final pair alone was blank. |
| Read shapes | Five windows read 17, 2, 2, 2, 2 layers. Seven added two more pairs. One depth and direct tile calls skipped the helper. |
| Stored views | Two interleaved independent cursors matched 26 ordinary windows. Six earlier views remained intact. Sixteen rejected calls added no reads. |
| Routing | Of 120 dispatches across the two builds and four supported labels, the new path handled 16 eligible launches. The rest used the ordinary path. Thirty-two input mutation cases checked snapshot behavior. |
| Faults and Stop | 48 cases included 24 expected errors, 4 pre-aborts and 20 completions. Both source exceptions and malformed returned blocks were covered. |
| First demand | A separate 12-case check logged requests before provider resolution. Eight blank first or second windows stopped before an unavailable key. Four cases reached that key and propagated its error. |
| Overlap | Across four runs, the two-position fixture checked 20 normalized inputs per run and the actual contribution order. Original and candidate matched at each tested worker count. Changing between one and two workers altered 11,585 floating entries in both builds. |

The overlap check compares the inputs and the reduction in the observed order. It reports differences between orders. A passing run can still contain different floating-point sums.

The caller preserves the original handling of assigned work. Stop can let a claimed tile finish. A successful completed result can coexist with a Stop request. The tests do not guarantee a real-time cancellation boundary.

## Optional builder regression

From the same common parent, use the trusted ordinary source and the same `$tail` and `$src` variables as in the [build instructions](README.md#start-with-the-ordinary-copy). Leave `build-checks` absent. This test writes and retains private copies of the five source files, altered test inputs and derivative files. Keep the entire working directory private.

```powershell
$work = Join-Path $PWD 'build-checks'
python -I -B (Join-Path $tail 'test_build.py') --source $src --work $work
if ($LASTEXITCODE -ne 0) { throw 'Builder regression failed' }
```

Expected counts are 2 checks, 2 builds, 2 verifies and 16 refusals. The test includes LF and CRLF source, existing and nested destinations, missing and altered original inputs, and a changed script accompanied by a changed local receipt. Keep the build-check folder private.

## Relationship to the measured control

The earlier experiment injected a two-plane cursor around a separately specialized tile method. This adapter constructs that method privately from the pinned core. Its caller checks scope before activating it. Its first valid read copies 17 layers, and subsequent reads append two. A fresh untimed correspondence test compared those methods at two origins, two signs and both schedules. Across 48 windows, the two methods matched every sample, support mask, count and all 269 ordered block submissions per method. That check supports correspondence on those inputs. It is independent of the packaged test suite and cannot transfer the earlier wall times to this package.
