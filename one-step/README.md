# Check one missing InkTab corner

This small offline check runs the stock `Sheet.tile` and the released exact sampling adapter on the same generated tile. You supply **only the stock `js/core.js`** from InkTab revision `3d55d7247aa55248738a15c35e01be9cd0f0383a`. No application build, browser, Python runtime, package installation, scan or model is needed.

## One command

Use trusted Node.js 26.x in a clean shell, without preloads. Start in the sampling repository root beside `planner.mjs` and `prepare.py`. The example assumes the stock core is one folder up under `inktab/js/`. If yours is elsewhere, replace **both** occurrences of its path. Quote the entire option and the final argument separately if the path contains spaces. Use direct local files without links, commas or wildcards.

```sh
node --permission --no-addons --single-threaded --allow-fs-read=planner.mjs --allow-fs-read=prepare.py --allow-fs-read=../inktab/js/core.js one-step/check.cjs ../inktab/js/core.js
```

Require exit zero and `"passed":true`. For `requests`, `sample` and `supported`, read the stock result first and the corrected result second. The two `pulsePlanes` numbers give the corrected reader’s forward and reverse positions. A true `missingRefused` means the simulated missing-block read failed as expected. If the source check fails, confirm the working directory, grants and revision. The program checks the three inputs after CRLF-to-LF conversion in memory. It reads the builder as text, checks each assembled function before compiling it and writes no files.

| Generated source at shift −4 | Affected sample, stock → exact | Supported chart pixels, stock → exact |
| --- | ---: | ---: |
| Uniform 192 | 84 → 192 | 1,089 → 1,089 |
| Only the missed block has 192 | 0 → 108 | 0 → 1 |
| All blocks explicitly empty | 0 → 0 | 0 → 0 |

## Why the answer is known

A 33 × 33 plane occupies the top-left of a 256 × 256 tile at ordinary depth 17. The bottom-left chart pixel samples x = 63.25 and y = 63.75. It is the only pixel that needs contributions from all four 64-wide blocks. The missed block supplies the x = 63, y = 64 neighbor. Its weight is 0.75 × 0.75 = 9/16. At intensity 192 it contributes 108. The other three corners supply the remaining 84.

The stock reader asks for three blocks. The corrected reader asks for four. The check covers all positions, including padding, all 17 layers and the entire support mask. A separate unavailable-block test must reject the read. The empty control uses known fill.

## Two shifts and both depth orders

In a fourth case, only layer z = 37 of the missed block is filled. The other three blocks stay uniform. Both readers remain live. Shift −4 samples z = 20…36. Shift −2 samples z = 22…38. At the affected pixel the corrected second window has a single peak at zero-based plane 15, or plane 1 in reverse. Expect `"pulsePlanes":[15,1]`.

For each live window, the program checks normalization over the complete padded input in each depth order. **The restored corner-only sample normalizes to zero.** One supported ray is too sparse to raise the 99th percentile above zero. A raw sample or support change alone cannot predict a detector result.

The check establishes this generated case only. It measures neither prevalence nor speed and does not validate source availability, registration or reading quality.

## Credit

InkTab’s authors supplied the stock reader. The Exact Chunk Planner contributors supplied the released sampling correction. AI agents developed and reviewed this original check. The [project MIT notice](LICENSE) applies to the check. Retain the upstream notice with your InkTab copy. No upstream code or derived reader is distributed here. No endorsement is implied.
