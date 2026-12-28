# One missed block changes 11,141 other normalized samples

**A regression test with invented data.** The original reader misses a block that contributes one nonzero byte in this tile. Restoring that byte changes the 99th percentile. In turn, 11,141 other samples with unchanged raw values take on different normalized values. No scan, trained model or browser is involved.

Use this pinned example as a baseline. It checks the listed source versions and rejects edited inputs. When you change the planner or reuse normalized data, compare the full normalized tile in your own tests. A check of only the corrected byte or mask can miss changes elsewhere.

## Run the comparison

Use Node.js 26 and the version of this project containing both this guide and [clipping.cjs](clipping.cjs). Its three helper inputs come from the [tested project revision](https://github.com/NicholasWierenga/vesuvius-inktab-sampling/tree/be4d75bee393dc3b7369c4254632451f247a4539). That earlier revision alone lacks this exercise. Keep the project files together. Supply the [original InkTab core.js](https://github.com/pifulicaa/inktab/blob/3d55d7247aa55248738a15c35e01be9cd0f0383a/js/core.js) as a separate, trusted raw JavaScript file. Keep InkTab’s copyright and license with that copy.

Run from the project root with no Node preloads. This command assumes your InkTab directory is beside this project. If the path differs, change both quoted references. Use ordinary local files without links, commas or wildcards. The program reads `prepare.py` as text and runs selected, version-checked JavaScript in memory.

```sh
node --permission --no-addons --single-threaded --allow-fs-read=clipping.cjs --allow-fs-read=one-step/check.cjs --allow-fs-read=planner.mjs --allow-fs-read=prepare.py "--allow-fs-read=../inktab/js/core.js" clipping.cjs "../inktab/js/core.js"
```

Require exit zero, no diagnostics and this exact line. Any warning, error or extra output leaves the check unconfirmed. Check the paths and pinned versions.

```text
PASS raw_changed=1 normalized_changed=11142 of_which_same_raw=11141 per_order zero_control=equal below_boundary=0
```

## Check the arithmetic

The unshifted 256 × 256 tile has 17 depths. A generated 64 × 64 chart occupies one corner. All source blocks are readable. The original reader asks for five blocks but misses one at the bottom left. The exact reader asks for four and includes that block. At one site a single depth sample changes from 0 to 240.

| Per depth order | Original | Exact |
|---|---:|---:|
| Supported sites | 4,095 | 4,096 |
| Nonzero samples before normalization | 11,141 | 11,142 |
| Upper clipping limit, approximately | 0 | 213.6 |
| Nonzero samples after normalization | 0 | 11,142 |

Two layers contribute 4,095 bright samples each. A third contributes 2,951. The extra sample falls at depth 7, counting from zero, or 9 after reversal. Each order uses the same histogram, so the two counts describe the same samples.

The normalizer includes the padding. The zero-based position of its 99th percentile is 0.99 × (1,114,112 − 1) = 1,102,969.89. In the original tile both bracketing values are 0. In the corrected tile the values are 0 and 240. Linear interpolation gives about 213.6. The median stays 0, and the fallback scale stays 1. Thus one corrected byte changes the normalized values across **all 4,095 already supported sites** as well as the added site.

Clearing the extra voxel makes the two raw tiles and masks agree. In a different control, removing one shared bright sample from both inputs preserves the one-byte mismatch but makes both normalized arrays zero.

The [earlier corner exercise](one-step/README.md) restores one ray with 17 nonzero samples that all clip to zero. This deliberately chosen example crosses the threshold. Neither measures frequency, saved-image effects or reading quality.

The InkTab authors supplied the sampling and normalization methods. AI agents wrote and reviewed this [original MIT-licensed exercise](LICENSE). The [upstream license](https://github.com/pifulicaa/inktab/blob/3d55d7247aa55248738a15c35e01be9cd0f0383a/LICENSE) remains separate.
