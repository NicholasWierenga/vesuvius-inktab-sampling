# Inspect 17 CT layers from local shards

Choose a rectangle on a registered TIFXYZ sheet. The workflow reads the required local blocks and writes a checked [ITD1 deck](../inspect/FORMAT.md) for offline viewing. No detector or manual block list is needed.

## Try a generated volume

From the repository root on little-endian Linux, [prepare the InkTab reader](../export/README.md#prepare-the-reader). Keep the same clean Bash session with `PY`, `NODE`, `CORE` and `WORK`. Use unoptimized CPython 3.12.3 or 3.12.16 and Node 26.13.1. Preserve the original file bytes, including line endings. Use single-link files and keep the reader’s `LICENSE` and `PLANNER-LICENSE.txt`. Use a private local filesystem supporting hard links. This raw demo needs no native build or extra Python packages.

**Stop on any failure.** Never reuse a failed run’s request, donor list, deck or native `COMPLETE.json`. Fix the cause and choose a fresh output directory.

~~~bash
DEMO="$WORK/shard-demo"
"$PY" -I -B -S workflow/flow.py demo "$NODE" "$CORE" "$DEMO" &&
  sha256sum "$DEMO/verified.json" "$DEMO/result/inspection/deck.itd"
~~~

1. Require exit zero, empty stderr and one JSON line from `flow.py` with `complete: true`. Save that line separately. Compare the two hashes printed by `sha256sum` with `verifiedSha256` and `deckSha256` in order.
2. Expect `generated: true`, `mode: "desktop"`, 69,674 bytes, 3,589 supported pixels and deck SHA-256 `610c2ce4783d4569a24ccb5293b3214d7538b25392d84deebd0329e51938aae9`.
3. Open [inspect/viewer.html](../inspect/viewer.html) locally. Choose **Open local deck** and select `$DEMO/result/inspection/deck.itd`. Enter parent X 11, Y 13 and choose **Go**. With the image focused, press `0` for depth 0. Expect 63, then press `]` for 64 at depth +1. Support means at least one nonzero byte across 17 depths. Check physical coverage and ink separately.

## Register your own inputs

Use only authorized, trusted, stationary files. Verify volume identity, alignment, axes, origin and winding independently. Keep jobs and results private. Use absolute physical paths without symlinks, commas, wildcards, trailing slashes or `.partial` components. Choose an absent output directory under an existing private parent outside the checkout, inputs and build.

Save a copy of `$DEMO/generated-job.json` as `$WORK/desktop-job.json`. Keep the [exact keys](contract.py) and `local-inspect-v1` format. Replace all example identities and coordinates. Use UTF-8 up to 64 KiB, integers and lowercase SHA-256 of exact bytes.

| Field | Required value |
| --- | --- |
| `meshPath`, `meshSha256` | A non-nested [unmasked mesh folder](../inspect/README.md#use-your-own-verified-local-inputs) containing only `meta.json` (≤64 KiB) and Float32 grids `x.tif`, `y.tif`, `z.tif` (≤96 MiB each). Record all four hashes. Never strip sidecars or masks to qualify. |
| `groupPath`, `group` | Point to the group root. Set `name` to its directory name, `groupSha256` to the hash of `zarr.json`, `arraySha256` to that of `0/zarr.json` and `codec` to `raw` or `vc-delta3d`. |
| `shape`, `step`, `sign`, `shift` | Full level-zero voxel counts `[Z,Y,X]`, each 1–262,144. Use the integer reciprocal of isotropic mesh scale for step (1–64), sign 1 and shift 0. Depths span −8 through +8 along the normal. |
| `target` | Zero-based parent pixels `x` right, `y` down, `width` and `height` each 1–2048. The parent extent on each axis is 1 + (knots − 1) × step. |
| `mode`, `buildSha256` | Use `"desktop"` and `null`. |
| `packetSha256` | Use an independently trusted digest for this request. Hash the exact [donor list](../localstore/packet.py) bytes followed by each stored cube’s binary SHA-256 digest in list order, skipping fills. If unavailable, use `null` and expect `preboundPacket: false` in the receipt. Never bypass a mismatch. |

**Volume profile.** Use [one OME 0.5 spatial ZYX series](../localstore/headers.py) with dataset `0` first and unit scale. The [Zarr v3 layout](../localstore/blocks/layout.py) uses uint8, fill 0, default `/` keys, 1024³ shards, 64³ cubes and a little-endian end index with CRC32C. Limit requests to 6,144 cubes, 64 shards and 3 GiB of selected encoded bodies. Allow up to 1.5 GiB of decoded blocks per job, plus the deck, intermediate files and receipts. Keep the entire output private.

**Decoding.** Raw uses bytes alone. The [compressed profile](../localstore/blocks/decode.py) adds [vc-delta3d](https://github.com/ScrollPrize/vc-delta3d/tree/v0.3.2) with predictor `fast`, quant 1 and matching group `zarr_transform` metadata. For stored compressed blocks, `"$PY" -I -B` must already see trusted `vc-delta3d==0.3.2`, its distribution metadata and native dependencies. The workflow enables site packages only for the compressed preparation step. It ignores user-site packages and `PYTHONPATH`. Nothing is installed.

## Run the reviewed job

~~~bash
JOB="$WORK/desktop-job.json"
OUT="$WORK/desktop-out"
JOB_SHA=$(sha256sum "$JOB" | cut -d' ' -f1)
"$PY" -I -B -S workflow/flow.py local "$NODE" "$CORE" "$JOB" "$JOB_SHA" "$OUT" &&
  sha256sum "$OUT/verified.json" "$OUT/result/inspection/deck.itd"
~~~

Repeat the exit and hash checks using this run’s JSON line. `generated: false` identifies the `local` command even with synthetic inputs. Check `jobSha256` against `$JOB_SHA` and `mode` against the job in `$OUT/verified.json`.

If refused during **registered job**, check the job digest, mode and step. For **input identity**, check mesh and header hashes. For **planning**, check the rectangle and required shards. For **packet verification**, check the expected packet against the trusted source.

The workflow refuses an absent required outer shard, even for intentional sparse storage. [Zarr-Python 3.5.0](https://zarr.readthedocs.io/en/stable/user-guide/arrays/#runtime-configuration) can also refuse missing shards with `read_missing_chunks=False`. In `donors/list.txt`, `-` denotes indexed zero fill. A stored all-zero cube has a `.raw` filename. Both can produce identical decks. Compare `packet.stored`, `packet.fills` and `packet.packetSha256` in the receipt. These checks cannot establish source freshness or completeness.

## Optional paths

**Native rendering.** Follow the [AVX2 build requirements](../inspect/native/README.md). Use a step-20 mesh (≤96 MiB combined), sides up to 1536 and a build directory on an executable filesystem. Build once on the target host.

~~~bash
BIN="$WORK/native-bin"
"$PY" -I -B -S inspect/native/run.py build "$BIN" &&
  sha256sum "$BIN/build.json"
~~~

After a clean `built: true` result, keep all three binaries together. Save a new reviewed job as `$WORK/fast-job.json` with `mode` set to `"fast"` and `buildSha256` set to the displayed file hash. For `direct`, change the job mode, filename and `MODE` together.

~~~bash
MODE=fast
JOB="$WORK/$MODE-job.json"
OUT="$WORK/$MODE-out"
JOB_SHA=$(sha256sum "$JOB" | cut -d' ' -f1)
"$PY" -I -B -S workflow/flow.py local "$NODE" "$CORE" "$JOB" "$JOB_SHA" "$OUT" "$BIN" &&
  sha256sum "$OUT/verified.json" "$OUT/result/inspection/deck.itd"
~~~

Repeat the local checks. Only native jobs append `"$BIN"`.

**Manual handoff.** After a successful separate [desktop plan](../inspect/README.md#use-your-own-verified-local-inputs), keep that guide’s existing `OUT` parent. Set `REQUEST_SHA` from the exact request bytes at planning, including the final LF. Set `GROUP` to the group root, `NAME` to its basename and `GROUP_SHA` and `ARRAY_SHA` to the two header hashes.

~~~bash
REQ="$OUT/request/request.json"
"$PY" -I -B localstore/prepare.py "$REQ" "$REQUEST_SHA" "$GROUP" "$NAME" \
  "$GROUP_SHA" "$ARRAY_SHA" "$OUT/donors"
~~~

Require exit zero, empty stderr, one `ok: true` JSON line and a verified list. Render with the same plan and apply the desktop checks.

~~~bash
"${BASE[@]}" "$CLI" render "$CORE" "$MESH" "$REQ" "$OUT/donors/list.txt" "$OUT/inspection"
~~~

This route omits the extra packet and index checks and the outer receipt.

Original workflow and guide developed with AI assistance under the [project MIT license](../LICENSE). The separately prepared [InkTab reader](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a), other dependencies and data retain their own terms.
