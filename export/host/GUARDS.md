# What the host checks

## Local setup

Use little-endian Linux, final CPython 3.12.3 or 3.12.16 and Node 26.13.1. Run the [host](README.md) with `-I -B`, without optimization. Supply the direct executable named `node`. Verify the release independently and leave exactly the supplied 12 files in `kit/`.

Both modes require the [prepared reader](../README.md#prepare-the-reader). Its `js/core.js` is 45,632 bytes with SHA-256 `b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af`. Check `plan.coreSha256` in the completion record. The internal “Unsupported stock core” check expects this **prepared** file.

Use canonical absolute paths on stationary local storage without links, aliases, commas or wildcards. The kit, mesh and block directories must be separate and non-nested. None may contain the executable, graph, reader, profile or job. Custom inputs can have different parents. Leave the new job path absent. Choose an existing private parent that permits Linux mode `0700` exactly. Inherited setgid can cause refusal after creation.

## Mesh and blocks

Supply the complete original **unmasked** directory containing exactly `x.tif`, `y.tif`, `z.tif` and `meta.json`. Any extra entry, including a redundant mask, causes refusal. Never remove files or keys to qualify. Confirm coordinate validity and registration independently.

- **Metadata.** Use UTF-8 JSON up to 65,536 bytes. For step 16 use `{"name":"sheet-01","scale":0.0625}`. Supply a name or fallback `uuid` matching `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. Avoid consecutive dots and reserved device stems such as `CON` or `NUL` in the first 96 characters. The loader rejects duplicate keys and **any key containing `mask`**, case-insensitively, even nested or set to `false`. It also rejects string references such as `mask.tif`.
- **Planes.** Use matching single-page, classic little-endian, uncompressed BlackIsZero Float32 TIFFs. Compatible strips are assembled in logical row order in memory. The original file bytes still identify each input. Allow four bytes per node plus at most 65,536 bytes per file. See [accepted tags](../kit/stream/command/mesh.cjs).
- **Geometry.** Every coordinate must be finite and at most 262,144 in magnitude. An XYZ triple must be wholly positive or entirely nonpositive with at least one negative component. All-zero triples fail. Require at least one positive triple. Use one scale or two equal scales with integer reciprocal 1–64. Each output edge equals one plus the number of node intervals times that reciprocal. Require at least two nodes per axis, at most 1,048,576 nodes, 65,536 sites per edge and 134,217,728 sites overall.
- **Coverage.** [Preparation](../volume/README.md) allows 4,096 selected blocks. The reader allows 128 distinct in-grid blocks per burst. A requested block needs a file unless verified empty and declared in `emptyRuns`. Declared empties must have no files. The setup digest omits raw block contents. Pass [`inventory_coverage`](../volume/COVERAGE.md) directly to `prepare` from the same loaded package to check returned zero regions in mixed blocks. Providers skip wholly certified empty blocks. Dense inputs also check those blocks.

## CPU model requirements

The kit includes no weights. The [CPU example](README.md#run-the-cpu-model) was tested with archie-fox's static INT8 QDQ export of [ruiconte's Argus V3](https://huggingface.co/ruiconte/argus-v3). See the [v0.3.0 manifest](https://huggingface.co/archie-fox/vesuvius-lite-onnx/blob/f428bab7cf4fb70d2945631638dcf1153cf4d88e/manifest.json) and [checksums](https://huggingface.co/archie-fox/vesuvius-lite-onnx/blob/f428bab7cf4fb70d2945631638dcf1153cf4d88e/SHA256SUMS.txt). The optional file `argus_v3_int8_qdq.onnx` is 38,105,476 bytes. Its recorded SHA-256 is `59d6d8bd1aded67fc8240d298c69b4e924c2d07c65292b4482138ad7b786c684`.

For this example use the underscore filename. `argus-v3-int8.onnx` is a different export. Retain the applicable notices and verify the source and digest independently. A matching digest and compatible ports alone cannot establish model lineage.

| Requirement | Accepted value |
|---|---|
| Graph | One self-contained Argus V3 ONNX file, 1–268,435,456 bytes |
| Python packages | NumPy 2.6.0, ONNX 1.24.0, CPU `onnxruntime` 1.32.0 |
| Single float32 input | `ct_slab`, fixed shape `[1,1,17,256,256]` |
| Single float32 output | `ink_logits`, fixed shape `[1,1,256,256]` |
| Session | Embedded tensors, no overridable initializers, CPUExecutionProvider only |

Use the same `PY` as the quick start. Distribution metadata and imported versions must match under `-I`. The worker starts without shell package or library path overrides and rejects a preloaded runtime. The host supplies no packages. The CPU session is sequential with both thread settings at one and fallback disabled.

Compare `observed.predictor` with the registered graph size, digest, provider and versions. Both modes carry the `argus-v3` label. Only a completed model job with positive `observed.calls` demonstrates inference.

## If a run stops

The host reports a stage and suppresses child diagnostics. Even a warning on child stderr disqualifies a run. For admission or plan failures check paths, versions, packet layout and the call cap. For service failures check dependencies, graph, block coverage and time limits. The worker starts even for an all-blank sheet.

Python allows 90 seconds between transport progress checks. Node separately limits each pipe exchange to 90 seconds. Neither limit increases with `--timeout`. Blocked storage, process startup or OS failures can delay recovery.

A generic service failure cannot identify a missing block. Only a `missing` report from the [optional block check](../README.md#optional-missing-block-check) confirms an undeclared absence. A pass covers only reached requests. Preserve partial jobs and follow the [completion checks](README.md#confirm-completion).

Node can read the kit, prepared reader, mesh, blocks, profile and job. Only the job has a write grant. Keep the graph and Python sources outside those locations. Python and native libraries run outside Node's permission controls. Enforce offline operation and resource limits independently where needed.

