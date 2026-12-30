# Try a four-tile stitch with invented inputs

**This optional, separate exercise requires no InkTab reader, native executable or build receipt.** It uses standard-library CPython 3.12 with zlib. You generate a small mesh, a raw volume, four planned jobs and four analytically predicted ITD1 files, then reopen and check them. No viewer, model, detector or third-party package is needed.

The retained 217-file base `3ccf47dc2efa7c5df569f73b7f447a9bcb57e7bc` preserves the direct runtime of `49f2022ce20635f728409925c51a5271702af093`. The exercise needs **ten additional source files** in the following sibling directories. The base alone does not include them. Use trusted unchanged sources with the original MIT notice.

| Directory | Required Python files |
|---|---|
| `stitchcase/` | `example.py`, `mesh.py`, `volume.py`, `decks.py`, `prove.py` |
| `directtiler/` | `tiler.py`, `geometry.py`, `identity.py`, `jobs.py`, `check_plan.py` |

## Make one offline example

Start Bash in the directory containing both folders. Set `WORK` to an existing absolute private directory outside the source tree. Use physical directories without symlinks. The destination must be absent. Keep all files private and unchanged.

```bash
umask 077
CASE="${WORK:?Set WORK first}/stitch-reference"
NO_BUILD=$(printf '%064d' 0)
python3.12 -I -B -S stitchcase/example.py "$CASE" \
  --build-sha256 "$NO_BUILD" --input-root /mock/NO-BUILD
```

The generator checks the digest’s spelling and binds it into the jobs. It does not open a build. The 64 zeroes and fictitious Linux input root deliberately make these jobs unsuitable for execution. **Never submit the example jobs to a renderer.**

Require exit zero, empty diagnostics and one reply with `ok=true`, `synthetic=true` and `launches=0`. Retain that reply outside the case. Set `CASE_SHA` to its original `manifestSha256`. Stop on failure and preserve partial files.

## Reopen and compare

```bash
python3.12 -I -B -S stitchcase/example.py verify "$CASE" "${CASE_SHA:?Use the retained pin}"
```

Require the same successful reply. The verifier checks the generated tree against the original manifest, reconstructs the jobs and checks the four expected files. To inspect just the analytical comparison, the independent checker also accepts those paths directly.

```bash
python3.12 -I -B -S stitchcase/prove.py \
  "$CASE/expected/nw.itd" "$CASE/expected/ne.itd" \
  "$CASE/expected/sw.itd" "$CASE/expected/se.itd"
```

Expect `matched=true` on success for the 147 × 107 cutout at parent pixel (13, 11). The shared columns 85–86 and rows 63–64 cross a hole caused by one missing grid knot. Of 15,729 distinct sites, the hole accounts for 1,600 and a separate valid all-zero stripe accounts for 428. The predicted support count is 13,701. The checker compares all 17 sample bytes and the support mask at every site, including 524 pairwise comparisons over 504 distinct shared sites. Agreement at joins alone could hide the same mistake on both sides.

## Stop here

The four `expected/` files are analytical answers. The exercise produces no application terminal reply, `verified.json`, authenticated delivery or evidence about real material. It does not run a renderer or qualify a mosaic reader.

Any later direct evaluation would require separate supervisor authorization, a fresh case, an independently approved reader, the genuine verified IBP1-build-v2 receipt digest and the actual physical input root. Any directmosaic qualification would require its own checked deliveries. Never reuse this placeholder case for either purpose.

The original example was developed with AI assistance under the project’s MIT license. Separate software and input permissions still apply.
