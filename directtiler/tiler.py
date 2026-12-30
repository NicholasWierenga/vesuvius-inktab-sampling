# SPDX-License-Identifier: MIT
"""Plan four direct InkTab regions from local metadata. No renderer is started."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys


USAGE = "python -I -B -S tiler.py REQUEST REQUEST_SHA256 NEW_DIR"
NAMES = ("nw.json", "ne.json", "sw.json", "se.json")
LIMIT = 65536


def _modules():
    # Isolated mode omits the trusted script directory. Bind only its siblings.
    root = Path(__file__).resolve(strict=True).parent
    names = ("geometry", "jobs", "identity", "check_plan")
    for name in names:
        file = root / (name + ".py")
        if not file.is_file() or file.resolve(strict=True) != file:
            raise ImportError
        if name in sys.modules and Path(sys.modules[name].__file__).resolve() != file:
            raise ImportError
    sys.path.insert(0, str(root))
    try:
        import geometry, jobs, identity, check_plan
        for module in (geometry, jobs, identity, check_plan):
            if Path(module.__file__).resolve() != root / (module.__name__ + ".py"):
                raise ImportError
        return identity, check_plan
    finally:
        sys.path.pop(0)


def _local(value):
    p = Path(value)
    if not p.name or ".." in p.parts or (p.drive and not p.is_absolute()):
        raise ValueError("use direct local names")
    p = p.absolute()
    if p.as_posix().startswith("//") or (os.name == "nt" and any(
            ":" in s or s.endswith((" ", ".")) or Path(s).is_reserved() for s in p.parts[1:])):
        raise ValueError("invalid local path")
    return p


def _parents(p):
    for folder in reversed(p.parents):
        meta = folder.lstat()
        if not stat.S_ISDIR(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & 0x441400:
            raise ValueError("use ordinary local directories")


def _read(path):
    def stamp(info):
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= LIMIT
                or getattr(info, "st_file_attributes", 0) & 0x441400):
            raise ValueError("expected a small ordinary file")
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    initial = stamp(path.lstat())
    with path.open("rb") as source:
        opened = stamp(os.fstat(source.fileno()))
        raw = source.read(LIMIT + 1)
        if opened[:4] != initial[:4] or stamp(os.fstat(source.fileno())) != opened:
            raise ValueError("input changed")
    if stamp(path.lstat()) != initial or len(raw) != initial[2]:
        raise ValueError("input changed")
    return raw


def _store(path, data):
    with path.open("xb") as output:
        if output.write(data) != len(data):
            raise OSError("short write")
    if _read(path) != data:
        raise OSError("readback mismatch")


def write(raw_request, expected_sha256, new_dir):
    """Write four verified controller inputs and the plan last. Never run a job."""
    if (type(raw_request) is not bytes or not 0 < len(raw_request) <= LIMIT
            or type(expected_sha256) is not str or not re.fullmatch("[0-9a-f]{64}", expected_sha256)
            or sha256(raw_request).hexdigest() != expected_sha256):
        raise ValueError("invalid request length or digest")
    identity, checker = _modules()
    plan, records = identity.plan(raw_request, expected_sha256)
    if plan["runtime"]["mode"] != "direct":
        raise ValueError("expected a direct inspection plan")
    encoded = identity.encode(plan)
    if not 0 < len(encoded) <= LIMIT:
        raise ValueError("plan exceeds limit")
    pin = sha256(encoded).hexdigest()
    files = {}
    for name, (raw, digest) in zip(NAMES, records, strict=True):
        if type(raw) is not bytes or not 0 < len(raw) <= LIMIT or sha256(raw).hexdigest() != digest:
            raise ValueError("invalid job bytes")
        files[name] = raw
    if checker.verify(raw_request, expected_sha256, encoded, pin, files) is not True:
        raise ValueError("invalid plan")

    dest = _local(new_dir)
    if os.name == "posix":
        # The controller must accept each output job's absolute path.
        if (re.search(r"[\x00-\x1f,?*\\\[\]{}]", str(dest))
                or any(part.lower().endswith(".partial") for part in dest.parts)):
            raise ValueError("invalid controller job path")
        # The referenced assets can be offline. Never resolve or open them.
        job = json.loads(raw_request.decode("utf-8"))["job"]
        for source in (Path(job["meshPath"]), Path(job["groupPath"])):
            if dest.is_relative_to(source) or source.is_relative_to(dest):
                raise ValueError("keep outputs separate from source directories")
    _parents(dest)
    dest.mkdir(mode=0o700)
    for name, data in files.items():
        _store(dest / name, data)
    if {p.name for p in dest.iterdir()} != set(NAMES):
        raise ValueError("unexpected job inventory")
    _store(dest / "plan.json", encoded)
    saved = {name: _read(dest / name) for name in NAMES}
    if ({p.name for p in dest.iterdir()} != {*NAMES, "plan.json"} or saved != files
            or checker.verify(raw_request, expected_sha256, _read(dest / "plan.json"), pin, saved) is not True):
        raise ValueError("incomplete plan")
    return {"ok": True, "planSha256": pin}


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args in (["--help"], ["-h"]):
        print(USAGE, __doc__, sep="\n")
        return 0
    if len(args) != 3:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        source = _local(args[0])
        _parents(source)
        result = write(_read(source), args[1], Path(args[2]))
        print(json.dumps(result, sort_keys=True, separators=(",", ":")), flush=True)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:
        print("Plan unconfirmed. Check the request, digest and fresh destination. Preserve partial work.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
