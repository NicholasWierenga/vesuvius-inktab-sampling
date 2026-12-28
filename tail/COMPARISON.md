# When does depth reuse pay off?

Use the two-plane cursor if each shift must wait for the preceding one before requesting more input. Its advantage is total work compared with repeatedly sampling 17 planes. With a complete local volume, preparing the full depth at once can be faster. No user-facing speedup or improvement in ink detection has been established.

## Preparing inputs on a published surface

We tested the sampler produced by this adapter in a serial Node.js 26 harness on Windows. It prepared six neighboring tiles on one published surface paired with its own CT. Both directions were normalized. No detector ran. The decoded source was already in memory, including explicit empty entries. Every window was active.

| Method | Five shifts, ms | Seven shifts, ms |
|---|---:|---:|
| Ordinary exact reader, repeated | 1,597 | 2,226 |
| Direct interior indexing, repeated | 864 | 1,216 |
| Two planes at a time, ordinary interpolation | 646 | 798 |
| **Two planes at a time, direct indexing** | **435** | **566** |
| First window, then remaining planes | 397 | 493 |
| One full slab | 383 | 475 |

Each time is the median for six tiles over 12 balanced rounds. The last two methods used direct indexing. The ordinary exact reader comes from the operator build. Upstream InkTab uses different block selection. The extra methods in this table are experimental controls.

The two-plane method with direct indexing took **49% and 53% less time** than direct indexing with repeated windows, by paired median reduction. It lost every round to both methods that prepared future depths early. The first normalized pair arrived 2.31 and 2.58 ms later than direct repetition, paired median delays of 10.25% and 11.39%. Both exceeded the preset limits of 1 ms and 10% together. **The primary speed test failed.** This measured internal inputs. The page can update a tile only after its depth loop finishes.

The first eligible strip was selected by a geometry and memory rule before reading CT intensities. We corrected the ordinary interpolation control and strengthened checks after intake and before sampling. Two untimed passes compared all attempted inputs, masks, support counts, reversals and normalized arrays to ordinary. Timed runs used lighter checks. Every shift's cumulative block set for the cursor matched ordinary. All methods eventually needed the same distinct blocks. No avoided downloads or early stops were demonstrated.

The measurements describe one strip on a previously encountered scan. Credit for the [Vesuvius Challenge data](https://scrollprize.org/data#licenses) used in private testing goes to Giorgio Angelotti and colleagues, *Vesuvius Challenge – CT Scans of Herculaneum Papyri*, the ESRF acquisition team and the surface contributors. This project distributes no source material or predictions.

## Through prediction and scoring on the same six tiles

In a separate test, a single Node caller sent both directions to floating-point Argus V3 through Python and ONNX Runtime on an RTX 5080 Laptop GPU. All methods processed the same tiles in a fixed order. The resulting strip excluded contributions from any neighboring tiles outside it.

| Time to completed strip | Five shifts, ms | Seven shifts, ms |
|---|---:|---:|
| Ordinary exact repeat | 3,320 | 4,689 |
| Direct repeat | 2,328 | 3,270 |
| **Two planes at a time** | **1,834** | **2,492** |
| First window then remainder | 1,780 | 2,438 |
| Full slab | 1,736 | 2,401 |

Each time is the median over ten warm jobs with the source already decoded. These clocks include preparing inputs, receiving model outputs, blending the overlap and completing the two sets of scores. Input and logit fingerprints, float accumulators, weights, masks, display bytes and threshold decisions agreed in the checked order. The jobs retained extra buffers for verification. An initial model call took about 54 seconds outside the comparison.

Through this endpoint, the cursor beat both repeated approaches in every paired round, saving a median 22.9% and 24.1% against direct repetition. It trailed the full slab by 4.3% and 4.2% and the remainder approach by 2.1% and 2.7%. Only the comparisons with repeated sampling passed. The timing rule for this test guarded the first completed tile. The earlier preparation test guarded first inputs. They answer different questions. This is a native strip benchmark on one machine. It does not establish identical results with concurrent writers or measure WebGPU, export time or a complete surface.

## A separate generated test with a detector

A native Windows harness used this two-plane sampler on a generated, fully supported sheet with two overlapping tiles. Node called Argus V3 through Python and ONNX Runtime on an RTX 5080 Laptop GPU. The two-plane method took 664 and 882 ms to finish at five and seven shifts, compared with 1,424 and 2,017 ms for ordinary repetition. The wide slab with direct indexing was fastest at 622 and 857 ms. Each figure is a warm median of ten runs. The two-plane method passed five of eight comparisons.

The first prediction pair arrived sooner than with the wide slab. It was internal to the test. Cold setup, browser scheduling, network waits and export time were outside this comparison. Changing the order of overlapping calculations can change floating-point sums. Retain the inputs and check the actual results before changing a workflow.

## Earlier CPU control timings

This table measures an earlier experimental two-plane control on single generated tiles. It does not time the source adapter in this folder. The exploratory alternative retained projected geometry across shifts. The control recomputed that geometry for each new pair. The [generated checks](CHECKS.md) evaluate the adapter separately.

For each 256 × 256 tile, the control samples 17 layers, then adds two layers only when another window is requested. It tracks support across all 17 layers, even if both incoming layers are empty. A second optimization uses direct indexing when all eight interpolation neighbors fit inside one block and the volume bounds.

### Median wall time in milliseconds

Each cell shows **five / seven** requested windows. Each median covers 12 balanced runs after warmup on one Windows CPU setup using Node.js 26, one worker and generated data already in memory. The first timing column repeats the released ordinary exact sampler. The remaining columns share the direct indexing optimization.

| Generated tile | Ordinary repeat | Direct repeat | Two at a time | Full slab | Remainder after first |
| --- | ---: | ---: | ---: | ---: | ---: |
| Flat | 342.1 / 469.3 | 152.0 / 201.6 | 96.5 / 120.6 | 88.3 / 103.4 | 94.2 / 106.0 |
| Oblique, reversed sign | 387.9 / 538.4 | 196.1 / 267.1 | 112.7 / 134.0 | 102.7 / 121.9 | 107.6 / 122.5 |
| Clipped edge | 256.0 / 355.0 | 145.8 / 203.4 | 97.3 / 113.2 | 86.8 / 110.1 | 93.1 / 111.1 |
| Blank window partway through | 135.8 / 241.8 | 59.2 / 103.6 | 47.0 / 75.1 | 49.3 / 83.2 | 56.4 / 88.5 |

Direct indexing alone reduced the median in every case. Adding two layers at a time reduced it further. The full slab and the single remainder call both had lower medians on the six nonblank cases. Both can request layers beyond a later blank window. The two-plane approach avoided that work and had the lowest median of these methods in both blank cases.

The original candidate retained geometry across shifts. Its median exceeded the two-plane control in the eight single-tile cases shown. Choosing the control for follow-up was exploratory.

The clock included sampling, depth reversal, separate normalization in both directions, blending fixed synthetic outputs and finalization. No model ran. These measurements do not establish model response time, transfer reduction, browser performance, prediction quality or user time savings.

### Tradeoffs

The two blank cases stopped at window two of five and three of seven. For five windows the direct repeat made its first input available in 21.66 ms versus 24.19 ms for the two-plane control. That regression exceeded the 10% and 1 ms caution threshold. The two-plane control and full slab tied on median process CPU time in the blank cases at 47 and 78 ms.

On a separate sparse grid of 12 overlapping origins, the retained-geometry candidate finished 4.4%–8.8% sooner than the two-plane control on median wall time. The difference fell below the predeclared 10% minimum. With eight workers the retained-geometry variant also changed accumulation order and floating-point sums. The one-tile results do not rank these methods on every workload.

The earlier comparison assigned a strong-advantage test to the retained-geometry candidate. It failed that test. The control selected for this follow-up has no retrospective claim to passing a prospectively selected speed test.
