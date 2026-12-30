# Read four InkTab tiles as one cutout

Inspect up to **3070 × 3070 parent pixels** at 17 signed depths. Four direct jobs share two columns or rows. The reader checks every shared mask and sample byte across all six tile pairs before exposing one copy per site. It leaves the four ITD1 decks intact.

**Trying the planner?** Follow the [metadata example](../directtiler/README.md). [EXAMPLE.json](../directtiler/EXAMPLE.json) contains invented paths and hashes. Stop after checking that plan. The following steps require a separately authorized local source and build.

## 1. Plan one registered rectangle

Use the `49f2022` direct CPU workflow on little-endian Linux. Follow [reader preparation](../export/README.md#prepare-the-reader), [source verification](../stream/VALIDATOR.md), [build requirements](../stream/BUILD.md) and [input registration](../stream/OPERATOR.md). Authenticate both add-ons separately. Keep absolute Bash paths `ROOT`, `PY` (CPython 3.12), `NODE` (26.13.1), `CORE` and `BIN`. Use a private `WORK` directory outside the checkout, inputs and build. Keep files stationary.

Set `REQUEST` to your absolute [planner request](../directtiler/README.md) and `REQUEST_SHA256` to its approved digest. Use one unmasked step-20 grid, sign +1, shift 0 and a target 4–3070 pixels per side. Confirm physical registration and one immutable CT snapshot behind `ctSha256`, including stored bodies and empty declarations. Matching headers alone cannot establish that.

```bash
JOBS="${WORK:?}/jobs"   # must be absent
"$PY" -I -B -S "$ROOT/directtiler/tiler.py" "$REQUEST" "$REQUEST_SHA256" "$JOBS"
```

After success retain the printed `planSha256` separately as `PLAN_SHA256`. Require the independent check to return `planOnly:true` and exit zero.

```bash
"$PY" -I -B -S "$ROOT/directtiler/check_plan.py" "$REQUEST" "$REQUEST_SHA256" "$JOBS" "$PLAN_SHA256"
```

## 2. Run and check one tile at a time

Use **nw, ne, sw, se** in order. Each tile is limited to 1536 pixels per side, 6144 cubes, 64 shards and 3 GiB of encoded bodies. Reserve RAM for decoded blocks and four AVX2 workers. Bound time and memory for the entire process tree, including the separate consumer session.

For each tile set `NAME` to its lowercase name and `JOB_SHA256` to its matching `tiles[].jobSha256` in the checked plan.

```bash
JOB="$JOBS/${NAME:?}.json"
LEG="${WORK:?}/$NAME"
(
  set -euC
  umask 077
  [[ $NAME =~ ^(nw|ne|sw|se)$ ]]
  mkdir -- "$LEG"
  "$PY" -I -B -S "$ROOT/entry/run.py" local "$NODE" "$CORE" \
    "$JOB" "$JOB_SHA256" "$LEG/new" "$BIN" >"$LEG/stdout" 2>"$LEG/stderr"
  [[ -f "$LEG/stderr" && ! -s "$LEG/stderr" ]]
)
```

Only after exit zero, empty diagnostics and confirmed shutdown, check the original capture.

```bash
(
  set -euC
  umask 077
  "$PY" -I -B -S "$ROOT/stream/check_result.py" \
    "$JOB" "$JOB_SHA256" "$LEG/stdout" "$LEG/new" >"$LEG/check" 2>"$LEG/check.err"
  [[ -f "$LEG/check.err" && ! -s "$LEG/check.err" ]]
  sha256sum -- "$LEG/stdout" "$LEG/new/verified.json" "$LEG/new/result/inspection/deck.itd"
)
```

Require clean checker exit and [agreement of both replies and saved hashes](../stream/OPERATOR.md#run-and-check). Compare the last two hashes to the runner’s `verifiedSha256` and `deckSha256`. On any failure [withhold the entire set](../stream/REFUSAL.md).

**Approve the first hash (runner stdout) only for the exact group** `REQUEST_SHA256`, `PLAN_SHA256`, `ctSha256`, `NAME`, `JOB_SHA256`. Retain that association separately. A changed CT snapshot can leave the job bytes identical. Never reuse approvals across groups.

## 3. Read across the join

In a trusted Python caller with the repository root importable, supply exact `plan.json` bytes and the retained plan digest. After checking all five fields for each tile, key both dictionaries by job digest. `captures` holds the original `stdout` bytes including LF and `pins` holds the separately approved capture hashes. Pass absolute job paths and `new/` roots as two ordered lists. Set `approved` true only after all checks above.

```python
from directmosaic import open_planned

with open_planned(plan_bytes, plan_sha256, captures, pins, jobs, roots,
                  clean_closure=approved) as cut:
    report = cut.describe()
    x, y = report["split"]
    probe = cut.point(x, y)                             # absolute parent X,Y
    surface = cut.read_row(8, y - cut.y, 0, cut.width)  # local row, depth zero
```

Use results only after clean context exit. Support means at least one nonzero byte across depths −8 through +8. It cannot identify ink. See [reader details](READER.md) and [dependency notices](../stream/CREDIT.md). Original code developed with AI assistance under the [MIT license](../LICENSE).
