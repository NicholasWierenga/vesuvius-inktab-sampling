# SPDX-License-Identifier: MIT
"""Generated-only, one-way intake for a private, trusted blocking pipe.

The caller owns the writer, closes it on *every* exit, and waits for the child.
source(emit) must return only after source close and registration confirmation.
Its emit order is prepare.deliver's verified fills first, then arbitrary bodies.
"""
from hashlib import sha256
from struct import pack
from zlib import crc32

SIZE, LIMIT = 64**3, 6144


def require(ok, why):
    if not ok:
        raise ValueError(why)


def send(out, shape, target, keys, source, *, approved_packet=None):
    """Send a single candidate and return the canonical packet.py hash fields.

    shape is (Z,Y,X), target is (left,top,width,height), keys is a tuple of
    strictly sorted (bz,by,bx). A trusted earlier packet pin is optional.
    No marker is sent on an upstream error, even after the final body.
    """
    def vector(a, n):
        return type(a) is tuple and len(a) == n and all(type(i) is int for i in a)

    require(vector(shape, 3) and all(1 <= n <= 262144 for n in shape), "shape")
    require(vector(target, 4) and all(1 <= n <= 1536 for n in target[2:]) and
            all(0 <= i <= 2147483647 - n for i, n in zip(target, target[2:])), "target")
    require(type(keys) is tuple and len(keys) <= LIMIT, "key budget")
    index = {}
    for i, key in enumerate(keys):
        require(vector(key, 3) and all(0 <= 64*a < n for a, n in zip(key, shape))
                and (not i or keys[i-1] < key), "invalid or repeated key")
        index[key] = i

    # None = unreceived, b"" = verified fill, 32 bytes = stored, even for all-zero.
    digests = [None] * len(keys)
    started, live, crc = False, True, 0

    def write(data):
        nonlocal crc
        view = memoryview(data)
        while view:
            n = out.write(view)
            if type(n) is not int or not 0 < n <= len(view):
                raise OSError("short pipe write")
            view = view[n:]
        crc = crc32(data, crc)

    def start():
        nonlocal started
        head = bytearray(pack("<4s8I", b"IBP1", *shape, *target, len(keys)))
        for key, digest in zip(keys, digests):
            head.extend(pack("<4H", *key, int(digest != b"")))
        write(head)
        started = True

    def emit(key, body):
        nonlocal live
        require(live, "closed pipe")
        live = False  # A caught error permanently poisons this delivery.
        require(vector(key, 3) and key in index, "unplanned key")
        i = index[key]
        require(digests[i] is None, "duplicate delivery")
        if body is None:
            require(not started, "fill after a stored body")
            digests[i] = b""
        else:
            require(type(body) is bytes and len(body) == SIZE, "cube size or type")
            if not started:
                start()
            digests[i] = sha256(body).digest()
            write(pack("<I", i))
            write(body)
        live = True

    try:
        stats = source(emit)
        require(live and None not in digests, "failed or incomplete source")
    finally:
        live = False
    stored = sum(bool(d) for d in digests)
    require(type(stats) is dict and type(stats.get("stored")) is int and
            type(stats.get("fills")) is int and stats["stored"] == stored and
            stats["fills"] == len(keys)-stored, "source accounting")
    if not started:
        start()

    listing = bytearray()
    for key, digest in zip(keys, digests):
        name = "%d.%d.%d.raw" % key if digest else "-"
        listing.extend(("%d %d %d %s\n" % (*key, name)).encode("ascii"))
    if not listing:
        listing.extend(b"\n")
    packet = sha256(listing)
    list_sha = packet.hexdigest()
    for digest in digests:
        if digest:
            packet.update(digest)
    result = dict(listBytes=len(listing), listSha256=list_sha,
                  packetSha256=packet.hexdigest(), cubeBytes=stored * SIZE)
    require(approved_packet is None or
            (type(approved_packet) is str and approved_packet == result["packetSha256"]),
            "packet pin mismatch")
    write(pack("<4sI", b"DONE", crc))
    return result
