# Repair an ITD1 depth deck after a surface edit

Use `repairkit` when **only the surface changed**. A trusted controller renders the requested crops and checks the rebuilt deck. The Python API works in memory. Use it to refresh a complete deck without choosing the changed rectangles by hand.

## Try the generated example

Use CPython 3.12 with the standard library.

~~~sh
python -I -B -S /trusted/root/repairkit/demo.py
~~~

Expect exit zero, empty stderr and one JSON object with `ok` true and `matched` true, two patches, 3,410 sites, 57,970 samples and ten refusal labels. The demo checks two generated edits against an analytical reference without native rendering.

## What to save before pruning the cache

Keep the original native result directory with `grid.sk20`, `deck.itd`, `mesh-request.json` and `COMPLETE.json`. Save the successful terminal report and exit status. Keep an independently trusted record of the exact scene, volume version, coordinates, original list and executable identities.

For every block address, retain its verified decoded SHA-256 or a certified fill declaration. The native inventory digest alone cannot verify a subset after you discard the bodies. Resolve new addresses against a trusted source for that exact snapshot. If that changes the job record, update the context and plan again. When the original snapshot is uncertain, stop.

Prepare the revised SK20 with the regional check and full-sheet packing stages in [the native controller](../inspect/native/run.py). Stop after packing. For geometry alone, the guard accepts a list containing one newline, with no declared cubes. It authorizes no sampling. Require agreement between the regional grid digest, the full packer’s digest and the saved grid bytes. These are developer steps. The library neither reads a mesh nor launches the controller.

## Check the inputs

Independently confirm the whole [ITD1 deck](../inspect/FORMAT.md) `previous` came from exactly `old_grid` with the same CT snapshot, physical frame, registration, preprocessing and renderer. Hashes and matching headers alone cannot establish this. A CT change outside the crops would leave stale samples.

* Use immutable `bytes` for `previous`, `old_grid` and `new_grid`. Both processed SK20 v1 grids require identical headers, parent coverage and absolute target `(x, y, width, height)` in zero-based parent pixels, 1–1536 per side. Prepare positions and normals with the full neighborhood before cropping.
* Keep step 20, **sign +1**, shift 0. Planes `d = 0…16` sample `P + (d - 8) N` in order from −8 through +8.
* Use full CT voxel counts `shape = (Z, Y, X)`, a tuple of built-in `int` values 1–262144.
* Supply a plain `pins` dict with exactly four independently approved lowercase SHA-256 hex digests. `previous`, `old` and `new` pin the respective bytes. `context` pins the controller’s canonical record binding this revision, correspondence, CT inventory, sampling settings and executables. The controller must verify that record.

## Plan the crops

Make the trusted package parent importable in your controller.

~~~python
from repairkit import plan, finish

requests = plan(previous, old_grid, new_grid, shape, pins)
~~~

Each request is a dict with an opaque SHA-256 `id`, absolute XYWH tuple `box`, recut SK20 bytes `grid` from `new_grid` and sorted tuple `keys` of global `(bz, by, bx)` tuples. The plan returns up to 64 disjoint crops in row order. Coverage can include unchanged sites and unused cubes.

## Render each request

Follow the [native build and input guide](../inspect/native/README.md). Use pinned Linux x86-64 AVX2 binaries, private stationary single-link files, absolute paths and fresh outputs. Write `request["grid"]` unchanged to `GRID`. Write exactly `request["keys"]` in order to `LIST`, one ASCII line per key with single spaces and final LF.

* `bz by bx basename` names a distinct verified sibling file of 262144 decoded uint8 bytes, 64³, X fastest, zero overhang. Check each address and digest against the approved CT inventory.
* `bz by bx -` requires independently certified zero fill. Stop on unknown keys. Missing files never authorize fill.

Verify each executable, arguments and unchanged inputs. Require exit zero, empty stderr and one JSON report per child. Set `LEFT, TOP, W, H` from `request["box"]`. Call the packed-grid binary directly because the full wrapper repacks the mesh.

~~~sh
"$BIN/fast" render "$Z" "$Y" "$X" "$GRID" "$LIST" "$PATCH" 1
~~~

Before readback, check the render report.

* Require `complete` and `verified` true, ITD1, fused AVX2, one thread and matching registration.
* Match `blocks`, `stored` and `zeroBlocks` to the list. Check `blockBytes = stored*262144` and `outputBytes = 32 + 18*W*H`.
* Check `0 <= supported <= active <= W*H`. Set `COUNT` to the reported `supported` integer.

~~~sh
"$BIN/equal" "$PATCH" --expect "$W" "$H" "$LEFT" "$TOP" 1 0 --supported "$COUNT"
~~~

Require `verified` and `registration_compared` true with matching registration, support and `bytes`. Only then bind each ID to the reopened patch bytes and the launcher’s independently captured lowercase SHA-256 hex digest. A wrong render endorsed for the same box is undetectable.

## Finish and check the whole deck

Keep inputs and pins fixed. Supply `replies` as a list of `(id, deck_bytes, expected_sha256)` tuples, once per request in any order. For an empty plan pass `[]` to retain the original deck.

~~~python
updated = finish(previous, old_grid, new_grid, shape, pins, replies)
~~~

Each patch replaces support and all 17 planes including zeros. The API recounts support and updates the CRC. A supported site has a nonzero rounded sample. Valid geometry can yield all zeros.

Write `updated` to a fresh file, close it and compare every reopened byte with `updated`. Repeat only the verifier checks for the full target.

~~~sh
"$BIN/equal" "$UPDATED" --expect "$FULL_W" "$FULL_H" "$FULL_LEFT" "$FULL_TOP" 1 0
~~~

Record the accepted deck and new grid together. The updated deck requires its own record. Neither the native completion record nor a direct-export receipt transfers to it. Proving equality to a full render requires comparing every byte independently.

Stop on `ValueError`, failed checks or uncertain authority. Resolve missing evidence first. Use a separately verified full job for incompatible edits or exceeded limits. Each crop requires 1–6144 keys including fills.

Original code and guide developed with AI assistance under the [MIT license](../LICENSE). No external data included. Separate inputs and dependencies retain their own terms.
