# How the InkTab operator extension works

The six files in `operator/` add an optional build path through `operator/build.py`. The root guide links to these optional instructions. The original sampler behavior and defaults stay unchanged. Existing `prepare.py` commands keep their defaults and the upstream app controls. Use the [operator guide](README.md) to build the paired detector and controls instead. Its commands start in the repository’s parent directory. See [source and license notices](NOTICES.md) for attribution.

## What the builder runs

Start with a trusted copy of this repository and a separate, clean InkTab checkout. Keep `operator/` inside this repository. Always build from the supported InkTab revision, even if you already prepared a sampler copy.

1. The builder reads five InkTab text files, normalizes CRLF to LF and checks their SHA-256 digests. It treats the checkout as input data. It runs no Python, JavaScript or other assets from that checkout.
2. The builder checks the repository’s own `prepare.py` against a pinned digest. It loads only those verified Python bytes to call `integrate`. The sampler uses the root `planner.mjs`, `SPLICES.json` and `strict-index.js`. The operator path uses the exact planner in both ordinary and strict modes. The root `comparison.html` and `LICENSE` supply the comparison page and `PLANNER-LICENSE.txt`.
3. The builder applies the detector edits to the selected sampled core. It constructs the matching app from the original InkTab app and `app.edits.json`, the extension’s only new data file. It keeps the original core as `js/original.js` for comparison.

Keep `js/core.js` and `js/app.js` together. The detector reports completion counts and the model and depth schedule it used. The controls check that information before accepting a sheet. The operator output omits optional Reader V5 assets even when they exist in the checkout.

## What changes during use

**Sampling.** A sparse set of probes can miss a neighboring block that contributes to interpolation. For finite supported rays, the planner uses rounded geometry, requested depths and volume bounds to select every in-bounds 64³ block with positive weight. An independent check can enumerate the eight neighbors at each depth and discard out-of-bounds addresses and zero weights.

**Availability.** Both profiles reject a missing body for a listed block. Ordinary mode can interpret an unavailable shard index as fill. Strict mode checks layout, index length and CRC32C, block lengths and decoded size. It accepts explicit empty entries and refuses unavailable indices, including intentionally omitted whole shards. Neither mode binds successive reads to a single remote revision.

**Published segments.** Switching from scroll A to B and back to A can leave two A requests in flight. Only the latest matching request may update the list. Starting a run requires a current, enabled selection and captures it before asynchronous work begins.

**Completion.** Stop prevents new tile claims. Work already claimed can finish. The detector waits for paired directions and workers to settle. It rejects incomplete sheets before scoring and keeps completed sheets eligible. A completed tile can still have zero usable samples. Outstanding source reads may settle separately.

**Orientation and exports.** Atlas refitting computes proposed directions for all completed sheets before applying them. A failed fit withholds scores. A failed redraw can hide a preview while leaving the score valid. Exports record execution settings, original job index and current score order. A CSV saved during a run can differ from the final order.

## Review the app changes

Read `app.edits.json` in order. Each pair gives a zero-based byte offset and byte count in the original LF-normalized UTF-8 app. Each string inserts text. Offsets can move backwards. Compare the original and prepared `js/app.js` side by side in a local editor. These one-based line numbers refer to the prepared file and include surrounding code.

| Lines | What to check |
|---|---|
| 40–56, 64–75 | Stop feedback, retry after a failed volume open, and rejection of stale scroll listings. |
| 122–180 | Orientation decisions precede score updates. An axis failure blocks export. |
| 181–205 | Inspect score labels, preview error handling and filenames derived from run settings. |
| 210–244 | Run settings are captured before work starts. Source checks prevent unintended fallback to local files. |
| 247–294 | Only completed results count. Workers settle before the final status and export decision. |
| 296–313, 320–324 | Check CSV fields and PNG handling, then confirm late startup callbacks preserve run status. |

## Verify the current copy

Use the matching profile when following the verification steps in the [operator guide](README.md). A trusted builder checks the expected nine-file inventory and the exact `selection.json` digest pinned for that profile. It then checks the eight other files against `created_sha256`. A receipt beside modified files cannot authenticate itself.

| Receipt fields | Meaning |
|---|---|
| `upstream`, `normalized_input_sha256` | Supported revision and normalized digests of the five InkTab inputs. |
| `planner`, `planner_sha256`, `strict_index`, `reader_v5_sidecars` | Planner identity, source digest, index policy and optional asset status. |
| `controls.profile`, `controls.stop_export`, `controls.pause`, `controls.superseded_guard` | Selected profile, completion-aware exports, absence of pause and protection against stale replies. |
| `controls.combined_app_sha256` | Current app digest, also listed under `js/app.js` in `created_sha256`. |
| `controls.testing` | Historical scope of generated checks in Node. Verification runs no browser or detector tests. |

The `controls` fields `parent_selection_sha256`, `parent_app_sha256` and `control_sha256` are informational version references for earlier software and the selection change. Current verification depends on the pinned receipt and output bytes. It requires no historical build, transformation script or earlier receipt.

The offline comparison uses invented block values and isolates sampling. File verification establishes build identity. Neither check establishes live service access, browser behavior, model accuracy or the presence of writing.
