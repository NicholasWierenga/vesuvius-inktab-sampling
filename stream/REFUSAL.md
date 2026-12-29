# When the inspector stops

**Withhold the entire directory on any failure.** Keep the job, captures, status and partial files private. Never resume from a partial tree or remove an expected hash to get past a refusal. Resolve the cause before choosing a fresh destination and capture names for a new run.

The consumer starts a separate session. Use an external limit covering the entry and all descendants. Confirm shutdown even after an interruption or timeout. A stopped parent alone cannot establish that the children stopped.

## Locate the failing check

If the [builder](BUILD.md) refuses, check the toolchain, executable filesystem and absent destination. Require exit zero, silent stderr and one success line whose `buildSha256` matches the complete build’s `build.json` hash.

The [operator command](OPERATOR.md) reports `Streaming inspection refused during PHASE. Withhold this directory.` The phase narrows the search. Child diagnostics are hidden. For [demo.sh](demo.sh), inspect the affected step’s private `.err` file. `stdout.err` belongs to the entry.

| Phase | What to check |
|---|---|
| `invocation` | Linux CPython 3.12 with `-I -B -S`, default `SIGCHLD` handling and exact argument order. |
| `software` | Check the trusted checkout for missing or edited files, links and bytecode caches. |
| `registration` | Verify the job hash, prepared reader, four mesh files, volume headers, ZYX shape and parent XY rectangle. Use canonical absolute paths. |
| `build` | Check the streaming build digest. Keep all three executables and emitted native sources together. |
| `geometry` | Check the new destination, Node 26.13.1, pitch 20 and mesh limits. The two grids must agree. A missing selected shard can also stop here. |
| `stream` | Check selected indexes, block lengths, decoder, packet hash, memory and four-worker availability. A producer receipt alone cannot certify delivery. |
| `independent reopen` | Check local rename support, the verified `equal` executable and file integrity. Even `result/inspection/deck.itd` is provisional here. |
| `final custody` | Look for changed inputs, selected shard indexes, software, build files or unexpected output entries. |
| `receipt` | Check free space, write permissions, interruption and stdout capture. A complete-looking `verified.json` can survive a failure. |

**Missing is unknown.** If `plan/request/request.json` exists, use it for diagnosis only. For a key `[z,y,x]`, divide each index by 16, rounding down, to locate `0/c/Z/Y/X` under the group. Only a validated index in a present shard can declare a block empty. Never substitute zeros for missing or unreadable data.

A stored zero block still requires its body. For compressed input check the declared fast predictor and quantization 1. The compressed producer needs a trusted environment exposing `vc-delta3d==0.3.2` and its native dependencies for stored bodies. A raw or all-fill success does not test that decoder.

## Confirm a clean result

Require the original entry’s exit zero, empty stderr, full process shutdown and a single unaltered JSON line. Keep captures outside the six-file result. Use the original job and its reviewed hash when checking again.

```bash
CAPTURE="$WORK/stream.json"   # Operator command
"$PY" -I -B -S "$ROOT/stream/check_result.py" \
  "$JOB" "$JOB_SHA256" "$CAPTURE" "$NEW_DIR"
```

For the manual example use `$WORK/example.stdout.json`. For the one-step demo use `$DEMO/input/job.json`, `jobSha256` from `$DEMO/example.json`, `$DEMO/stdout.json` and `$DEMO/result`, in that order. The demo’s final printed line comes from the separate reference check. Only the captured entry reply is valid here.

Require checker exit zero, empty stderr and one line with `checked: true`. Match `deckSha256`, `bytes` and `supported` to the original reply. On refusal check the [89-file source inventory](VALIDATOR.md) and the exact six files below.

```text
plan/request/request.json    plan/mesh-request.json    plan/grid.sk20
pair/producer.json           result/inspection/deck.itd
verified.json
```

The checker reopens the deck and checks its digest, parent rectangle, CRC and support across all 17 planes. It cannot recover missing process status, authenticate the capture, certify physical alignment or prove source freshness. A null `packetSha256` records no prior commitment. The [generated example](EXAMPLE.md) adds a separate numerical check for that example alone.
