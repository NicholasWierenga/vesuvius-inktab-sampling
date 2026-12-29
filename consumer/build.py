# SPDX-License-Identifier: MIT
"""Private IBP1 build and admission. No compiler or hardware probes at import."""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

SOURCES = "7d3869b254198a015231c7cf1066c399f611adae3829f5742c2b92bf6fe13b92"
PATCH = "faf5e40b69fcb356188013160db77208b8a853159c78e8e4df189c9dbf88e351"
PIPE = "8eaf8793454009c7a4599f0c8174234439b8871d76019f016f98078cafa5e61d"
CPP = "native/stridefast/stridefast.cpp"
BASE = ["/usr/bin/g++", "-std=c++20", "-O3", "-march=x86-64",
        "-fno-fast-math", "-ffp-contract=off"]
RENDER = [*BASE, "-mavx2", "-fopenmp"]
COMMANDS = {
    "direct": [*RENDER, "-DSTRIDEFAST_DIRECT=1", CPP, "-o", "direct"],
    "fast": [*RENDER, CPP, "-o", "fast"],
    "equal": [*BASE, "native/equal/equal.cpp", "-l:libz.so.1", "-o", "equal"],
}


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _roots(kit, overlay, folder, *, new):
    _need(sys.platform == "linux" and os.uname().machine == "x86_64" and
          sys.byteorder == "little" and sys.maxsize == 2**63 - 1, "Linux x86-64 required")
    seen = []
    for p in (kit, overlay, folder):
        _need(isinstance(p, Path) and p.is_absolute() and p.anchor == "/" and
              p != Path("/") and ".." not in p.parts and
              not any(p.is_relative_to(q) or q.is_relative_to(p) for q in seen),
              "use separate absolute roots")
        d = p.parent if new and p == folder else p
        _need(d.resolve(strict=True) == d and d.is_dir(), "noncanonical directory")
        seen.append(p)


def _info(p, limit):
    s = p.lstat()
    _need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and 0 < s.st_size <= limit
          and p.resolve(strict=True) == p, "invalid build member")
    return s


def _read(p, pin=None, limit=1 << 20):
    s = _info(p, limit)
    with p.open("rb") as f:
        b = f.read(limit + 1)
    _need(len(b) == s.st_size and (pin is None or sha256(b).hexdigest() == pin),
          "changed source or receipt")
    return b


def _exe(p):
    s = _info(p, 64 << 20)
    _need(os.access(p, os.X_OK) and not s.st_mode & (stat.S_ISUID | stat.S_ISGID),
          "invalid executable permissions")
    with p.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def _apply(original, delta):
    """The three exact pinned hunks. No offsets, fuzzy matching or patch program."""
    lines = original.splitlines(keepends=True)
    seg = re.split(rb"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", delta, flags=re.M)
    _need(len(seg) == 16, "patch shape")
    out = []
    cur = 0
    for pos in (1, 6, 11):
        i, n, j, m = map(int, seg[pos:pos+4])
        h = seg[pos+4].splitlines(keepends=True)
        old = [s[1:] for s in h if s[:1] != b"+"]
        new = [s[1:] for s in h if s[:1] != b"-"]
        out.extend(lines[cur:i-1])
        _need(i-1 >= cur and len(out) == j-1 and len(old) == n and len(new) == m
              and lines[i-1:i-1+n] == old, "patch context")
        out.extend(new)
        cur = i-1+n
    return b"".join(out + lines[cur:])


def _sources(kit, overlay):
    pins = json.loads(_read(kit / "native/sources.json", SOURCES))
    stage = {}
    for name, pin in pins.items():
        b = _read(kit / name, pin)
        if name.startswith(("native/stridefast/", "native/equal/")) or name == "native/LICENSE":
            stage[name] = b
    stage[CPP] = _apply(stage[CPP], _read(overlay / "stridefast.patch", PATCH))
    stage["native/stridefast/pipe.hpp"] = _read(overlay / "pipe.hpp", PIPE)
    return stage


def _roster(d, expected):
    _need(d.resolve(strict=True) == d and d.is_dir(), "invalid staging directory")
    names = set(expected)
    with os.scandir(d) as entries:
        for p in entries:
            _need(p.name in names, "unexpected build member")
            names.remove(p.name)
    _need(not names, "incomplete build directory")


def _record(folder, stage, *, sealed):
    _roster(folder, {"native", *COMMANDS} | ({"build.json"} if sealed else set()))
    _roster(folder / "native", {"LICENSE", "stridefast", "equal"})
    for child in ("native/stridefast", "native/equal"):
        _roster(folder / child, (Path(n).name for n in stage if n.startswith(child + "/")))
    for name, b in stage.items():
        _need(_read(folder / name) == b, "staged source mismatch")
    binaries = {n: _exe(folder / n) for n in COMMANDS}
    _need(len(set(binaries.values())) == len(binaries), "duplicate executable")
    return dict(format="IBP1-build-v2", sources=SOURCES, patch=PATCH, pipe=PIPE,
                patched=sha256(stage[CPP]).hexdigest(), commands=COMMANDS,
                builder=sha256(_read(Path(__file__))).hexdigest(), binaries=binaries)


def _raw(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def verify(kit: Path, overlay: Path, folder: Path, build_sha: str, mode: str) -> dict:
    """Before and after a job. The operator supplies an independently approved pin."""
    _need(type(mode) is str and mode in ("direct", "fast") and type(build_sha) is str
          and re.fullmatch(r"[0-9a-f]{64}", build_sha), "mode or external build pin")
    _roots(kit, overlay, folder, new=False)
    raw = _read(folder / "build.json", build_sha, 16384)
    receipt = _record(folder, _sources(kit, overlay), sealed=True)
    _need(raw == _raw(receipt), "receipt disagrees with build")
    return receipt


def _write(p, b):
    with p.open("xb") as f:
        _need(f.write(b) == len(b), "short build write")
    _need(_read(p) == b, "build readback")


def _compile(kit, overlay, folder):
    _roots(kit, overlay, folder, new=True)
    stage = _sources(kit, overlay)
    folder.mkdir(mode=0o700)
    for name in ("native", "native/stridefast", "native/equal"):
        (folder / name).mkdir(mode=0o700)
    for name, b in stage.items():
        _write(folder / name, b)
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C", TMPDIR=str(folder))
    for name, argv in COMMANDS.items():
        run = subprocess.run(argv, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, check=False)
        _need(run.returncode == 0 and not run.stdout and not run.stderr,
              "compiler refused or emitted diagnostics for " + name)
    raw = _raw(_record(folder, _sources(kit, overlay), sealed=False))
    _write(folder / "build.json", raw)
    _need(raw == _raw(_record(folder, stage, sealed=True)), "build changed")
    return dict(built=True, buildSha256=sha256(raw).hexdigest())


if __name__ == "__main__":
    try:
        _need(len(sys.argv) == 4 and sys.flags.isolated and sys.flags.no_site and
              sys.flags.dont_write_bytecode and sys.version_info[:2] == (3, 12),
              "usage: python3.12 -I -B -S build.py ABS_INSPECT ABS_OVERLAY NEW_ABS_BINSET")
        print(_raw(_compile(*map(Path, sys.argv[1:]))).decode("ascii"), end="", flush=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit("IBP1 build stopped: " + (str(exc) if type(exc) is ValueError else type(exc).__name__))
