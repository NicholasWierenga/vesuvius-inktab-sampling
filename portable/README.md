# Prepare an InkTab region on the parent grid

Use this library to send a local detector the complete 17-layer inputs for a rectangle on an existing sheet. Cutting out a new sheet can move tile boundaries and change normals near the cut. The sampler retains the parent tile origins, including the last clamped start, and reads enough neighboring knots to compute the normals.

For each live window it supplies a mask and two normalized arrays, one in each depth order. With five shifts it evaluates 17 depth positions initially and two new positions for each later shift. That is 25 positions per eligible ray when all five shifts run. A caller that samples all five windows separately evaluates 85. An eager 25-layer stack can also reach 25. This library can stop at the first blank before reaching the remaining shifts. Position counts alone do not predict elapsed time.

The two ES modules handle sampling. Your application provides an authorized reader, registered geometry, a matching CT block source and a consumer. It owns model execution, blending and output. This package does not install a browser feature or change the detector.

## Try it with generated coordinates

The example tests a one-pixel region at (512, 16) on a 641 × 193 generated sheet. The last two tiles start at X = 384 and 385. It compares the sampler against full-parent `Sheet.tile` calls on the same generated blocks, including masks, raw stacks and both direction inputs. It also checks known fill and a missing block. No model or scan is needed.

Use the [reader preparation instructions](../export/README.md#prepare-the-reader) from the repository root. Keep that shell open with `NODE` and `CORE` set. The reference is little-endian Node 26.13.1 with the exact reader prepared from [InkTab 3d55d72](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a). Use trusted local files and keep the reader's notices with it.

~~~bash
CODE="$(pwd -P)/portable"
"$NODE" --permission --no-addons \
  --allow-fs-read="$CODE" --allow-fs-read="$CORE" \
  --input-type=module - "$CODE" "$CORE" <<'JS'
import {readFileSync} from 'node:fs'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {createHash} from 'node:crypto'
import {compileFunction} from 'node:vm'

const [code, core] = process.argv.slice(2)
const source = readFileSync(core)
const digest = createHash('sha256').update(source).digest('hex')
if (digest !== 'b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af')
  throw Error('Check the prepared reader')
const host = Object.create(null)
compileFunction(source.toString('utf8'), ['window', 'fetch', 'navigator'])(host)
const {demonstrate} = await import(pathToFileURL(join(code, 'example.mjs')).href)
console.log(JSON.stringify(await demonstrate(host.InkCore)))
JS
~~~

Expect the following line after a successful exit.

~~~json
{"starts":[384,385],"supportedPerLiveWindow":49408,"live":{"attempts":10,"directionalInputs":20,"requests":40,"loads":4},"fill":{"attempts":2,"directionalInputs":0,"requests":8,"loads":4},"missingRejected":true}
~~~

## Connect your own consumer

Keep `panel.mjs` and `planner.mjs` together. Pass the full prepared `InkCore` object as `C` in the same JavaScript realm. The library checks for `TILE === 256`, a `Sheet` constructor and `_normalise`. It relies on the reference normalization being independent of depth order. The example also needs `Sheet.tile`. Recheck byte equality before using a different reader or normalizer.

### From an existing sheet

First verify the TIFXYZ registration, CT level, voxel coordinates and orientation. Use an unedited parent with its final sign already set. The helper copies the processed XYZ positions in the required rectangle and rebuilds normals. It cannot recover discarded source bytes or custom normal edits.

~~~js
import {fromSheet, sample} from './panel.mjs'

export async function prepare(C, sheet, local, target, write, signal) {
  const packet = fromSheet(sheet, local.shape, target, 5)
  return sample(C, {
    ...packet, chunk: local.chunk.bind(local), write, signal, cacheBlocks: 64
  })
}
~~~

Use integer parent pixels for `target = {x, y, width, height}`, including the starting pixel and excluding the upper bounds. Keep the target with your result. An origin can lie outside the target. Preserve the full windows during processing and clip contributions in parent coordinates.

### From a regional knot reader

~~~js
import {region, plan, sample} from './panel.mjs'

const spec = region({w, h, step, shape, sign, k}, target)
const xyz = await readKnotRectangle(spec.left, spec.top, spec.cropW, spec.cropH)
const packet = {spec, xyz}
const possible = plan(C, packet)
const result = await sample(C, {...packet, chunk, write})
~~~

Here `w,h` are parent knot counts, `step` is the integer pixel spacing, `sign` is +1 or −1 and `k` is 1, 5 or 7. Supply the original row-major XYZ coordinates for the returned knot rectangle as little-endian Float32 triples in a Uint8Array or three byte views ordered X,Y,Z. Preserve holes and global coordinates. The rectangle includes the smoothing halo and all interpolation neighbors.

Your `readKnotRectangle`, `chunk` and `write` functions own I/O. The optional `plan` reports all potential keys, including shifts a blank can skip. For full coverage use `region` or `fromSheet`. A hand-built list of origins can omit contributors.

### Block and output contracts

- `shape` gives full voxel counts in Z,Y,X order. `chunk(z,y,x)` takes block indices and returns a verified 64³-byte Uint8Array, X fastest, zero padded at the volume boundary. A promise is fine. Up to 128 reads can be pending. Keep each buffer stable through settlement and copying. Use a single stationary source.
- **Return null only for independently confirmed fill.** Reject a missing, unavailable or ambiguous block. A loader that also returns null on read failure needs a separate inventory check. A wrong sample can leave the support mask unchanged.
- The sampler awaits `write(attempt)` once per reached shift. The record contains `index, x, y, shift, geometry, n, keys, fill, vol, mask, forward, reverse`. Tile starts are absolute, keys include cache hits and `n` counts supported mask positions. A live raw stack holds 17 × 256 × 256 bytes. The two normalized Float32 arrays have shape [1,1,17,256,256]. Consume forward before reverse, with no extra normalization or flip.
- A blank has an all-zero 256 × 256 mask, `n === 0` and null direction arrays. The raw stack is null for missing geometry or allocated for an all-zero result. Record the blank and skip prediction. Sampling continues at the next origin.
- A thrown error, rejected promise or literal `false` from the sink stops the call. For a writable stream, handle backpressure inside the sink and wait for acceptance. Use `AbortSignal` for cooperative cancellation. Earlier writes survive a stop. Finalize results only after sampling and sink closure both succeed.
- The result contains `spec` and `totals`. The `calls` count refers to prepared directional inputs. It does not establish that a model processed them.

## Limits and credit

The module accepts a knot spacing of 1–64 pixels, at least two knots per axis, up to 1,048,576 cropped knots, 64 tile origins, 128 donor blocks per window and 4,096 distinct blocks per call. The maximum CT axis is 262,144 voxels. The optional per-call cache holds 0–384 blocks. Its default is zero. A second cache can duplicate storage when blocks are already resident. The block limit does not bound total memory.

The [project MIT license](LICENSE) covers the sampler, planner, generated example and guide. AI agents implemented, tested and reviewed this contribution. [InkTab](https://github.com/pifulicaa/inktab/blob/3d55d7247aa55248738a15c35e01be9cd0f0383a/LICENSE) supplies the separate sheet and normalization interfaces under its own license. Keep source notices and follow the terms governing your inputs and derived products.
