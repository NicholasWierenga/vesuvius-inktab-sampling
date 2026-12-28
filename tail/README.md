# Reuse overlapping depth samples in InkTab

**For developers using the [ordinary operator build](../operator/README.md#build-a-separate-folder).** Each 17-plane window shares 15 planes with its neighbor. This opt-in tool keeps those 15 and samples two new planes when another window is needed. A whole blank window stops that tile early.

**When to try it.** Use this path to reduce repeated work while keeping reads tied to the windows requested. On a resident source, preparing a wider slab up front can finish sooner. The [timing comparison](COMPARISON.md) also shows a first-input delay against another fast reader.

| Full preset | Ordinary planes per ray | With reuse | Windows |
|---|---:|---:|---:|
| One depth | 17 | 17 | 1 |
| Five depths | 85 | 25 | 5 |
| Seven depths | 119 | 29 | 7 |

The totals assume every window is requested. The single-depth path stays unchanged. Each nonblank window still goes to the detector in both directions. Fewer plane calculations cannot predict network traffic, browser performance or identical verdicts. Use fixed sheet geometry and stable, readable input. Read the [scope and credits](SCOPE.md).

## Start with the ordinary copy

Use Python 3.10+ and a trusted checkout. The offline examples also require Node.js 26.x. This project supplies the transformation and checks. Obtain the application separately. The `tail`, `operator` and `witness` folders belong beside each other. Start PowerShell in the **parent** of the repository and `run-ordinary`. Adjust the repository folder name below if your checkout has a suffix. Keep all builds, test folders and exports outside the repository. Use short, direct local paths without links, junctions or commas.

Set the paths in one PowerShell session. Run one block at a time and stop on any failure. Keep the inputs unchanged throughout.

```powershell
$ErrorActionPreference = 'Stop'
$repo = Join-Path $PWD 'vesuvius-inktab-sampling'
$tail = Join-Path $repo 'tail'
$builder = Join-Path $tail 'fast_tail.py'
$src = Join-Path $PWD 'run-ordinary'
$dst = Join-Path $PWD 'run-five-seven'
```

Before running any Python, [verify the 16 source files](CHECKS.md#verify-the-source-files) against the trusted [manifest](SHA256.txt) and return here.

**For a local operator installation**, use the [supported upstream revision and ordinary profile](../operator/README.md#build-a-separate-folder). If you have already made the ordinary copy, go straight to verification. For a new build, place your compatible upstream checkout in `inktab` beside the sampling repository. Leave `run-ordinary` absent and run this once.

```powershell
$operator = Join-Path $repo 'operator\build.py'
$upstream = Join-Path $PWD 'inktab'
python -I -B $operator $upstream $src
if ($LASTEXITCODE -ne 0) { throw 'Ordinary build failed' }
```

Verify all nine ordinary files. Stock InkTab, the root-only sampler and strict mode cannot substitute.

```powershell
$operator = Join-Path $repo 'operator\build.py'
python -I -B $operator --verify $src
if ($LASTEXITCODE -ne 0) { throw 'Ordinary copy failed verification' }
```

**For isolated developer checks**, a separately trusted five-file input set from that ordinary profile also works. Use only the [five pinned inputs](SCOPE.md#source-contract) in `run-ordinary`. Keep the two transformed scripts in their `js` directory. Five raw upstream files will fail. Skip the nine-file operator verification on this route. It cannot certify a complete operator installation.

## Build and verify

Both routes use the following commands. The first derives the expected files in memory. The destination must be absent, even as an empty folder.

```powershell
python -I -B $builder --five-seven --source $src --check
if ($LASTEXITCODE -ne 0) { throw 'Source check failed' }
python -I -B $builder --five-seven --source $src --output $dst
if ($LASTEXITCODE -ne 0) { throw 'Build failed. Leave any partial folder unused.' }
python -I -B $builder --five-seven --source $src --verify $dst
if ($LASTEXITCODE -ne 0) { throw 'Depth reuse verification failed' }
```

Require the same receipt digest in all three results. Later, verify an existing copy with the last command and the original source. Never continue after a failed build by verifying a previous destination. Choose a fresh destination for a retry.

## Check the generated examples

Use an existing trusted Node.js **26.x** executable. If the first match is a different version, replace the first assignment below with the trusted executable’s absolute path. No Node packages, browser, network, model or GPU are required. Keep Python’s `-I -B` options and leave optimization off.

```powershell
$node = (Get-Command node.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$version = & $node --version
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^v26\.') { throw 'Use Node.js 26.x' }
python -I -B (Join-Path $tail 'verify.py') --source $src --candidate $dst --node $node
if ($LASTEXITCODE -ne 0) { throw 'Generated checks failed' }
```

Require exit zero and `"passed": true`. The `--five-seven` switch prepares both presets. It does not select a run. In the generated report, open `profiles` and check the rows with `role` equal to `tail`.

| Window count `n` | Expected `readDepths` |
|---:|---|
| 5 | `[17,2,2,2,2]` |
| 7 | `[17,2,2,2,2,2,2]` |

An empty list on the ordinary row means the new helper was bypassed. That row still sampled the volume. The [generated checks](CHECKS.md) exercise instrumented sampler cores. The HTML and application scripts receive source checks only. [How the windows overlap](FORMULA.md) · [Timing comparisons](COMPARISON.md)

## Keep the two builds distinct

The six-file derivative contains three changed files, both original notices and `fast-tail.json`. Leave it intact. Use a complete nine-file ordinary build for `comparison.html` and the [selection and Stop witness](../witness/README.md). The derivative omits the comparison page, original comparison reader, optional sidecar script and its menu option. It uses ordinary handling of missing indices. Use the separate strict operator profile if strict index checks are required.

Keep each attempt’s exports in its own folder. Keep the corresponding receipt alongside the review record. Use `fast-tail.json` for the derivative and `selection.json` for ordinary or strict operator copies. Neither identifies the actual data used. Return to the original ordinary directory to resume that workflow. Normal use of `run-five-seven/index.html` requires WebGPU and remote resources, even with a local mesh. Confirm the model, volume and depth preset. In the saved CSV, read the `shifts` field as text. Expect `-4|-2|0|2|4` for five windows or `-6|-4|-2|0|2|4|6` for seven. These values record the requested schedule. A blank can end a tile early. These are usage instructions. The offline tests do not launch the page.
