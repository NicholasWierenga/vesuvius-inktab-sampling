# SPDX-License-Identifier: MIT
"""Build the streaming receiver once, then bind its binaries to a reviewed job.

Use a trusted, authenticated, stationary checkout and toolchain. The consumer
owns the compiler invocation. No compilation or fallback occurs in bind().
"""
from hashlib import file_digest, sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "inspect"
PEER = ROOT / "consumer"
SOURCE = "7d3869b254198a015231c7cf1066c399f611adae3829f5742c2b92bf6fe13b92"
PATCH = "faf5e40b69fcb356188013160db77208b8a853159c78e8e4df189c9dbf88e351"
PIPE = "8eaf8793454009c7a4599f0c8174234439b8871d76019f016f98078cafa5e61d"
PATCHED = "8d7c36ba2b30433e7a3d7cf04a8ec4b22f5d73f9aaabe98e7bd043e7965ae495"
# These are acceptance criteria, never a second compilation path.
_BASE = ["/usr/bin/g++", "-std=c++20", "-O3", "-march=x86-64",
         "-fno-fast-math", "-ffp-contract=off"]
_RENDER = [*_BASE, "-mavx2", "-fopenmp"]
_CPP = "native/stridefast/stridefast.cpp"
COMMANDS = {
    "direct": [*_RENDER, "-DSTRIDEFAST_DIRECT=1", _CPP, "-o", "direct"],
    "fast": [*_RENDER, _CPP, "-o", "fast"],
    "equal": [*_BASE, "native/equal/equal.cpp", "-l:libz.so.1", "-o", "equal"],
}


def _need(ok):
    if not ok:
        raise ValueError("stream build or receipt mismatch")


def _encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("ascii")


def _read(path, cap, *, digest=False, executable=False):
    def identity(s):
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    s = path.lstat()
    _need(path.resolve(strict=True) == path and stat.S_ISREG(s.st_mode)
          and s.st_nlink == 1 and 0 < s.st_size <= cap)
    if executable:
        _need(os.access(path, os.X_OK) and not s.st_mode & (stat.S_ISUID | stat.S_ISGID))
    with path.open("rb") as f:
        _need(identity(os.fstat(f.fileno())) == identity(s))
        data = file_digest(f, "sha256").hexdigest() if digest else f.read(cap + 1)
        _need(identity(os.fstat(f.fileno())) == identity(s))
    _need((digest or len(data) == s.st_size) and identity(path.lstat()) == identity(s))
    return data


def _sources():
    # The supervisor separately authenticates the new scripts and toolchain.
    for src, expected in ((KIT / "native/sources.json", SOURCE),
                          (PEER / "stridefast.patch", PATCH), (PEER / "pipe.hpp", PIPE)):
        _need(_read(src, 1 << 20, digest=True) == expected)
    return _read(PEER / "build.py", 1 << 20, digest=True)


def record(raw: bytes, expected: str) -> dict:
    """Validate exact receipt bytes, including the final LF and all tool pins."""
    _need(type(raw) is bytes and 0 < len(raw) <= 16384
          and type(expected) is str and sha256(raw).hexdigest() == expected)
    obj = json.loads(raw)
    _need(type(obj) is dict)
    bins = obj.get("binaries")
    _need(type(bins) is dict and bins.keys() == COMMANDS.keys()
          and all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v) for v in bins.values())
          and len(set(bins.values())) == len(COMMANDS))
    builder = obj.get("builder")
    _need(type(builder) is str and re.fullmatch("[0-9a-f]{64}", builder))
    _need(raw == _encode(dict(format="IBP1-build-v2", sources=SOURCE, patch=PATCH,
                              pipe=PIPE, patched=PATCHED, commands=COMMANDS,
                              builder=builder, binaries=bins)))
    return obj


def _directory(folder, new):
    _need(folder.anchor == "/" and len(folder.parts) > 1 and ".." not in folder.parts
          and not any(p.lower().endswith(".partial") for p in folder.parts)
          and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", str(folder))
          and not folder.is_relative_to(ROOT) and not ROOT.is_relative_to(folder))
    parent = folder.parent if new else folder
    _need(parent.is_dir() and parent.resolve(strict=True) == parent)
    if new:
        _need(not os.path.lexists(folder))


def bind(bin_dir: Path, expected_build_sha256: str) -> dict:
    """Call before starting the pair and again before closing the job."""
    _directory(bin_dir, False)
    before = _sources()
    raw = _read(bin_dir / "build.json", 16384)
    info = record(raw, expected_build_sha256)
    _need(info['builder'] == before)
    # No sys.path mutation. Both programs have a build.py in their own directory.
    spec = spec_from_file_location("_stream_receiver_build", PEER / "build.py")
    peer = module_from_spec(spec)
    spec.loader.exec_module(peer)
    checked = peer.verify(KIT, PEER, bin_dir, expected_build_sha256, "direct")
    _need(_encode(checked) == raw and _sources() == before)
    for name, pin in info["binaries"].items():
        _need(_read(bin_dir / name, 64 << 20, digest=True, executable=True) == pin)
    _need(_read(bin_dir / "build.json", 16384) == raw)
    return info


def build(bin_dir: Path) -> dict:
    """Use the same authenticated builder as the receiver. No reuse of a partial."""
    # Ignoring SIGCHLD can discard a failed compiler's exit status on Linux.
    _need(sys.platform == "linux" and os.path.isabs(sys.executable)
          and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL)
    _directory(bin_dir, True)
    before = _sources()
    child = subprocess.run([sys.executable, "-I", "-B", "-S", PEER / "build.py",
                            KIT, PEER, bin_dir], cwd=PEER, stdin=subprocess.DEVNULL,
                           capture_output=True, umask=0o077,
                           env=dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8",
                                    CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="1"))
    line = child.stdout
    _need(child.returncode == 0 and not child.stderr and 0 < len(line) <= 8192
          and line.endswith(b"\n") and line.count(b"\n") == 1 and b"\r" not in line)
    reply = json.loads(line)
    _need(type(reply) is dict and reply.get("built") is True and _sources() == before)
    _need(line == _encode(dict(built=True, buildSha256=reply["buildSha256"])))
    return bind(bin_dir, reply["buildSha256"])


if __name__ == "__main__":
    try:
        _need(sys.platform == "linux" and sys.byteorder == "little"
              and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
              and sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site
              and not sys.flags.optimize and len(sys.argv) == 2)
        folder = Path(sys.argv[1])
        _need(str(folder) == sys.argv[1])
        result = build(folder)
        pin = sha256(_encode(result)).hexdigest()
        sys.stdout.buffer.write(_encode(dict(built=True, buildSha256=pin)))
        sys.stdout.buffer.flush()
    except Exception:
        sys.exit("Streaming build refused. Withhold the build and choose a fresh directory.")
