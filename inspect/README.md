# InkTab · inspect a centered CT deck

Follow one sheet position through 17 stored CT samples. Open the local [viewer.html](viewer.html) from the repository’s `inspect/` folder in a desktop browser. It runs offline. Keep the [MIT notice](LICENSE) with any copy.

## Try the viewer offline

Choose **Try example**. The browser builds the **Generated example** in memory. You need no deck file or Node installation. The 103 × 67 grid spans parent X 9–111 and Y 11–77, with normal sign +1 and stack shift 0.

1. The probe starts pinned at parent (74, 32). At depth 0, **Stored value** reads **255**.
2. Press `]` once. At depth +1 the value falls to **134**.
3. Press Right to follow the stripe to (75, 32). The value returns to **255**.

Choose **Clear** to start over. Choose **Open local deck** from the empty screen or **Open deck** while inspecting a deck. Selecting or dropping a file clears the current deck even if the viewer rejects the file. Canceling the picker or dropping something without a file preserves the current view.

## Verify the desktop sampler on Linux

The browser example recreates the expected bytes directly. The desktop command takes a registered TIFXYZ sheet and verified local cubes, interpolates CT values, rounds them to bytes and writes an [ITD1 deck](FORMAT.md). Use this separate check to exercise the sampler.

Use Bash on little-endian Linux and Node **26.13.1**. From the repository root, follow [Prepare the reader](../export/README.md#prepare-the-reader) once. That step uses CPython 3.12.3 or 3.12.16 and a separate InkTab checkout. The required prepared reader SHA-256 is `b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af`. Keep that reader separate with its notices. The example requires no scan, model, web server or npm packages.

Continue in the same clean shell with `NODE`, `CORE` and `WORK` from that step. Keep `NODE_OPTIONS` and `NODE_PATH` unset or empty. Preserve LF endings in `example.sh` and the reader build inputs. Use canonical absolute paths without links, trailing slashes, commas or wildcards. Quote paths with spaces. The example directory must be **absent** under an existing private parent outside the repository.

~~~bash
KIT="$(pwd -P)/inspect"
RUN="$WORK/new-example"
bash "$KIT/example.sh" "$NODE" "$CORE" "$RUN"
~~~

Require exit zero, empty stderr and this single line.

~~~json
{"ok":true,"keys":4,"stored":3,"fill":1,"layers":17,"sites":6901,"supported":5416,"bytes":124250}
~~~

The example makes a flat four-file BigTIFF sheet with one padded LZW tile per axis, three stored cubes and one known-empty cube. It runs the planning and rendering commands. An independent check verifies the request’s registration, keys and depth masks, all stored samples, every support byte and the deck checksum against the expected field. Continue only if that check succeeds.

### Inspect the moving marker

Open `inspect/viewer.html` locally. Choose **Open local deck** and select `$RUN/result/deck.itd`. Expect a 103 × 67 grid. The local file opens at the center. Enter each **Parent pixel** below, choose **Go** to pin the probe, then press `0` for **Surface (depth 0)**.

| X, Y | Depth 0 reading | Try this |
| --- | --- | --- |
| 74, 32 | 255 | Press `]` to move one layer forward. Read 134. Press Right to follow the bright L to 255. |
| 50, 34 | 0, nonzero stack | Press `]` six times. The patch lights up at depth +6 with value 212. |
| 30, 32 | 0, all-zero stack | All 17 samples in this disk are zero. Toggle **Tint zero stacks** with `M`. |
| 56, 56 | 0, all-zero stack | This example uses confirmed zero fill here. Press Left. At (55, 56) the adjacent stored cube reads 127. |

The **Stored value** is a single layer’s byte. A **Nonzero stack** means at least one of the 17 samples is nonzero. Amber marks an **All-zero stack**. A rounded sample, a zero in the source, verified fill or an absent surface can yield zeros. The display cannot determine the cause or identify ink.

Edits to **Parent pixel** X and Y stay pending when you change depth. The profile and stored value still follow the selected site. Choose **Go** or press Enter in either field to pin the new site at the current depth. Press Escape in either field or on the image to discard pending edits and keep the current site pinned. Clicking a site or using the arrow keys on the image replaces pending edits with the coordinates of the selected site.

Click to pin or release the probe. Moving outside the image retains the last sampled site. Drag to pan. Use `F` to fit. At reduced scale some sites have no displayed pixel. The viewer hides the marker for those sites and keeps the exact readout. Choose **1:1** for one canvas pixel per site. When just part of a site is visible the marker stays inside the visible part.

Focus the image and use arrow keys to move and pin, brackets for depth, and Escape to release when no edits are pending. Parent X increases right and Y down. This example's surface is layer 9. With a shifted ITD1 stack, signed depth zero is layer 9 minus the shift. Mesh offset multiplies signed depth by the normal sign. Both are sample steps. The settings in a deck cannot verify its physical registration.

## Use your own verified local inputs

Keep the same `KIT`, `NODE` and `CORE`. Use an existing private output parent under your exclusive control. Keep input directories separate and stationary. Replace **all** illustrative dimensions and coordinates. Supply the full voxel shape in **Z Y X** order, each axis 1–262,144, followed by zero-based **left top width height** in parent pixels. Each rectangle side can be 1–2048. The command uses sign +1 and shift zero.

~~~bash
MESH=/absolute/path/to/complete-sheet
OUT=/absolute/path/to/private/output-parent
INPUT=/absolute/path/to/verified-cubes
BASE=("$NODE" --permission --no-addons --allow-fs-read="$KIT"
      --allow-fs-read="$CORE" --allow-fs-read="$MESH"
      --allow-fs-read="$OUT" --allow-fs-write="$OUT")
CLI="$KIT/desktop/cli.mjs"
BOX=(4096 8192 8192 640 960 1536 1536)
"${BASE[@]}" "$CLI" plan "$CORE" "$MESH" "${BOX[@]}" "$OUT/request"
~~~

The source directory must contain exactly `meta.json` and `x.tif`, `y.tif`, `z.tif`. Never remove sidecars or masks to qualify a sheet. Require an unmasked Float32 grid per axis and an isotropic scale with integral reciprocal 1–64. Use UTF-8 metadata up to 65,536 bytes. Each required XYZ triple must be all positive, all NaN or all nonpositive with at least one negative component. An all-zero triple fails. Check winding, origin, level and alignment independently.

Accepted profiles include compatible uncompressed classic TIFF or BigTIFF strips and little-endian BigTIFF with one padded, top-left, single-channel LZW tile per axis, LONG8 tile offset and byte count, floating predictor 3 and tile dimensions divisible by 16 and at most 1024. A tiled plane is decoded in full.

After successful planning, `request/request.json` lists sorted global `keys` in block ZYX order. Each corresponding `depthMask` bit d marks a required positive-weight source contribution at depth d − 8. Provide exactly those keys in `$INPUT/cubes.txt`. Use one line per key, single spaces and no header. The generated example uses

~~~text
0 0 0 0.0.0.raw
0 0 1 0.0.1.raw
0 1 0 0.1.0.raw
0 1 1 -
~~~

Use UTF-8 without a byte-order mark and unsigned decimal indices without leading zeros. Give each stored cube a distinct sibling filename, unique even when ignoring case. Use ASCII letters, digits, dots, underscores or hyphens, starting with a letter or digit. Each cube contains 64 × 64 × 64 decoded uint8 bytes, X fastest, with physical overhang zero. Use `-` only for independently confirmed fill. Reject unknown blocks. An empty request takes one empty line. Verify the original bytes and their assignments independently. The command reads decoded cubes, with a 256-cube cache and a limit of 65,536 distinct keys.

~~~bash
"${BASE[@]}" --allow-fs-read="$INPUT" "$CLI" render "$CORE" "$MESH" \
  "$OUT/request/request.json" "$INPUT/cubes.txt" "$OUT/inspection"
~~~

The command recomputes the request before reading cube bodies. When the exact list is already available, use `make` in place of the two commands.

~~~bash
"${BASE[@]}" --allow-fs-read="$INPUT" "$CLI" make "$CORE" "$MESH" \
  "${BOX[@]}" "$INPUT/cubes.txt" "$OUT/direct"
~~~

Accept only a fresh `deck.itd` after exit zero, one successful JSON line and empty stderr. Each destination directory must be new. Ignore all files from failed attempts. Even a readable `.partial` can belong to a failed job. Preserve failures privately. Renaming follows checked readback and source confirmation. No power-loss guarantee is provided.

Keep decks, requests and screens private. They can reveal source content and coordinates. The page does not upload or save data. **Clear** resets the display. Browser and operating-system history are outside its control.

## Four-worker CPU option

For sheets with a 20-pixel knot spacing, the [native commands](native/README.md) build the same deck format on little-endian Linux x86-64 with AVX2. They prepare normals in Node and sample the requested rectangle with four CPU workers. Both the direct and vectorized commands independently reopen the result. Run the native example first. It uses a different sheet from the desktop example above.

## Related tools and credit

For normalized detector inputs in both depth orders, see the separate [portable sampler](../portable/README.md). The inspector uses stored CT values and does not run a detector.

Copyright © 2026 Exact Chunk Planner contributors. Original software under the [MIT license](LICENSE), developed with AI assistance. The desktop sampler uses the Sheet interface from [pifulicaa/InkTab](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a) under its own terms. No prepared reader, real imagery, model weights or predictions are included.
