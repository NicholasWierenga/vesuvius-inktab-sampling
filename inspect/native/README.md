# Build a local inspection deck with four CPU workers

Make a [17-plane ITD1 file](../FORMAT.md) for one rectangle on an unmasked, pitch-20 sheet. Supply a trusted, complete TIFXYZ mesh, its registration and a verified local cube inventory. This optional Linux path works offline and uses no model.

## Build once and check a generated sheet

Use a trusted copy of the entire `inspect/` directory. Preserve the original file bytes, including line endings. The build checks these bytes before compiling. Use little-endian Linux x86-64 with AVX2, a recent C++20 `/usr/bin/g++` with OpenMP, Linux headers, the `libz.so.1` runtime for the reader link, CPython 3.12 with zlib and Node **26.13.1**. Use a local filesystem with no-replace rename support. Both builds target the current CPU. Build on the machine where you will run. Use a clean environment with four available logical CPUs.

[Prepare the exact reader](../../export/README.md#prepare-the-reader) with your own InkTab checkout. Keep its notices with the private build. Use the same Bash session, with `PY`, `NODE`, `WORK` and `CORE` set as in that guide and the repository root as your working directory. The reader must be the prepared 45,632-byte core. Use canonical absolute paths without symlinks, wildcards or commas. Quote paths containing spaces.

~~~bash
N="$(pwd -P)/inspect/native"
BIN="$WORK/native-bin"
"$PY" -I -B -S "$N/run.py" build "$BIN"
"$PY" -I -B -S "$N/example.py" "$NODE" "$BIN" "$CORE" "$WORK/native-check"
~~~

Build checks [the source manifest](sources.json) and records the three executable hashes. The generated check compares every byte of the two renderers' outputs to an analytic flat-sheet calculation. It also withholds a required empty declaration. Require successful exits, empty stderr, a build report with `built` true, then a check with `both` and `missingRefused` true, 3,589 supported sites and 69,674 bytes. The [ordinary desktop example](../README.md) has a different pitch. Keep it unchanged.

## Supply your own authorized inputs

Replace the paths and **all seven numbers**. Use full physical voxel counts in **Z Y X** order, then zero-based **left top width height** in parent pixels. The following numbers describe the generated geometry and are illustrative. Choose an absent output directory under an existing private parent, separate from all inputs and software.

~~~bash
MESH=/absolute/path/to/complete-sheet
LIST=/absolute/path/to/cubes/cubes.txt
BOX=(64 128 128 11 13 73 53)
"$PY" -I -B -S "$N/run.py" fast "$NODE" "$BIN" "$CORE" "$MESH" "$LIST" \
  "${BOX[@]}" "$WORK/new-result"
~~~

Use `direct` instead of `fast` for the four-worker scalar sampling control, with another new destination. Both require AVX2. Both use sign +1, shift 0, signed offsets −8 through +8, the same grid packing and independent final reader. Neither automatically switches to another method.

**Accept only after exit zero, empty stderr, one JSON line with `complete` true and a matching `COMPLETE.json` product record.** The result is `new-result/deck.itd`. Support means at least one nonzero rounded byte in the stack. A zero stack can occur on valid geometry. Preserve failed attempts separately. A finished-looking file alone does not establish success. No crash durability guarantee.

## Limits and trust

- Supply exactly `meta.json` (≤64 KiB) and three single-channel Float32 planes `x.tif`, `y.tif`, `z.tif`. Use a common top-left grid and scale `0.05` or `[0.05,0.05]`. Both the combined file sizes and 12 bytes per knot must fit 96 MiB. Each target side is 1–1536. Parent size on each axis is 1 + 20 × (knots − 1). Never remove masks or change scale to qualify.
- Use the [desktop TIFF profile](../README.md#use-your-own-verified-local-inputs). Both the regional reader and the prepared full-sheet reader must accept the files and agree on the packed grid. Prefer uncompressed classic little-endian Float32 strips for interchange. Positive finite XYZ triples describe points. Holes are three NaNs or three nonpositive coordinates with at least one negative. Finite magnitudes must be ≤262144. The full packer checks the whole grid.
- Use [the desktop cube list](../README.md#use-your-own-verified-local-inputs) with at most 6,144 entries. Full physical extents must be 1–262144 per axis. Each line gives `bz by bx basename` or `bz by bx -` for independently verified zero fill. Each file is a distinct sibling of the list, 64³ decoded uint8 bytes with X fastest and zero overhang. Use the desktop planning command if you need the required addresses. The native command accepts a sufficient superset and reads every listed file. A missing positive-weight donor blocks completion. Never infer fill from a missing file.
- The extra checks read the inventory before rendering and compare full-sheet packing with a regional halo check. They add work. Reserve memory for up to about 1.6 GiB of native block storage, plus process and filesystem overhead. The input hashes record local bytes and cannot prove authorization, volume identity, sign or physical alignment. Verify those independently. Use private stationary directories and single-link files throughout. The Node helpers run with scoped permissions. The compiler and native executables are trusted local programs.
- Keep all generated grids, receipts, decks and input identities private. If validation fails, check the reported phase, layout, dimensions and inventory. Do not change the source manifest to bypass a refusal.

## Credit

Copyright © 2026 Exact Chunk Planner contributors. Original extension and headers under the [MIT license](LICENSE), developed with AI assistance. The separately prepared [InkTab](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a) reader provides TIFF decoding and sheet geometry. Retain its LICENSE and PLANNER-LICENSE.txt. Input rights and attribution are separate. No upstream endorsement is implied.
