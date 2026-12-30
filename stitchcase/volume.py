# SPDX-License-Identifier: MIT
"""A generated, fully stored ZYX lattice for the direct stitch example.

The chart normal follows X. The center at X=60.5 and the 17 unit offsets
therefore test half-up rounding and cross the cube boundary at X=64.
The zero stripe is a measured intensity, independent of mesh validity.
Only write_volume creates files, in an absent ct under a stationary parent.
"""

from functools import lru_cache
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import stat
from struct import pack, pack_into


SHAPE = (192, 256, 128)
_SIDE = 64
_BYTES = _SIDE ** 3
_SHARD = "0/c/0/0/0"
_EMPTY_ROW = bytes(_SIDE)


def _require(ok, reason):
    if not ok:
        raise ValueError("synthetic volume: " + reason)


def voxel(z, y, x):
    """Return one integer donor at global, zero-based voxel coordinates."""
    if (type(z) is not int or type(y) is not int or type(x) is not int
            or not (0 <= z < SHAPE[0] and 0 <= y < SHAPE[1] and 0 <= x < SHAPE[2])):
        raise ValueError("expected an in-bounds integer ZYX coordinate")
    if 32 <= y <= 35:
        return 0
    return 1 + (7*x + 11*y + 13*z + 3*(x//7) + 5*(y//13) + z//9) % 241


def _blocks():
    return product(*(range(n // _SIDE) for n in SHAPE))


@lru_cache(maxsize=2)
def _row_bank(bx):
    # Only 241 distinct nonzero rows in either half of the X domain.
    start = bx * _SIDE
    xs = [7*x + 3*(x//7) for x in range(start, start + _SIDE)]
    return tuple(bytes(1 + (x + phase) % 241 for x in xs) for phase in range(241))


def _cube(bz, by, bx):
    bank = _row_bank(bx)
    y0, z0 = by * _SIDE, bz * _SIDE
    shifts = [None if 32 <= y <= 35 else 11*y + 5*(y//13)
              for y in range(y0, y0 + _SIDE)]
    planes = []
    for z in range(z0, z0 + _SIDE):
        phase = 13*z + z//9
        planes.append(b"".join(_EMPTY_ROW if s is None else bank[(phase+s) % 241]
                               for s in shifts))
    return b"".join(planes)


def _crc32c(data):
    crc = 0xffffffff
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82f63b78 if crc & 1 else 0)
    return crc ^ 0xffffffff


@lru_cache(maxsize=1)
def _index():
    _require(_crc32c(b"123456789") == 0xe3069283, "CRC32C self-check")
    # Only the 3 x 4 x 2 in-bounds positions occupy slots. All unused
    # offset and length words in the outer 16-cube grid stay all ones.
    table = bytearray(b"\xff") * (16 * 16**3)
    for rank, (bz, by, bx) in enumerate(_blocks()):
        slot = (bz*16 + by)*16 + bx
        pack_into("<QQ", table, 16*slot, rank*_BYTES, _BYTES)
    return bytes(table) + pack("<I", _crc32c(table))


def _encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                       allow_nan=False) + "\n").encode("ascii")


def _headers():
    axes = [{"name": dim, "type": "space"} for dim in "zyx"]
    transforms = [{"type": "scale", "scale": [1, 1, 1]}]
    series = dict(name="ct", axes=axes,
                  datasets=[dict(path="0", coordinateTransformations=transforms)])
    group = dict(zarr_format=3, node_type="group",
                 attributes={"ome": {"version": "0.5", "multiscales": [series]}})
    index_codecs = [dict(name="bytes", configuration=dict(endian="little")),
                    dict(name="crc32c")]
    sharding = dict(chunk_shape=[_SIDE]*3, codecs=[dict(name="bytes")],
                    index_location="end", index_codecs=index_codecs)
    array = dict(zarr_format=3, node_type="array", shape=list(SHAPE),
                 dimension_names=list("zyx"), data_type="uint8", fill_value=0,
                 chunk_grid=dict(name="regular", configuration=dict(chunk_shape=[1024]*3)),
                 chunk_key_encoding=dict(name="default", configuration=dict(separator="/")),
                 codecs=[dict(name="sharding_indexed", configuration=sharding)],
                 storage_transformers=[], attributes={})
    return {"zarr.json": _encode(group), "0/zarr.json": _encode(array)}


def _parts(name, headers):
    if name == _SHARD:
        for block in _blocks():
            yield _cube(*block)
        yield _index()
    else:
        yield headers[name]


def _stamp(s, directory=False):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    _require(kind(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x441400
             and (directory or s.st_nlink == 1), "expected an ordinary local object")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def _root(root):
    p = Path(root)
    _require(p.is_absolute() and p.name == "ct" and ".." not in p.parts
             and not p.as_posix().startswith("//"), "expected a local absolute ct path")
    if os.name == "nt":
        _require(all(":" not in name and not name.endswith((".", " "))
                     and not Path(name).is_reserved() for name in p.parts[1:]),
                 "invalid Windows path")
    for parent in reversed(p.parents):
        _stamp(parent.lstat(), True)
    _require(p.parent.resolve(strict=True) == p.parent, "aliased parent")
    return p


def _directories(root):
    # In order from the group through the array and the shard key prefix.
    tree = (("", ("0", "zarr.json")), ("0", ("c", "zarr.json")),
            ("0/c", ("0",)), ("0/c/0", ("0",)), ("0/c/0/0", ("0",)))
    for prefix, names in tree:
        folder = root / prefix
        state = _stamp(folder.lstat(), True)
        remaining = set(names)
        for member in folder.iterdir():
            _require(member.name in remaining, "unexpected volume member")
            remaining.remove(member.name)
        _require(not remaining and _stamp(folder.lstat(), True) == state,
                 "incomplete or changing volume")
        yield state


def _verify_file(path, name, headers):
    before = _stamp(path.lstat())
    digest = sha256()
    with path.open("rb") as source:
        _require(_stamp(os.fstat(source.fileno())) == before, "replacement on open")
        for expected in _parts(name, headers):
            data = source.read(len(expected))
            _require(data == expected, "wrong or truncated " + name)
            digest.update(data)
        _require(source.tell() == before[2] and not source.read(1), "trailing bytes")
        _require(_stamp(os.fstat(source.fileno())) == before, "change during read")
    _require(_stamp(path.lstat()) == before, "replacement on close")
    return [name, before[2], digest.hexdigest()]


def validate_volume(root):
    """Check every closed byte and the exact file tree on a stationary volume.

    ctSha256 covers compact ASCII JSON plus LF for the sorted inventory.
    Each row is [relative POSIX filename, length in bytes, lowercase SHA-256].
    Compare the result with the independently retained registration.
    """
    root = _root(root)
    folders = tuple(_directories(root))
    headers = _headers()
    files = [_verify_file(root / name, name, headers)
             for name in sorted((*headers, _SHARD))]
    _require(tuple(_directories(root)) == folders, "changed directory tree")
    pins = {name: digest for name, _, digest in files}
    group = dict(name=root.name, codec="raw", groupSha256=pins["zarr.json"],
                 arraySha256=pins["0/zarr.json"])
    return dict(group=group, shape=list(SHAPE), ctSha256=sha256(_encode(files)).hexdigest(),
                files=files, bytes=sum(n for _, n, _ in files))


def write_volume(root):
    """Create and verify a new private ct. Leave any failed attempt incomplete."""
    root = _root(root)
    root.mkdir(mode=0o700)
    for prefix in ("0", "0/c", "0/c/0", "0/c/0/0"):
        (root / prefix).mkdir(mode=0o700)
    headers = _headers()
    for name in (*headers, _SHARD):
        with (root / name).open("xb") as sink:
            for part in _parts(name, headers):
                if sink.write(part) != len(part):
                    raise OSError("short write in synthetic volume")
    return validate_volume(root)
