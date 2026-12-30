# SPDX-License-Identifier: MIT
"""Check four direct InkTab jobs, exact plan bytes and absolute pixel coverage.

Uses the public 49f2022 stream profile, with no planner imports. The signed
stack runs from -8 to +8. Only request, job and plan metadata are checked.
The caller separately authenticates the installation and immutable CT snapshot,
checks donor availability and verifies completed products.
"""
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat


_NAMES = ("nw", "ne", "sw", "se")
_LIMIT = 65536
_RUNTIME = dict(
    mode="direct", step=20, sign=1, shift=0, depth=17, overlap=2,
    coreSha256="b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af",
    entrySha256="ebc0936cc81056e3699d93d8873d0e83f0a4330c8db343f81913df813cedd0b7",
    sourcesSha256="49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134",
    checkerSha256="a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1")


def _need(ok):
    if not ok:
        raise ValueError("plan verification refused")


def _pin(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{64}", s) is not None


def _wire(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _read(raw):
    def unique(pairs):
        result = dict(pairs)
        _need(len(pairs) == len(result))
        return result

    def reject(_):
        raise ValueError("non-integer number")

    _need(type(raw) is bytes and 0 < len(raw) <= _LIMIT)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_float=reject, parse_constant=reject)


def _keys(obj, fields):
    _need(type(obj) is dict and obj.keys() == set(fields.split()) and all(type(k) is str for k in obj))


def _location(s):
    _need(type(s) is str and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", s))
    p = PurePosixPath(s)
    _need(p.anchor == "/" and len(p.parts) > 1 and str(p) == s and ".." not in p.parts
          and not any(part.lower().endswith(".partial") for part in p.parts))
    return p


def _source(job):
    _keys(job, "format mode meshPath meshSha256 groupPath group step sign shift "
               "shape target buildSha256 packetSha256")
    _need(job["format"] == "local-inspect-v1" and job["packetSha256"] is None
          and _pin(job["buildSha256"]) and type(job["shape"]) is list and len(job["shape"]) == 3
          and all(type(n) is int and 1 <= n <= 262144 for n in job["shape"]))
    for k in ("mode", "step", "sign", "shift"):
        _need(type(job[k]) is type(_RUNTIME[k]) and job[k] == _RUNTIME[k])
    mesh, store = _location(job["meshPath"]), _location(job["groupPath"])
    _need(not mesh.is_relative_to(store) and not store.is_relative_to(mesh))
    _keys(job["meshSha256"], "meta.json x.tif y.tif z.tif")
    _need(all(_pin(v) for v in job["meshSha256"].values()))
    group = job["group"]
    _keys(group, "name groupSha256 arraySha256 codec")
    _need(group["name"] == store.name and group["codec"] in ("raw", "vc-delta3d")
          and _pin(group["arraySha256"]) and _pin(group["groupSha256"]))
    return {k: v for k, v in job.items() if k not in ("target", "packetSha256")}


def _rect(t, parent, lo, hi):
    _keys(t, "x y width height")
    _need(all(type(v) is int for v in t.values()))
    for start, size, bound in (("x", "width", "W"), ("y", "height", "H")):
        _need(lo <= t[size] <= hi and 0 <= t[start] <= parent[bound] - t[size])


def _cover(outer, boxes):
    # Invert the split from the emitted endpoints. Each two-pixel overlap
    # adds two to the sum of lengths. The odd pixel belongs east or south.
    for pos, size, pairs in (("x", "width", ((0, 1), (2, 3))),
                             ("y", "height", ((0, 2), (1, 3)))):
        for i, j in pairs:
            a, b = boxes[i], boxes[j]
            _need(a[pos] == outer[pos] and b[pos] + b[size] == outer[pos] + outer[size]
                  and a[pos] + a[size] - b[pos] == 2 and b[size] - a[size] == outer[size] % 2)


def _verify(raw_request, expected_sha256, raw_plan, plan_sha256, jobs):
    for raw, pin in ((raw_request, expected_sha256), (raw_plan, plan_sha256)):
        _need(type(raw) is bytes and 0 < len(raw) <= _LIMIT and _pin(pin)
              and sha256(raw).hexdigest() == pin)
    request = _read(raw_request)
    _keys(request, "format parent ctSha256 job packetSha256")
    _need(request["format"] == "inktab-tiler-v1" and _pin(request["ctSha256"]))
    _keys(request["parent"], "w h")
    w, h = request["parent"]["w"], request["parent"]["h"]
    _need(all(type(n) is int and 2 <= n <= 1048576 for n in (w, h))
          and 12 * w * h <= (96 << 20))
    parent = dict(w=w, h=h, W=20 * w - 19, H=20 * h - 19, step=20)
    pins = request["packetSha256"]
    _need(type(pins) is list and len(pins) == 4 and
          (all(v is None for v in pins) or all(_pin(v) for v in pins)))
    base = _source(request["job"])
    outer = request["job"]["target"]
    _rect(outer, parent, 4, 3070)

    _keys(jobs, "nw.json ne.json sw.json se.json")
    tiles = []
    for name, pin in zip(_NAMES, pins, strict=True):
        raw = jobs[name + ".json"]
        job = _read(raw)
        _need(type(job) is dict and "target" in job)
        t = job["target"]
        _rect(t, parent, 3, 1536)
        # Match every byte, including the exact per-tile pin and final LF.
        _need(raw == _wire(dict(base, target=t, packetSha256=pin)))
        tiles.append(dict(name=name, target=t, jobSha256=sha256(raw).hexdigest(),
                          packetSha256=pin))
    _cover(outer, [t["target"] for t in tiles])
    expected = dict(format="inktab-plan-v1", requestSha256=expected_sha256,
                    parent=parent, target=outer, ctSha256=request["ctSha256"],
                    sourceSha256=sha256(_wire(base)).hexdigest(), runtime=_RUNTIME, tiles=tiles)
    _need(raw_plan == _wire(expected))
    return True


def verify(raw_request, expected_sha256, raw_plan, plan_sha256, jobs):
    """Require independent pins and four exact job files keyed by lowercase name.json."""
    try:
        return _verify(raw_request, expected_sha256, raw_plan, plan_sha256, jobs)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("plan verification refused") from None


def _control(path, folder=False):
    kind = stat.S_ISDIR if folder else stat.S_ISREG
    info = path.lstat()
    _need(kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x441400)
    if not folder:
        _need(info.st_nlink == 1 and 0 < info.st_size <= _LIMIT)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _check_directory(request, folder, request_pin, plan_pin):
    for p in (request, folder):
        _need(p.is_absolute() and p.name and ".." not in p.parts and not p.as_posix().startswith("//"))
        for ancestor in reversed(p.parents):
            _control(ancestor, True)
    _need(not request.is_relative_to(folder) and not folder.is_relative_to(request))
    names = {"plan.json", *(name + ".json" for name in _NAMES)}

    def inventory():
        before = _control(folder, True)
        remaining = names.copy()
        with os.scandir(folder) as files:
            for entry in files:
                _need(entry.name in remaining)
                remaining.remove(entry.name)
        _need(not remaining)
        return (before, _control(request), *(_control(folder / name) for name in sorted(names)))

    def data(path):
        with path.open("rb") as file:
            return file.read(_LIMIT + 1)

    state = inventory()
    raw = data(request)
    blobs = {name: data(folder / name) for name in names}
    verify(raw, request_pin, blobs.pop("plan.json"), plan_pin, blobs)
    _need(state == inventory())


def main(argv):
    usage = "check_plan.py ABS_REQUEST REQUEST_SHA256 ABS_PLAN_DIR PLAN_SHA256"
    if argv in (["--help"], ["-h"]):
        print(usage)
        return 0
    if len(argv) != 4:
        return 2
    try:
        _check_directory(Path(argv[0]), Path(argv[2]), argv[1], argv[3])
    except (OSError, ValueError, RuntimeError):
        return 1
    print('{"ok":true,"jobs":4,"planOnly":true}')
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
