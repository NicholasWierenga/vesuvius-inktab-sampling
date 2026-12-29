# Exact CT sampling for InkTab

An independent local source-selection fix for [InkTab](https://github.com/pifulicaa/inktab). It builds a separate copy that requests every in-volume 64³ block that contributes to a trilinear sample. The original folder stays intact.

**[Compare the original and corrected readers in one command](one-step/README.md).** Use Node.js 26 and the supported InkTab `js/core.js` to check a generated tile without building the app. With this repository alone, `node test.mjs` checks both project planners against an independent calculation.

[See how one missed block changes 11,141 other normalized samples](CLIPPING.md) in a generated tile at a clipping threshold.

InkTab flattens CT data along surface normals. Its [original tile planner](https://github.com/pifulicaa/inktab/blob/3d55d7247aa55248738a15c35e01be9cd0f0383a/js/core.js#L194-L214) estimates the needed blocks with sparse probes. A missed neighbor contributes zero in the sampler. A tile can therefore look plausible while containing incorrect inputs. If a whole depth profile goes dark, the sampler can also remove a valid pixel from its mask.

## Choose a workflow

[Start from a local sharded CT volume](workflow/README.md). Try the generated example, then use a registered TIFXYZ sheet to sample 17 layers and open the checked deck in the offline viewer.

[Inspect a sheet through 17 CT layers](inspect/README.md). Download [the standalone viewer](inspect/viewer.html) and open it locally. Choose **Try example** to follow a generated stripe through depth without any setup. For your own registered sheet and verified local cubes, use the [desktop sampler](inspect/README.md#use-your-own-verified-local-inputs) or the [four-worker CPU option](inspect/native/README.md).

[Prepare regional inputs for both detector directions](portable/README.md) while retaining the original parent coordinates. The [overlap sampler](portable/overlap/README.md) reuses depth samples across regular neighboring tiles.

[Export a pair of maps from local blocks on Linux](export/README.md) with the prepared reader. Try a generated sheet without a model, check which input blocks a run reaches, or use your own Argus V3 graph for CPU predictions. This is a separate developer workflow.

The [operator build](operator/README.md) combines the sampling correction with two changes for batch work. Late list replies cannot replace a newer segment choice. Stop lets work already claimed settle. Partially processed sheets may leave previews. Only completed sheets can contribute scores or exports. Confirm the selected segment before starting. Save each run in its own folder.

For a five- or seven-depth developer check, start with an ordinary operator build and [reuse overlapping samples](tail/README.md). The optional tool writes a separate copy. Its generated checks compare samples, masks and scheduling behavior. The [measurements](tail/COMPARISON.md) distinguish this code from the earlier single-tile controls.

AI agents implemented, tested and reviewed the depth reuse supplement. The offline examples use generated inputs. We have no human evaluation or upstream endorsement.

[Check segment choice and Stop](witness/README.md) reproduces six controlled event sequences in both versions using generated inputs. It needs no scans, model or GPU. The schedules illustrate failure modes. They do not measure how often operators encounter them.

For the sampling change alone, the original steps below start inside this repository and support optional Reader V5 assets. For the operator build and its tests, start one level above this folder. The operator build omits those assets.

## Try a small correction

Use a current Chrome or Edge, Python 3.10 or newer, and a clean local copy of the [supported upstream revision](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a). The builder uses only the Python standard library and runs offline. Start inside this project with a short, writable parent path. On Windows, long paths can cause a partial build. Skip the Git commands if you already have that revision beside this folder.

```sh
git clone https://github.com/pifulicaa/inktab.git ../inktab
git -C ../inktab checkout --detach 3d55d7247aa55248738a15c35e01be9cd0f0383a
python prepare.py ../inktab ../inktab-exact
```

1. Open `../inktab-exact/comparison.html`. It loads both tile readers and uses generated values. The comparison needs no scan, model or network access.
2. Select the uniform source, the single filled block and the empty control. The table gives the expected results for the first pixel in each of 17 layers.
3. For normal application use, open `index.html` in the new copy following InkTab's instructions. The full app retains its upstream network and WebGPU requirements. Use a local HTTP origin for Reader V5's relative file requests.

| Generated source | Original | Corrected | Expected | First pixel in mask |
|---|---:|---:|---:|---|
| Uniform value of 200 | 150 | 200 | 200 | Retained in both |
| Only the missed block holds 200 | 0 | 50 | 50 | Restored |
| All blocks empty | 0 | 0 | 0 | Absent in both |

The sample lies halfway across two block boundaries. Four neighbors share the weight equally. The original probes find three. Each missing share changes the answer by 50 when that block contains 200. Both planners see the same generated surface. These deliberately constructed examples measure the sampling mechanism. They cannot establish how often it happens on a scroll.

The builder refuses a changed core or an existing output directory. If you see `INCOMPLETE`, leave that directory out of use and choose another destination. A successful run writes `selection.json` with the input and output digests. The original can still be used to compare results.

## How the planner works

Each selected ray supplies a position, an oriented interpolated normal and a sequence of depths. The planner uses the same binary32 records and JavaScript expression order as the sampler. Each axis is monotone along a ray. If its endpoint bounds stay inside a previously covered block box, no new block is needed. A span of one adjacent block transition can be resolved directly. At more complicated boundaries, the planner checks individual layers to avoid overlooking a mixed corner. Out-of-volume voxels contribute zero, even when an edge block has padding.

Run the generated regression tests with current Node.js. They compare chunk membership with an independent enumeration of the eight interpolation neighbors. The reference build offers a simpler layer-by-layer implementation.

```sh
node test.mjs
python -B test_build.py -v
python prepare.py ../inktab ../inktab-direct --planner direct
```

## What was checked

The offline check exercises both tile readers with a generated source. In the uniform example the corrected reader requests 25 distinct blocks and the original requests 34. Each of the 17 depths at the affected pixel matches the expected value after correction. Only the deliberately sparse example restores a mask pixel.

The tests cover the JavaScript planner and local assembly. The comparison uses a replacement block provider. The generated fixtures do not demonstrate a live retrieval, browser deployment, model score or reading improvement. A simpler exhaustive planner is included as a correctness control.

## How missing data is handled

Confirm that the mesh coordinates refer to the selected scan at its full resolution. This change does not register meshes, select the correct scan or convert coordinate frames. Use a stable volume whose required blocks and indices are readable. The normal build preserves InkTab's interpretation of a missing shard index. If the upstream reader treats a denied or unavailable index as empty, a blank region may be ambiguous. The original cache can retain an empty result after access returns. Reopen the application before trying again. The fix to the requested block set cannot establish source availability. Both adapter modes reject a missing body returned as null for a block explicitly listed in a valid index. Ordinary mode does not check every compressed length.

The optional **experimental strict mode** is intended for sources where every touched shard has a readable index.

```sh
python prepare.py ../inktab ../inktab-checked --strict-index
```

This option checks the supported layout, index size and CRC32C, rejects missing shard indices and evicts failed cache entries. An explicit empty entry inside a valid index remains fill. A deliberately omitted whole shard can also stop this mode. Check the source before treating a missing index as a data defect. The counters under `InkCore.stats.strictSource` include invalid rays. Nonfinite rays remain outside the finite sampling guarantee. This mode has no cross-request version check. Neither mode can establish the accuracy of the underlying CT values.

## Scope and attribution

The [MIT license](LICENSE) covers the original adapter, helper code, tests and example. The local package targets the specified revision and its trilinear sampler. It makes no claim about model accuracy, recovered text, total network traffic or overall application speed. Use a zero-fill uint8 grid with 64³ blocks and at most 262,144 voxels per axis. Use finite positions and directions with the standard client settings. The direct reference expects the same limits as the default build.

[InkTab](https://github.com/pifulicaa/inktab) supplies the reader, renderer and application. The builder preserves its original license. A full local checkout also supplies the optional Reader V5 sidecars and their own license. This package includes only original adapter, test and generated example code. Data and model terms remain separate.

The [Vesuvius Challenge](https://scrollprize.org/) and its contributors make these workflows possible. Review the [data conditions](https://scrollprize.org/data#licenses) for the relevant assets. All example coordinates are synthetic. The package contains no real scans or surface data, labels, model files or upstream checkout.
