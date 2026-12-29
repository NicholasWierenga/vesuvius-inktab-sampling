# SPDX-License-Identifier: MIT
"""Generated-only Linux control, CPython 3.12 -I -B -S, private fresh paths.

generated.py mesh MESH
desktop/cli.mjs plan CORE MESH 19 12 1030 2 2 4 3 PLAN
generated.py store PLAN/request.json STORE
Use zero or missing instead of store for the two alternative source states.

Use the reported pins for the bridge, then render with the original plan.
Compare its one padded cube and the final deck to the expected SHA-256s.
The X=1024 boundary separates stored data from a literal indexed fill.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from struct import pack, pack_into
import sys
from zlib import crc32

CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
SHAPE = [19, 12, 1030]
KNOTS = [(1020.5 + u, 2 + v, 9) for v in range(7) for u in range(9)]
SIZE = 64**3


def require(ok):
    if not ok:
        raise ValueError("Unexpected generated control")


def digest(data):
    return sha256(data).hexdigest()


def document(obj):
    return (json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def put(path, data):
    with path.open("xb") as out:
        require(out.write(data) == len(data))
    require(path.read_bytes() == data)
    return digest(data)


def new_root(arg):
    root = Path(arg)
    require(root.anchor == "/" and root.name and str(root) == arg and
            root.parent.resolve(strict=True) == root.parent and
            not root.name.lower().endswith(".partial"))
    root.mkdir(mode=0o700)
    return root


def mesh(arg):
    root = new_root(arg)
    # A single Float32 strip precedes the classic TIFF directory.
    tags = [(256, 4, 9), (257, 4, 7), (258, 3, 32), (259, 3, 1),
            (262, 3, 1), (273, 4, 8), (274, 3, 1), (277, 3, 1),
            (278, 4, 7), (279, 4, 252), (284, 3, 1), (339, 3, 3)]
    ifd = pack("<H", len(tags)) + b"".join(
        pack("<HHII", tag, kind, 1, value) for tag, kind, value in tags) + bytes(4)
    pins = {"meta.json": put(root / "meta.json", document({"scale": 1}))}
    for axis, values in zip("xyz", zip(*KNOTS)):
        name = axis + ".tif"
        pins[name] = put(root / name, pack("<2sHI63f", b"II", 42, 260, *values) + ifd)
    return {"meshSha256": pins, "box": SHAPE + [2, 2, 4, 3]}


def request_pin(arg):
    path = Path(arg)
    require(path.anchor == "/" and str(path.resolve(strict=True)) == arg and
            path.is_file() and path.stat().st_nlink == 1)
    with path.open("rb") as src:
        raw = src.read(4097)
    require(0 < len(raw) <= 4096)
    doc = json.loads(raw.decode("ascii"))
    # The smoothing halo covers all 63 knots. Only the CLI computes the rays.
    xyz = b"".join(pack("<3f", *point) for point in KNOTS)
    require(re.fullmatch("[0-9a-f]{64}", doc["raysSha256"]))
    require(raw == document({
        "format": "ITD1-request-1", "shape": SHAPE,
        "target": {"x": 2, "y": 2, "width": 4, "height": 3},
        "parent": {"w": 9, "h": 7, "W": 9, "H": 7, "step": 1},
        "sign": 1, "shift": 0, "depth": 17, "block": 64, "coreSha256": CORE,
        "knotSha256": digest(xyz), "raysSha256": doc["raysSha256"], "geometry": 12,
        "keys": [[0, 0, 15], [0, 0, 16]], "depthMask": [131071, 131071]}))
    return digest(raw)


def headers(compressed):
    spatial = {"axes": [{"name": axis, "type": "space"} for axis in "zyx"],
               "datasets": [{"path": "0", "coordinateTransformations": [
                   {"type": "scale", "scale": [1, 1, 1]}]}]}
    group = {"zarr_format": 3, "node_type": "group",
             "attributes": {"ome": {"version": "0.5", "multiscales": [spatial]}}}
    indexed = {"chunk_shape": [64]*3, "codecs": [{"name": "bytes"}],
               "index_location": "end", "index_codecs": [
                   {"name": "bytes", "configuration": {"endian": "little"}},
                   {"name": "crc32c"}]}
    if compressed:
        profile = {"predictor": "fast", "quant": 1}
        group["attributes"]["zarr_transform"] = {
            "vc_delta3d_version": "0.3.2", "chunk_size": 64, "shard_chunks": 16,
            "level0_compressor": {"id": "vc-delta3d", **profile}}
        indexed["codecs"].append({"name": "vc-delta3d", "configuration": profile})
    array = {"zarr_format": 3, "node_type": "array", "shape": SHAPE,
             "dimension_names": list("zyx"), "data_type": "uint8", "fill_value": 0,
             "chunk_grid": {"name": "regular", "configuration": {"chunk_shape": [1024]*3}},
             "chunk_key_encoding": {"name": "default", "configuration": {"separator": "/"}},
             "codecs": [{"name": "sharding_indexed", "configuration": indexed}]}
    return document(group), document(array)


def shard(pairs):
    index = bytearray(b"\xff" * 65536)
    bodies = bytearray()
    for slot, body in pairs:
        pack_into("<QQ", index, slot * 16, len(bodies), len(body))
        bodies.extend(body)
    # Bitwise CRC-32C. The ITD1 checksum below uses the IEEE polynomial.
    c = 0xffffffff
    for b in index:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ (0x82f63b78 if c & 1 else 0)
    return bodies + index + pack("<I", c ^ 0xffffffff)


def expected_deck():
    # At X=1022.5 the first column averages local X=62 and 63.
    # The second averages X=63 and zero. Both remaining columns are fill.
    payload = bytearray([1, 1, 0, 0] * 3)
    for d in range(-8, 9):
        for y in (4, 5, 6):
            payload.extend([145 + 2*abs(d) + 4*y, 73 + abs(d) + 2*y, 0, 0])
    prefix = pack("<4s4IHHI", b"ITD1", 4, 3, 2, 2, 1, 17, 6)
    return prefix + pack("<I", crc32(prefix + payload)) + payload


def store(request, arg, mode="store", *, encode=None):
    """For a separate compressed control only, supply a trusted q1 encoder."""
    require(mode in ("store", "zero", "missing"))

    def frame(data):
        if encode is None:
            return bytes(data)
        encoded = encode(bytes(data))
        require(type(encoded) is bytes and 8 <= len(encoded) <= 1179648)
        return encoded

    pin = request_pin(request)
    root = new_root(arg)
    shards = root / "0/c/0/0"
    shards.mkdir(parents=True)
    group, array = headers(encode is not None)
    gp = put(root / "zarr.json", group)
    ap = put(root / "0/zarr.json", array)
    body = bytearray(b"\xa5" * SIZE)  # Nonzero overhang must be masked only outside Z,Y.
    cube = bytearray(SIZE)
    for z in range(19):
        for y in range(12):
            start = z * 4096 + y * 64
            row = bytes(2 * (10 + abs(z-9) + 2*y + x) for x in range(64))
            body[start:start+64] = cube[start:start+64] = row
    # Slot 14 is unrequested and must incur no body read. In the default
    # control every slot in the second shard is indexed fill.
    selected = frame(body)
    left = put(shards / "0", shard([(14, frame(b"\x33" * SIZE)), (15, selected)]))
    if mode == "missing":
        # An absent shard cannot certify the second key as fill.
        return {"name": root.name, "requestSha256": pin, "groupSha256": gp,
                "arraySha256": ap, "expected": {"refuse": True}}
    zero = mode == "zero"
    other = frame(bytes(SIZE)) if zero else b""
    right = put(shards / "1", shard([(0, other)] if zero else []))
    listing = b"0 0 15 0.0.15.raw\n" + (
        b"0 0 16 0.0.16.raw\n" if zero else b"0 0 16 -\n")
    packet = sha256(listing)
    packet.update(sha256(cube).digest())
    if zero:
        packet.update(sha256(bytes(SIZE)).digest())
    stored = 1 + int(zero)
    return {"name": root.name, "shape": SHAPE, "requestSha256": pin,
            "groupSha256": gp, "arraySha256": ap,
            "shardSha256": {"c/0/0/0": left, "c/0/0/1": right},
            "expected": {"cubeSha256": digest(cube), "deckSha256": digest(expected_deck()),
                         "listSha256": digest(listing), "packetSha256": packet.hexdigest(),
                         "supported": 6, "deckBytes": 248, "stored": stored,
                         "fills": 2 - stored, "shardReads": 2 + stored, "indexBytes": 131080,
                         "bodyReads": stored, "bodyBytes": len(selected) + len(other)}}


if __name__ == "__main__":
    os.umask(0o077)
    try:
        require(sys.platform == "linux")
        match sys.argv[1:]:
            case ["mesh", out]:
                result = mesh(out)
            case [mode, request, out] if mode in {"store", "zero", "missing"}:
                result = store(request, out, mode)
            case _:
                raise ValueError("Use mesh NEW_DIR or store|zero|missing REQUEST_JSON NEW_DIR")
        sys.stdout.buffer.write(document(result))
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        sys.exit("Generated control refused. Discard any partial output.")
