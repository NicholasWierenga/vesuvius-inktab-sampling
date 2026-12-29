# Distinguish empty blocks from missing data

A storage library can return zeros for missing chunks. Verify the source inventory, volume, level and axis order before using a sparse local copy.

| Evidence for an in-volume block | Packet contents |
|---|---|
| Complete read with some nonzero data | One `blocks/z.y.x.raw` file, 64³ bytes with X fastest. Only overhang beyond the physical edge is padded. |
| Verified all-zero read or independently certified empty block | An `emptyRuns` entry in `volume.json` and no raw file. |
| Outside the selection | Neither a file nor a declaration. A later request for that address fails. |

Each `[first,count]` run refers to the full volume grid. With `NY = ceil(Y/64)` and `NX = ceil(X/64)`, the ordinal of block `[z,y,x]` is `(z * NY + y) * NX + x`. Never invent a zero file or declare an unknown block empty.

## Supply a sparse inventory

Use a trusted local provider with native ZYX shape, NumPy `uint8` dtype and three-axis slicing that returns complete unmasked NumPy arrays. The helper assumes regular native chunks starting at the origin. Check logical chunks individually even in a sharded store.

Suppose `local` has shape `(64,64,159)` and chunk size `(32,64,48)`. Selecting X in `[64,159)` reaches two output blocks. Native X chunk 2 spans `[96,144)` and intersects both. Use verified **native ZYX chunk indices** in the disjoint sets. Run your code from `$E` with `destination` set to a fresh absolute path.

~~~python
from volume import prepare
from volume.inventory import inventory_coverage

present = {(0, 0, 1)}
zero = {(1, 0, 1), (0, 0, 2), (1, 0, 2), (0, 0, 3), (1, 0, 3)}
coverage = inventory_coverage((32, 64, 48), present, zero)
root = prepare(local, destination, name="example-grid",
               start=(0, 0, 64), stop=(64, 64, 159),
               voxel_size_zyx=(8, 8, 8), coverage=coverage, max_blocks=2)
~~~

The first output block mixes stored and certified-zero chunks. The second is wholly certified empty. Omit a required chunk from both sets and preparation stops before reading any voxels.

### What the adapter checks

Import both functions from the same loaded package and pass the `inventory_coverage(...)` result directly to `prepare`. In a mixed block, nonzero data in any certified-zero portion stops preparation. Above, ZYX `(0,0,64)` may contain data, while `(40,0,65)` must be zero. Wrapping the helper loses that subregion check. Dense arrays and NPY files also check the wholly empty second block. A provider skips that read, so the empty declaration remains your responsibility.

## Check reached blocks

Use the [prepared reader](../README.md#prepare-the-reader). First [set `MESH`, `CT` and `K`](README.md#match-the-sheet) for the intended sheet in the current Bash session. Keep the inputs stationary through export. The following check adds one sampling pass without running a model.

~~~bash
CHECK="$E/check-blocks.cjs"
"$NODE" --permission --no-addons --allow-fs-read="$CHECK" \
  --allow-fs-read="$E/kit" --allow-fs-read="$CORE" \
  --allow-fs-read="$MESH" --allow-fs-read="$CT/blocks" \
  --allow-fs-read="$CT/volume.json" "$CHECK" \
  "$CORE" "$MESH" "$CT/blocks" "$CT/volume.json" "$K"
~~~

- Exit 0 with `readable` on stdout confirms only the requests reached. A blank stops later shifts at that origin. Even a sheet with zero supported windows can be readable. Check the dimensions, `k`, `windows`, `blanks`, `blocks.reads` and `blocks.empty`. Repeated visits can count a block more than once. Neither this check nor host setup authenticates the raw CT.
- Exit 2 with `missing` on stderr identifies one required block in ZYX order. For example, `[1,0,0]` means `1.0.0.raw`. The origin is sheet X,Y and the signed shift is along the surface normal. Verify the source and [prepare a wider selection](README.md#prepare-your-own-packet) if needed.
- Exit 2 with `refused` gives a reason without proving a missing block. Each burst allows 128 distinct in-volume blocks, including declared empties. Expanding the selection cannot fix `burst-limit`. Other failures leave coverage unconfirmed.

For the [custom model command](../host/README.md#use-another-sheet), use the same inputs and `K`. Set `--max-calls` to at least the reported `maxCalls`, even if `equivalentCalls` was lower.
