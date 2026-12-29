# Build the streaming inspector

Use a trusted checkout containing `entry/`, `consumer/` and `producer/` beside the unchanged `inspect/`, `localstore/` and `workflow/` trees from [`5e59f86`](https://github.com/NicholasWierenga/vesuvius-inktab-sampling/tree/5e59f860cf2666e0415d4fa22b79d637872cc8c6). Verify source bytes before running code. Preserve mixed line endings and keep the checkout read-only and stationary.

## Requirements

- Little-endian Linux x86-64, four available workers, OS-enabled YMM state, AVX2, SSE through 4.2 and POPCNT on every worker CPU. Keep default `SIGCHLD` handling. Set time and memory limits for the whole process tree.
- Bash, GNU coreutils, `cmp`, CPython 3.12 with zlib, C++20 `/usr/bin/g++`, GNU OpenMP, Linux headers and a linkable `libz.so.1`. The [builder](../entry/build.py) needs no mesh, volume, model or reader.
- For inspection, follow [Prepare the reader](../export/README.md#prepare-the-reader) with Node 26.13.1. Continue in that Bash session from the repository root. Keep `PY`, `NODE`, `CORE` and `WORK`. For compressed jobs use the absolute interpreter path in a trusted CPython 3.12 environment with `vc-delta3d==0.3.2`, its distribution metadata and native dependencies. Preserve that path even if it links to a base interpreter. Only the compressed producer enables site packages with `-I -B`.

## Build once

The [generated demo](demo.sh) includes its own build. To build separately, start at the repository root and set `PY` to the trusted CPython executable. The manual build does not use `WORK`. For either route, use a private writable parent **outside the checkout on a filesystem that permits execution**. Choose canonical absolute directories without links, wildcards, commas or names ending in `.partial`. If `/tmp` is mounted `noexec`, keep `$WORK` there for reader setup and put the demo or build elsewhere. The manual build defaults to a fresh directory under `$HOME`. If that location also restricts execution, set `BUILD_PARENT` to an approved existing directory before continuing.

```bash
: "${PY:?Set PY to the absolute CPython 3.12 executable}"
unset BIN BUILD_SHA256
ROOT=$(pwd -P)
BUILD_DIR=$(mktemp -d "${BUILD_PARENT:-$HOME}/inktab-build.XXXXXXXX") &&
  "$PY" -I -B -S "$ROOT/entry/build.py" "$BUILD_DIR/binset" \
    >"$BUILD_DIR/reply" 2>"$BUILD_DIR/errors" &&
  test ! -s "$BUILD_DIR/errors" &&
  digest=$(sha256sum < "$BUILD_DIR/binset/build.json") &&
  digest=${digest%% *} &&
  printf '{"buildSha256":"%s","built":true}\n' "$digest" | cmp -s - "$BUILD_DIR/reply" &&
  BIN="$BUILD_DIR/binset" &&
  BUILD_SHA256=$digest &&
  printf '%s\n' "$BUILD_SHA256"
```

Continue only on exit zero and a printed digest. This checks empty stderr and an exact one-line reply matching the hash of `build.json`, including its final LF. On failure, stop and inspect `$BUILD_DIR/errors` if present. Preserve the attempt privately. Correct the cause before using a fresh destination.

## Hand off the executables

Review the [compiler commands](../consumer/build.py) and `IBP1-build-v2` receipt. Both renderers use `-march=x86-64 -mavx2 -fopenmp -fno-fast-math -ffp-contract=off`. Only `direct` defines `STRIDEFAST_DIRECT=1`. The independent `equal` reader targets baseline x86-64. The receipt binds these commands, source identities and executable hashes. Verify the toolchain separately. An earlier file-based inspector receipt is incompatible.

Keep **all 21 files** under `$BIN` together. They comprise `build.json`, `direct`, `fast`, `equal`, [`native/LICENSE`](../inspect/native/LICENSE), eleven files in `native/stridefast/` and five in `native/equal/`. Keep logs outside the tree. You may relocate the complete tree before starting a job. Preserve exact bytes, executable permissions and single-link files. Set `BIN` to the final physical path, recheck the receipt hash against the approved `BUILD_SHA256` and keep the tree read-only and stationary throughout the job.

Put the approved digest in the job’s `buildSha256` before hashing the job. Keep the same checkout and interpreter. See [credits and notices](CREDIT.md).
