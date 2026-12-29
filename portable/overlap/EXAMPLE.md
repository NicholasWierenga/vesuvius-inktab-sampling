# Compare two samplers on one generated region

Use the [portable guide](../README.md#try-it-with-generated-coordinates) to prepare the verified reader. In that guide’s Bash command, keep the source check and reader loading unchanged. Replace the last two JavaScript lines, beginning with the import of `demonstrate`, with these lines.

~~~js
const {demonstrateOverlap} = await import(pathToFileURL(join(code, 'overlap', 'example.mjs')).href)
console.log(JSON.stringify(await demonstrateOverlap(host.InkCore)))
~~~

The generated comparison needs no model or scan. It is more work than the small example in the parent guide. Require exit zero and this single JSON line.

~~~json
{"route":"overlap","fallbackObserved":true,"origins":25,"windows":125,"directionArrays":250,"logicalRequests":490,"blocksPerArm":8,"modelCalls":0}
~~~

A flat 65 × 65 grid at step 16 gives a 1,025 × 1,025 parent. The 512 × 512 rectangle beginning at (256, 256) needs five starts per axis from 128 through 640. The sampler retains the full windows. A repeating dark column and two columns visible at opposite depth extremes make the first and last shifts equally populated at different sites.

The check pairs one attempt from each sampler at a time. It compares ordered block addresses, masks, raw stacks and every Float32 word in both directions. It also normalizes a separately reversed raw stack and checks the mask locations and a ramp sample in each plane. Each sampler gets its own cache of eight blocks. All shifts remain live.

**How dispatch is checked.** In this version the overlap entry reads `options.write` once. Delegation passes the same options to the ordinary sampler, which reads that property again. The example counts those accesses without changing the returned callback. It first confirms delegation at zero cache and stops that probe at the first geometry callback, before reading a block. The live comparison then requires eligible geometry, a single read by the overlap entry and no evictions. This check depends on the current implementation. Revisit it if either entry changes. It does not count interpolation operations.

Keep the two samplers in the same JavaScript realm as the verified reader. This example checks preparation of detector inputs. It provides no inference, map, speed measurement or guarantee for a different grid. See [the overlap guide](README.md) for application use and the [project license](../LICENSE). AI assistance was used in preparing this example.
