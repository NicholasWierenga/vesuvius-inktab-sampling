# SPDX-License-Identifier: MIT
"""Cross-check native/run.py in a trusted stationary private directory.

The caller supplies the fresh desktop request and independently checked packet,
mesh and build. It separately reopens deck.itd and verifies its payload. A raw
halo SHA or a packet SHA cannot be reconstructed from a processed SK20 grid.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import struct
import zlib


_CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
_CAP = 96 * 1024**2


def _need(ok, label):
    if not ok:
        raise ValueError("native result mismatch: " + label)


def _integer(n, low=0, high=2**63 - 1):
    _need(type(n) is int and low <= n <= high, "integer or bound")
    return n


def _digest(text):
    _need(type(text) is str and re.fullmatch("[a-f0-9]{64}", text), "digest")
    return text


def _fields(obj, names):
    _need(type(obj) is dict and obj.keys() == set(names.split()), "record fields")


def _record(obj):
    # run.py writes canonical, sorted ASCII JSON with a final LF. Comparing
    # bytes also distinguishes true from 1, rejects duplicate keys and extras.
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _file(path, cap, *, size_only=False):
    info = path.lstat()
    _need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
          0 < info.st_size <= cap, "private output member")
    if size_only:
        _need(info.st_size == cap, "deck size")
        return
    with path.open("rb") as f:
        data = f.read(cap + 1)
    after = path.lstat()
    _need(len(data) == info.st_size and
          all(getattr(info, k) == getattr(after, k) for k in
              ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")), "changed member")
    return data


def _axis(knots, origin, size):
    _integer(knots, 2, 1048576)
    _integer(size, 1, 1536)
    _integer(origin, 0, 1 + 20 * (knots - 1) - size)
    # The parent endpoint still belongs to the preceding cell. Count pixels
    # addressing each pair of knots, including zero-weight corners.
    first = min(origin // 20, knots - 2)
    last = min((origin + size - 1) // 20, knots - 2)
    spans = [0] * (last - first + 1)
    for p in range(origin, origin + size):
        spans[min(p // 20, knots - 2) - first] += 1
    return first, spans


def _grid(data, w, h, x, y, width, height):
    left, dx = _axis(w, x, width)
    top, dy = _axis(h, y, height)
    cols, rows = len(dx) + 1, len(dy) + 1
    size = 24 * rows * cols
    header = struct.pack("<4s15I", b"SK20", 1, 20, 1, w, h, x, y, width,
                         height, left, top, cols, rows, size, 0)
    _need(len(data) == 64 + size and data[:64] == header, "SK20 extent")
    live = []
    for point in struct.iter_unpack("<6f", memoryview(data)[64:]):
        hole = all(map(math.isnan, point[:3]))
        _need(hole or all(0 < v <= 262144 for v in point[:3]), "position")
        _need(all(abs(n) <= 1 or (hole and math.isnan(n)) for n in point[3:]), "normal")
        live.append(not hole)
    active = crc = 0
    for j, repeat in enumerate(dy):
        row = bytearray()
        for i, run in enumerate(dx):
            k = j * cols + i
            valid = live[k] and live[k+1] and live[k+cols] and live[k+cols+1]
            row.extend(bytes([valid]) * run)
        active += row.count(1) * repeat
        crc = zlib.crc32(row * repeat, crc)
    return active, crc


def _clocks(record, names):
    parts = {k: _integer(record[k]) for k in names.split()}
    return dict(**parts, totalNs=sum(parts.values()))


def verify_native(dest: Path, mode: str, request: dict, mesh_sha: dict,
                  packet: dict, report: dict, build: dict) -> None:
    """Raise on any discrepancy. Read only four fixed native output names."""
    _need(mode in ("fast", "direct"), "mode")
    _need(dest.is_absolute() and dest.resolve(strict=True) == dest and dest.is_dir(),
          "output directory")
    _need({p.name for p in dest.iterdir()} ==
          {"mesh-request.json", "COMPLETE.json", "grid.sk20", "deck.itd"}, "output members")
    _fields(mesh_sha, "meta.json x.tif y.tif z.tif")
    _fields(build, "sources binaries")
    _fields(build["binaries"], "fast direct equal")
    _fields(packet, "packetSha256 listSha256 inventorySha256 stored fills")
    _fields(request, "format shape target parent sign shift depth block coreSha256 "
            "knotSha256 raysSha256 geometry keys depthMask")
    for value in (*mesh_sha.values(), build["sources"], *build["binaries"].values(),
                  packet["packetSha256"], packet["listSha256"], packet["inventorySha256"],
                  request["knotSha256"], request["raysSha256"]):
        _digest(value)
    fixed = dict(format="ITD1-request-1", sign=1, shift=0, depth=17, block=64, coreSha256=_CORE)
    _need(_record({k: request[k] for k in fixed}) == _record(fixed), "desktop profile")
    shape, target, parent = request["shape"], request["target"], request["parent"]
    _need(type(shape) is list and len(shape) == 3, "volume shape")
    for n in shape:
        _integer(n, 1, 262144)
    _fields(target, "x y width height")
    _fields(parent, "w h W H step")
    w, h = parent["w"], parent["h"]
    data = _file(dest / "grid.sk20", 64 + 24 * 79**2)
    active, validity = _grid(data, w, h, **target)
    _need(12*w*h <= _CAP and _record(parent) == _record(dict(
        w=w, h=h, W=1+20*(w-1), H=1+20*(h-1), step=20)), "parent")
    sites = target["width"] * target["height"]
    _need(_integer(request["geometry"], 0, sites) == active, "desktop geometry")
    stored = _integer(packet["stored"], 0, 6144)
    fills = _integer(packet["fills"], 0, 6144 - stored)
    blocks = stored + fills
    keys = request["keys"]
    _need(type(keys) is list and len(keys) == blocks, "requested cubes")
    previous = []
    for key in keys:
        _need(type(key) is list and len(key) == 3, "cube address")
        for v, n in zip(key, shape):
            _integer(v, 0, (n - 1) // 64)
        _need(key > previous, "duplicate or unordered cube")
        previous = key

    mesh = dict(kind="mesh", w=w, h=h, step=20, sign=1, **target, sha256=mesh_sha)
    raw = _file(dest / "mesh-request.json", 16384)
    _need(raw == _record(mesh), "mesh request")
    saved = _file(dest / "COMPLETE.json", 65536)
    receipt = json.loads(saved)
    source_bytes = _integer(receipt["inputs"]["sourceBytes"], 1, _CAP)
    grid_sha = hashlib.sha256(data).hexdigest()
    inputs = dict(shape=shape, request=mesh, sourceBytes=source_bytes, gridSha256=grid_sha,
                  blocks=blocks, stored=stored, listSha256=packet["listSha256"],
                  inventorySha256=packet["inventorySha256"])
    pack = dict(mode="pack", format="SK20", step=20, sign=1, **target, fullSource=True,
                requestSha256=hashlib.sha256(raw).hexdigest(), sourceBytes=source_bytes,
                xyzBytes=12*w*h, bytes=len(data), sha256=grid_sha,
                **_clocks(receipt["pack"], "registrationAndCoreNs readAndDecodeNs "
                          "sheetAndPackNs hashWriteCloseNs"))
    size = 32 + 18 * sites
    _file(dest / "deck.itd", size, size_only=True)
    backend = "avx2" if mode == "fast" else "direct"
    supported = _integer(report["supported"], 0, active if stored else 0)
    product = dict(complete=True, backend=backend, bytes=size, supported=supported,
                   sha256=_digest(report["sha256"]))
    _need(_record(report) == _record(product), "stdout")
    common = dict(format="ITD1", verified=True, sign=1, shift=0, **target,
                  sites=sites, supported=supported)
    nz = receipt["readback"]["nonzero"]
    _need(type(nz) is list and len(nz) == 17 and
          sum(_integer(n, 0, supported) for n in nz) >= supported, "plane counts")
    readback = dict(**common, registration_compared=True, source_compared=False,
                    bytes=size, unsupported=sites-supported, raw_bytes=17*sites,
                    raw_offset=32+sites, nonzero=nz)
    r = receipt["render"]
    clocks = _clocks(r, "knotsNs blocksNs prepareNs sampleNs sealNs publishNs")
    clocks["loadNs"] = clocks["knotsNs"] + clocks["blocksNs"]
    arena = stored * 64**3
    if mode == "fast":
        batch = _integer(r["packetSites"], 0, active)
        _need(batch % 4 == 0, "four-site packets")
        counters = dict(packetSites=batch, individualSites=active-batch)
        arena = stored * ((65**3 + 3 + 63) & ~63)
        if stored and fills:
            arena += (65**2 + 65 + 4 + 63) & ~63
    else:
        one = _integer(r["singleCubeRays"], 0, active)
        counters = dict(singleCubeRays=one,
                        boundarySamples=_integer(r["boundarySamples"], 0, 17*active))
    # Both native Linux x86-64 directory types store a uint64 key and pointer.
    slots = 1 << (max(2, 2*blocks) - 1).bit_length()
    render = dict(**common, mode="fused", complete=True, backend=backend, step=20,
                  depth=17, threads=4, active=active, blocks=blocks, stored=stored,
                  zeroBlocks=fills, blockBytes=stored*64**3, arenaBytes=arena,
                  directoryBytes=16*slots, knotBytes=len(data), outputBytes=size,
                  crc32=_integer(r["crc32"], 0, 2**32-1), validityCrc32=validity,
                  **counters, **clocks)
    expected = dict(product=product, shape=shape, inputs=inputs, pack=pack,
                    render=render, readback=readback, build=build)
    _need(saved == _record(expected), "completion record")
