# Check the checkout before building

Start in the repository root on little-endian Linux. Keep `PY` set to the absolute path of your trusted CPython 3.12 executable. Preserve the virtual environment path if applicable.

Authenticate the release, including the verifier and any shell wrapper, independently. Confirm the digest below against that trusted copy. A new digest computed solely from the files you are checking cannot establish their origin.

```bash
ROOT=$(pwd -P)
SOURCES_SHA256=49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134
"$PY" -I -B -S "$ROOT/stream/verify_release.py" "$SOURCES_SHA256"
```

Require exit zero, empty stderr and a single JSON line with `ok` true, `files` 89, `pythonFiles` 47 and `sourcesSha256` equal to the trusted digest. Save that digest to compare against `verified.json` after a successful job.

## Scope

- `stream/SOURCES.json` binds the original bytes of 8 files in `entry/`, 8 in `consumer/`, 11 in `producer/`, 41 in `inspect/`, 13 in `localstore/` and 8 in `workflow/`. Keep these six directories beside `stream/`.
- The verifier cross-checks both nested inventories and separately checks `stream/example.py`, `stream/reference.py` and `stream/check_result.py`. These helpers are outside the 89-file count. It checks Python syntax in memory without importing project modules or writing files.
- Use physical paths and single-link files. Keep the checkout stationary and read-only. Retain original line endings, including mixed endings. Unexpected files, caches and links in the six runtime trees cause refusal. Matching release documentation, attributes and examples are allowed separately.

If refused, stop before building. Check the layout and original bytes against a clean, authenticated copy. Keep build products, logs and user files outside the checkout. The verifier leaves toolchain, external reader, input and result checks to their respective steps.
