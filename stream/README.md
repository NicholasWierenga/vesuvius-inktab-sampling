# Stream one checked InkTab inspection deck

The experimental Linux command reads a registered rectangle from local shards and writes one [ITD1 deck](../inspect/FORMAT.md) with 17 depths. It sends decoded blocks directly to the native renderer. It still needs RAM for those blocks. Choose the [ordinary workflow](../workflow/README.md) if you want to keep the decoded files for reuse.

## Try it without a scan or labels

Use a trusted checkout containing these additions alongside the original [project files](https://github.com/NicholasWierenga/vesuvius-inktab-sampling/tree/5e59f860cf2666e0415d4fa22b79d637872cc8c6). Preserve all checked-in bytes, including mixed line endings. Keep the checkout and supplied reader read-only. Authenticate the release including [the wrapper](demo.sh) and [source checker](verify_release.py) before starting.

1. Check the [Linux build requirements](BUILD.md#requirements). You need an AVX2-capable x86-64 CPU, four workers, GNU C++20 and OpenMP, zlib, CPython 3.12, Bash and Node 26.13.1. Bound the whole process tree, including the consumer's separate session.
2. From the repository root, follow only [Prepare the reader](../export/README.md#prepare-the-reader). Supply the authorized InkTab checkout separately. Keep `PY`, `NODE`, `CORE` and `WORK` in this Bash session. No detector, codec plugin or scientific data is needed for the example.
3. Confirm the [source inventory digest](VALIDATOR.md) against a trusted copy. Choose a private writable parent outside the checkout on a filesystem that permits execution. The example uses a new child under your home directory by default.

```bash
: "${PY:?Set PY first}" "${NODE:?Set NODE first}" "${CORE:?Set CORE first}"
ROOT=$(pwd -P)
SOURCES_SHA256=49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134
PARENT=$(mktemp -d "${BUILD_PARENT:-$HOME}/inktab.XXXXXXXX") &&
  DEMO="$PARENT/demo" &&
  bash "$ROOT/stream/demo.sh" "$PY" "$NODE" "$CORE" "$DEMO" "$SOURCES_SHA256"
```

Wait for the command and all children to finish. Require exit zero, empty stderr and a single JSON line with `matched: true`, `bytes: 69674` and `supported: 3589`. The [generated reference](reference.py) checks every output byte and support flag after delivery. No expected packet, ray or deck digest is supplied to the inspection command. The expected deck SHA-256 is `610c2ce4783d4569a24ccb5293b3214d7538b25392d84deebd0329e51938aae9`.

Open [the local viewer](../inspect/viewer.html), choose **Open local deck** and select `$DEMO/result/result/inspection/deck.itd`. The first `result` is the job folder. The second belongs to the standard delivery layout. At parent X 11, Y 13, expect 63 at depth 0 and 64 at depth +1.

**On any failure, withhold the entire attempt.** A deck, receipt or capture can survive a failed command. Check [diagnosis and refusal conditions](REFUSAL.md). The [walkthrough](EXAMPLE.md) explains the six steps and how to check them individually.

## Prepare another job

Use the [registration guide](OPERATOR.md) for the direct step-20 interface. It requires a matching unmasked four-file mesh, compatible local volume, the streaming build receipt and independent review of the physical registration. It does not require previously computed rays or a known output. A required missing shard stops the job. A first observed packet digest cannot establish that the volume was fresh or correctly aligned.

The example covers generated, uncompressed data only. It does not establish field reliability, detection accuracy or speed. Keep user files private and observe the [licenses and credits](CREDIT.md).
