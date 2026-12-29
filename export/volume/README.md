# Prepare local CT blocks

Start with [Prepare the reader](../README.md#prepare-the-reader). Keep the same Bash session, `PY`, `NODE`, `E`, `WORK` and prepared `CORE`. The volume adapter also needs NumPy in that Python installation.

Use the full native **Z, Y, X** array at the mesh’s level and origin. Cropping renumbers voxels. The adapter preserves the native frame without resampling, transposing or changing intensities.

## Try a selection away from the origin

This optional example saves a small synthetic array in Fortran storage order. Its axes remain Z, Y, X. The subshell leaves the quick start’s `P` unchanged.

~~~bash
(
  P="$WORK/offset"
  "$PY" -I -B - "$WORK/offset.npy" <<'PY'
import sys
import numpy as np

a = np.full((83, 151, 349), 241, dtype=np.uint8, order="F")
a[64:, 128:, 192:320] = 0
z, y, x = np.ogrid[64:83, 128:151, 320:349]
a[64:, 128:, 320:] = 1 + (17*z + 11*y + 3*x) % 251
with open(sys.argv[1], "xb") as f:
    np.save(f, a, allow_pickle=False)
PY
  cd "$E"
  "$PY" -E -s -B -m volume "$WORK/offset.npy" "$P" \
    --name edge-zyx --start 64 128 192 --stop 83 151 349 \
    --voxel-size-zyx 9.5 8.25 7.75 --max-blocks 3
)
~~~

After exit zero, inspect `$WORK/offset`. Two verified empty blocks occupy global ordinals 33 and 34, so `volume.json` records `"emptyRuns":[[33,2]]`. The single file `blocks/1.2.5.raw` starts at voxel ZYX (64,128,320). It contains 19 × 23 × 29 physical voxels padded with zeros to 64³. This storage example has no matching mesh.

## Prepare your own packet

**Reserve `P` for the stand-in.** Choose an absent destination under an existing private parent. From `$E`, adapt only the `-m volume` command above. Replace its first two paths with the absolute path to your full source NPY and the new destination. Replace the volume name, bounds, spacing and block limit together. Supply each option once.

- Use a stationary, plain `uint8` NPY in C or Fortran order. Each axis must be 1–262,144 voxels. The volume name must match `[A-Za-z0-9][A-Za-z0-9_.-]{0,255}`. For a sparse source see [coverage](COVERAGE.md).
- Starts are inclusive multiples of 64. Exclusive stops must be multiples of 64 or the physical edge. The 4,096-block maximum includes empties. Budget 256 KiB per stored block plus metadata.
- After success, compare `selection.json` and `volume.json` with your source record. Verify the name, full shape, bounds and ZYX spacing in micrometres. Spacing is recorded only in `selection.json`. It cannot correct a registration error. Preserve failed attempts and choose fresh destinations.

## Match the sheet

Set these variables in the parent shell after preparation. Replace both paths and choose the intended shift count (1, 5 or 7).

~~~bash
MESH=/absolute/path/to/original-sheet
CT=/absolute/path/to/prepared-selection
K=1
~~~

`CT` contains `blocks/` and `volume.json` as siblings. `MESH` can point to an existing `mesh/` beside them or to the original sheet elsewhere. No files need moving. Use direct absolute paths without links. Keep the mesh, blocks and kit separate and non-nested. Keep the executable, core, profile, graph and job outside those three directories.

Use the complete, unmasked original folder with exactly `x.tif`, `y.tif`, `z.tif` and `meta.json`. Stop if a mask, additional channels, ambiguous validity or uncertain orientation could affect the sheet. Never remove files to make a folder pass. Compatible uncompressed float32 strips are read in logical row order in memory. Verify level, axes, winding and origin independently.

For a step of 16, an example metadata record is `{"name":"sheet-01","scale":0.0625}`. Supply a name or fallback UUID. The scale must be isotropic with integer reciprocal 1–64. Use finite XYZ triples that are all positive or all nonpositive with at least one negative component. All-zero triples are rejected. Check the [mesh limits](../host/GUARDS.md#mesh-and-blocks) and [TIFF requirements](../kit/stream/command/mesh.cjs).

[Check reached blocks](COVERAGE.md#check-reached-blocks) if needed. Follow [Use another sheet](../host/README.md#use-another-sheet). Replace the example’s input and shift arguments together with `--mesh "$MESH" --blocks "$CT/blocks" --volume "$CT/volume.json" --k "$K"`. Set the call allowance for this sheet, select an in-bounds review point and use fresh job, verdict and HTML paths. [Confirm completion](../host/README.md#confirm-completion) before review.
