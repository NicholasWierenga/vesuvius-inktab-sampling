# SPDX-License-Identifier: MIT
"""Independent packet readback for a stationary, private Linux working directory.

Pass the canonically parsed desktop request and the preparation stdout object.
This binds the two consumer digests. It cannot attest the original shard bodies,
prove absence from a shard index, or reconstruct exact compressed read lengths.
"""
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

_CUBE = 64 ** 3
_TAIL = 16 ** 3 * 16 + 4
_READ = 2_000_000
_COUNTS = set("keys shards indexBytes bodyBytes bodyReads shardReads stored fills listBytes cubeBytes".split())
_HASHES = set("requestSha256 groupSha256 arraySha256 bindingSha256 listSha256 packetSha256".split())


def _need(ok):
    if not ok:
        raise ValueError("Packet validation failed")


def _pin(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{64}", s) is not None


def _header(q, pin, group, r):
    _need(type(group) is dict and group.keys() == {"name", "groupSha256", "arraySha256", "codec"})
    _need(type(group["name"]) is str and group["name"] and group["codec"] in ("raw", "vc-delta3d"))
    _need(type(r) is dict and r.keys() == _COUNTS | _HASHES | {"ok", "shape", "target", "codec"})
    _need(r["ok"] is True and all(type(r[k]) is int and r[k] >= 0 for k in _COUNTS))
    _need(all(_pin(r[k]) for k in _HASHES) and _pin(pin) and pin == r["requestSha256"])
    _need(all(r[k] == group[k] for k in ("groupSha256", "arraySha256", "codec")))
    # The desktop parser has already checked the full request grammar and rays pins.
    _need(type(q) is dict and type(q["keys"]) is list and len(q["keys"]) == r["keys"] <= 6144)
    data = (json.dumps(q, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
    _need(len(data) <= 2 ** 21 and sha256(data).hexdigest() == pin)
    for item in (q, r):
        shape, target = item["shape"], item["target"]
        _need(type(shape) is list and len(shape) == 3 and
              all(type(n) is int and 1 <= n <= 262144 for n in shape))
        _need(type(target) is dict and target.keys() == {"x", "y", "width", "height"} and
              all(type(v) is int and v >= 0 for v in target.values()) and
              all(1 <= target[k] <= 2048 for k in ("width", "height")))
    _need(q["shape"] == r["shape"] and q["target"] == r["target"])
    identity = ["ct1", group["name"], q["shape"], group["groupSha256"], group["arraySha256"]]
    encoded = json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _need(sha256(encoded).hexdigest() == r["bindingSha256"])
    prev = None
    for key in q["keys"]:
        _need(type(key) is list and len(key) == 3 and
              all(type(i) is int and 0 <= 64 * i < n for i, n in zip(key, q["shape"])))
        _need(prev is None or prev < key)
        prev = key
    _need(r["stored"] + r["fills"] == r["keys"] and r["cubeBytes"] == r["stored"] * _CUBE)
    _need(1 <= r["listBytes"] <= 137 * 6144)


def _account(r, shards, bodies):
    n, m = len(shards), sum(bodies.values())
    _need(n == r["shards"] <= 64 and r["indexBytes"] == n * _TAIL and m == r["stored"])
    reads, size = r["bodyReads"], r["bodyBytes"]
    _need(r["shardReads"] == n + reads and len(bodies) <= reads <= m)
    _need(size <= min(3 << 30, _READ * reads))
    if r["codec"] == "raw":
        per_read = _READ // _CUBE
        _need(size == m * _CUBE)
        _need(reads >= sum((count + per_read - 1) // per_read for count in bodies.values()))
    else:
        _need(m * 8 <= size <= m * (4 * _CUBE + 131072))


@contextmanager
def _directory(folder):
    _need(isinstance(folder, Path) and folder.anchor == "/" and
          len(folder.parts) > 1 and ".." not in folder.parts)
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags | os.O_PATH)
    try:
        for part in folder.parts[1:-1]:
            old, fd = fd, os.open(part, flags | os.O_PATH, dir_fd=fd)
            os.close(old)
        old, fd = fd, os.open(folder.name, flags | os.O_RDONLY, dir_fd=fd)
        os.close(old)
        yield fd
    finally:
        os.close(fd)


def _version(s):
    return (s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _mark(fd, name):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    _need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino)
    return _version(info)


def _read(fd, name, length, versions):
    version = _mark(fd, name)
    _need(version[4] == length)
    f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=fd)
    try:
        _need(_version(os.fstat(f)) == version)
        data = os.pread(f, length, 0)
        _need(len(data) == length and _version(os.fstat(f)) == version)
    finally:
        os.close(f)
    versions[name] = version
    return data


def _padding(data, key, shape):
    nz, ny, nx = (min(64, n - 64 * i) for n, i in zip(shape, key))
    if nz < 64:
        _need(data.count(b"\0", nz * 4096) == (64 - nz) * 4096)
    if ny == nx == 64:
        return
    for z in range(nz):
        base = z * 4096
        if ny < 64:
            _need(data.count(b"\0", base + ny * 64, base + 4096) == (64 - ny) * 64)
        if nx < 64:
            for start in range(base, base + ny * 64, 64):
                _need(data.count(b"\0", start + nx, start + 64) == 64 - nx)


def _inspect(fd, q, r):
    versions, shards, bodies = {}, set(), Counter()
    listing = _read(fd, "list.txt", r["listBytes"], versions)
    packet = sha256(listing)
    list_hash = packet.hexdigest()
    _need(list_hash == r["listSha256"])
    inventory = sha256(list_hash.encode("ascii"))
    rows = listing.split(b"\n", 6145)[:-1] if q["keys"] else []
    _need(listing.endswith(b"\n") and listing.count(b"\n") == max(1, r["keys"]))
    _need(len(rows) == r["keys"] and (rows or listing == b"\n"))
    for key, row in zip(q["keys"], rows, strict=True):
        shard = tuple(i // 16 for i in key)
        shards.add(shard)
        prefix = ("%d %d %d " % tuple(key)).encode("ascii")
        if row == prefix + b"-":
            inventory.update(b"0")
            continue
        name = "%d.%d.%d.raw" % tuple(key)
        _need(row == prefix + name.encode("ascii"))
        bodies[shard] += 1
        data = _read(fd, name, _CUBE, versions)
        _padding(data, key, q["shape"])
        packet.update(sha256(data).digest())
        inventory.update(b"1")
        inventory.update(data)
        del data
    _account(r, shards, bodies)
    _need(packet.hexdigest() == r["packetSha256"])
    unseen = set(versions)
    with os.scandir(fd) as entries:
        for entry in entries:
            _need(entry.name in unseen)
            unseen.remove(entry.name)
    _need(not unseen and all(_mark(fd, name) == v for name, v in versions.items()))
    return dict(packetSha256=packet.hexdigest(), listSha256=list_hash,
                inventorySha256=inventory.hexdigest(), stored=r["stored"], fills=r["fills"])


def verify_packet(folder: Path, request: dict, request_sha: str, group: dict, receipt: dict) -> dict:
    """Recheck before and after native consumption. Compare both returns and the native digest."""
    try:
        _header(request, request_sha, group, receipt)
        with _directory(folder) as fd:
            start = _version(os.fstat(fd))
            result = _inspect(fd, request, receipt)
            with _directory(folder) as current:
                _need(start == _version(os.fstat(fd)) == _version(os.fstat(current)))
            return result
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise ValueError("Packet validation failed") from None
