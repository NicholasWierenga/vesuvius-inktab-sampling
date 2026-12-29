# SPDX-License-Identifier: MIT
"""Independent postflight for the small generated example only.

Use after clean shutdown and check_result.py. This reads a stationary result,
never the mesh or volume. No application, generator or third-party imports.
"""
from hashlib import sha256
import json
from pathlib import Path
import stat
from struct import pack, unpack_from
import sys
from zlib import crc32


WIDTH, HEIGHT = 73, 53
SITES = WIDTH * HEIGHT
SUPPORTED = SITES - 28 * 10
TARGET = dict(x=11, y=13, width=WIDTH, height=HEIGHT)
KEYS = [[0, y, x] for y in (0, 1) for x in (0, 1)]


def need(ok):
    if not ok:
        raise ValueError("generated comparison failed")


def read(path, limit):
    def stamp():
        s = path.lstat()
        need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and 0 < s.st_size <= limit
             and path.resolve(strict=True) == path)
        return s.st_size, s.st_dev, s.st_ino, s.st_mtime_ns, s.st_ctime_ns

    before = stamp()
    with path.open("rb") as f:
        data = f.read(limit + 1)
    need(len(data) == before[0] and stamp() == before)
    return data


def subset(actual, **wanted):
    # Compare typed JSON fields. An integer count cannot be a boolean.
    got = {key: actual[key] for key in wanted}
    need(json.dumps(got, sort_keys=True) == json.dumps(wanted, sort_keys=True))


def check_delivery(sender, request_pin):
    # The lower-right cube has no stored body. Reconstruct the canonical
    # packet commitment from horizontal byte ramps, one row at a time.
    lines = []
    for _, y, x in KEYS:
        name = "-" if x == y == 1 else f"0.{y}.{x}.raw"
        lines.append(f"0 {y} {x} {name}\n")
    listing = "".join(lines).encode("ascii")
    packet = sha256(listing)
    for _, by, bx in KEYS[:-1]:
        cube = sha256()
        for z in range(64):
            for y in range(64 * by, 64 * by + 64):
                first = 8 + z + 64 * bx + y // 5
                cube.update(bytes(range(first, first + 64)))
        packet.update(cube.digest())
    subset(sender, ok=True, protocol="IBP1", requestSha256=request_pin,
           keys=4, stored=3, fills=1, codec="raw", shards=1, bodyReads=1,
           bodyBytes=3 * 64**3, listBytes=len(listing), listSha256=sha256(listing).hexdigest(),
           packetSha256=packet.hexdigest(), canonicalOrder=True)


def check_layers(deck):
    need(len(deck) == 32 + 18 * SITES)
    need(unpack_from("<4s4I4BII", deck) == (
        b"ITD1", WIDTH, HEIGHT, 11, 13, 1, 0, 17, 0, SUPPORTED, crc32(deck[:28] + deck[32:])))
    # Parent (u,v) has position (8+u,8+v,32) and normal +Z. Global X is
    # 19..91. Only X<64 remains supported for the ten rows at global Y>=64.
    for row in range(HEIGHT):
        y = 21 + row
        live = WIDTH if y < 64 else 64 - 19
        zeros = bytes(WIDTH - live)
        start = 32 + row * WIDTH
        need(deck[start:start + WIDTH] == b"\x01" * live + zeros)
        for layer in range(17):
            # First X is 19. Layer zero is Z=24. A row rises by one per X.
            first = 51 + layer + y // 5
            start += SITES
            need(deck[start:start + WIDTH] == bytes(range(first, first + live)) + zeros)


def check(folder):
    need(folder.anchor == "/" and folder != Path("/") and folder.resolve(strict=True) == folder)
    request = read(folder / "plan/request/request.json", 65536)
    req_pin = sha256(request).hexdigest()
    knots = b"".join(pack("<3f", x, y, 32)
                     for y in range(8, 89, 20) for x in range(8, 109, 20))
    subset(json.loads(request), format="ITD1-request-1", target=TARGET, shape=[64, 128, 128],
           parent=dict(w=6, h=5, W=101, H=81, step=20), sign=1, shift=0, depth=17,
           block=64, keys=KEYS, depthMask=[(1 << 17) - 1] * 4, geometry=SITES,
           knotSha256=sha256(knots).hexdigest())
    sender = json.loads(read(folder / "pair/producer.json", 65536))
    check_delivery(sender, req_pin)
    deck = read(folder / "result/inspection/deck.itd", 32 + 18 * SITES)
    check_layers(deck)
    pin = sha256(deck).hexdigest()
    subset(json.loads(read(folder / "verified.json", 65536)), complete=True, mode="direct",
           format="local-inspect-stream-v1", preboundPacket=False, requestSha256=req_pin,
           producer=sender, product=dict(sha256=pin, bytes=len(deck), supported=SUPPORTED))
    return dict(matched=True, bytes=len(deck), supported=SUPPORTED, deckSha256=pin)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Use python3.12 -I -B -S stream/reference.py NEW_DIR")
    try:
        need(sys.platform == "linux" and sys.implementation.name == "cpython"
             and sys.version_info[:2] == (3, 12) and sys.flags.isolated
             and sys.flags.no_site and sys.flags.dont_write_bytecode and not sys.flags.optimize)
        result = check(Path(sys.argv[1]))
        print(json.dumps(result, sort_keys=True, separators=(",", ":")), flush=True)
    except Exception:
        sys.exit("Generated reference mismatch or unreadable result. Withhold the output.")
