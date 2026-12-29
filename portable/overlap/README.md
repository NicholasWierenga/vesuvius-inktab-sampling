# Reuse overlapping InkTab tiles

Use this sampler for a 512 × 512 region covered by 25 regular parent tiles at five depth shifts. Adjacent tiles share half their width or height. You can reuse raw samples across tiles while keeping the original reader’s normalization separate for each window.

Keep this directory inside `portable/`, next to [panel.mjs](../panel.mjs) and [planner.mjs](../planner.mjs). Follow the [portable guide](../README.md) to prepare the reader, verify registration and connect a block source.

## Check the overlap path

Run the [generated example](EXAMPLE.md) with the prepared reader. It checks one 25-tile region against the ordinary sampler, including the raw samples, support bits and both depth orders. It also checks that disabling the cache selects the ordinary path. No scan or model is required.

## From an existing sheet

For example, a parent with 65 knots on each axis at step 16 spans 1,025 pixels per axis. The target below needs tile starts 128, 256, 384, 512 and 640 on each axis. Use the unedited parent sheet with its final sign. The imports assume your module is in the repository root.

```js
import {fromSheet, sample} from './portable/overlap/panel.mjs'
import {selected} from './portable/overlap/route.mjs'

export async function prepare(C, sheet, local, write, signal) {
  const target = {x: 256, y: 256, width: 512, height: 512}
  const packet = fromSheet(sheet, local.shape, target, 5)
  const cacheBlocks = 384
  const overlap = selected(packet.spec, packet.xyz, cacheBlocks) !== null
  const result = await sample(C, {
    ...packet, cacheBlocks, chunk: local.chunk.bind(local), write, signal
  })
  return {target, overlap, ...result}
}
```

The optional `selected` check predicts dispatch only. With a regional reader, use `region` and supply its exact knot rectangle, including the halo, as interleaved little-endian Float32 XYZ bytes in a `Uint8Array`. The ordinary `plan` lists potential requests, including shifts a blank may skip.

## When reuse applies

- Use `k = 5`, either sign and a cache of 1–384 blocks. The default cache size is zero.
- All 25 origins must form a complete 5 × 5 grid on the parent’s 128-pixel lattice, ordered by row then column. Their 768 × 768 union must fit. An extra clamped tile can change the grid.
- Other valid layouts, planar XYZ, larger halos and zero cache use the ordinary sampler automatically. Keep every contributing tile. Invalid inputs can still throw.

Two rows of six 128 × 128 cells cover the active tiles. With all shifts live and no evictions, 36 cells supply 100 tile quadrants. Each cell starts with 17 depths and adds two per new shift. Every reached window retains its full ordered block checks.

After the first eviction, raw reuse is limited to shifts within each origin for the rest of the call. Check `result.totals.evictions` when choosing a cache size. If blocks keep getting evicted, the ordinary sampler may be a better fit.

## Delivery and memory

Use one stationary source. `local.shape` is the full Z,Y,X volume shape. `chunk(z,y,x)` takes block indices and returns a verified 64³-byte `Uint8Array`, X fastest, zero padded at the physical edges. Cache hits skip the callback. Keep promised bytes stable through copying. **Return null only for confirmed fill.** Reject unknown or unavailable blocks. The ordinary limits apply, including 128 blocks per window and 4,096 distinct blocks per call.

The sampler awaits `write` for each reached shift in order −4, −2, 0, 2, 4. The first blank (`n === 0`, null directions) ends that origin. Record it and skip prediction. Live windows supply owned raw bytes, a mask and both Float32 depth orders. Blend full windows in parent coordinates. A thrown error, rejection or literal `false` from `write` stops sampling. Earlier writes remain. Finalize only after sampling and consumer closure succeed.

Budget about 11.7 MiB for overlap and tile geometry buffers and 9.625 MiB per live output. Each cached byte block costs 256 KiB, up to 96 MiB at the example setting. A burst can add up to 32 MiB of new block copies before eviction. Allow separately for the sheet, source, normalization, retained outputs and runtime. Consume each window promptly.

[MIT license](../LICENSE)
