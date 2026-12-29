# SPDX-License-Identifier: MIT
"""Strict input contract for a stationary, trusted Linux job."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat


CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
LEAVES = ("meta.json", "x.tif", "y.tif", "z.tif")


def require(ok):
    if not ok:
        raise ValueError("inspection contract refused")


def pin(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def parse(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs))
        return result

    def reject(_):
        raise ValueError("unexpected number")

    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                     parse_constant=reject, parse_float=reject)
    require(type(obj) is dict)
    return obj


def encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def path(text, *, new=False):
    require(type(text) is str)
    p = Path(text)
    require(p.anchor == "/" and len(p.parts) > 1 and str(p) == text and
            ".." not in p.parts and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", text)
            and not any(k.lower().endswith(".partial") for k in p.parts))
    if new:
        require(p.parent.is_dir() and p.parent.resolve(strict=True) == p.parent
                and not os.path.lexists(p))
    else:
        require(p.resolve(strict=True) == p)
    return p


def stamp(p):
    s = p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_ino > 0
            and p.resolve(strict=True) == p)
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def read(p, cap):
    version = stamp(p)
    require(0 < version[2] <= cap)
    with p.open("rb") as source:
        b = source.read(version[2]+1)
    require(len(b) == version[2] and stamp(p) == version)
    return b


def digest(p, cap):
    version = stamp(p)
    require(0 < version[2] <= cap)
    with p.open("rb") as source:
        value = sha256()
        for piece in iter(lambda: source.read(1 << 20), b""):
            value.update(piece)
    require(stamp(p) == version)
    return value.hexdigest()


def write_new(p, data):
    with p.open("xb") as f:
        require(f.write(data) == len(data))
    require(read(p, len(data)) == data)
    return sha256(data).hexdigest()


def registration(doc):
    require(doc.keys() == {"format", "mode", "meshPath", "meshSha256", "groupPath",
                           "group", "step", "sign", "shift", "shape", "target",
                           "buildSha256", "packetSha256"})
    mode = doc["mode"]
    require(doc["format"] == "local-inspect-v1" and mode in ("desktop", "direct", "fast"))
    require(type(doc["sign"]) is int and doc["sign"] == 1 and
            type(doc["shift"]) is int and doc["shift"] == 0)
    require(type(doc["step"]) is int and 1 <= doc["step"] <= 64)
    if mode == "desktop":
        require(doc["buildSha256"] is None)
    else:
        require(doc["step"] == 20 and pin(doc["buildSha256"]))
    require(doc["packetSha256"] is None or pin(doc["packetSha256"]))
    shape, t = doc["shape"], doc["target"]
    require(type(shape) is list and len(shape) == 3 and
            all(type(n) is int and 1 <= n <= 262144 for n in shape))
    require(type(t) is dict and t.keys() == {"x", "y", "width", "height"}
            and all(type(v) is int and v >= 0 for v in t.values()))
    cap = 2048 if mode == "desktop" else 1536
    for position, size in (("x", "width"), ("y", "height")):
        require(1 <= t[size] <= cap and t[position] + t[size] <= 2147483647)
    mesh, group = path(doc["meshPath"]), path(doc["groupPath"])
    require(mesh.is_dir() and group.is_dir() and not mesh.is_relative_to(group)
            and not group.is_relative_to(mesh))
    hashes = doc["meshSha256"]
    require(type(hashes) is dict and hashes.keys() == set(LEAVES) and all(map(pin, hashes.values())))
    g = doc["group"]
    require(type(g) is dict and g.keys() == {"name", "groupSha256", "arraySha256", "codec"}
            and g["name"] == group.name and g["codec"] in ("raw", "vc-delta3d")
            and pin(g["groupSha256"]) and pin(g["arraySha256"]))
    return mesh, group


def inputs(doc, mesh, group, core):
    # The caller authenticates physical registration and the original source.
    # Use the staged bridge's own schema validation before any body access.
    from headers import admit
    from blocks import parse_layout
    from blocks.decode import check_codecs

    require({p.name for p in mesh.iterdir()} == set(LEAVES))
    require(digest(core, 45632) == CORE)
    total = 0
    for name in LEAVES:
        p = mesh / name
        require(digest(p, 65536 if name == "meta.json" else 96 << 20)
                == doc["meshSha256"][name])
        total += p.stat().st_size
    if doc["mode"] != "desktop":
        require(total <= 96 << 20)
    g = doc["group"]
    level, metadata = admit(group, name=g["name"], shape=doc["shape"],
                            group_pin=g["groupSha256"], array_pin=g["arraySha256"])
    require(check_codecs(parse_layout(metadata).codecs) == g["codec"])
    files = [core, *(mesh / k for k in LEAVES), group / "zarr.json", level / "zarr.json"]
    return tuple(stamp(p) for p in files)


def check_build(folder, expected, kit, mode):
    if mode == "desktop":
        require(folder is None and expected is None)
        return None
    require(folder is not None and folder.is_dir())
    raw = read(folder / "build.json", 8192)
    require(pin(expected) and sha256(raw).hexdigest() == expected)
    build = parse(raw)
    require(build.keys() == {"sources", "binaries"}
            and build["sources"] == digest(kit / "native/sources.json", 65536)
            and build["binaries"].keys() == {"fast", "direct", "equal"})
    for key, value in build["binaries"].items():
        require(pin(value) and os.access(folder / key, os.X_OK) and
                digest(folder / key, 64 << 20) == value)
    return build
