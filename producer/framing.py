# SPDX-License-Identifier: MIT
"""Observe complete bridge.send writes and withhold the IBP1 commit marker."""
from hashlib import sha256
from itertools import pairwise
from struct import iter_unpack, pack
from zlib import crc32

from continuousD.physical import check_body


_CUBE = 64 ** 3


def _need(ok, reason):
    if not ok:
        raise ValueError("IBP1 meter: " + reason)


def _frame(data, size):
    view = memoryview(data).cast("B")
    _need(len(view) == size, "wrong write boundary")
    # Freeze mutable headers. Bridge bodies already span immutable byte strings.
    if type(view.obj) is bytes and len(view.obj) == size:
        return view.obj
    return bytes(view)


class Meter:
    """One trusted blocking sink. Caller closes it on every exit, including errors.

    Use the same admitted shape, target and sorted keys as bridge.send.
    guard() raises to cancel between writes. No retry after a failed operation.
    """

    def __init__(self, out, shape, target, keys, guard):
        _need(callable(out.write) and callable(guard), "writer or guard")
        _need(type(shape) is tuple and len(shape) == 3 and
              all(type(n) is int and 1 <= n <= 262144 for n in shape), "shape")
        _need(type(target) is tuple and len(target) == 4 and
              all(type(n) is int for n in target) and
              all(1 <= n <= 1536 and 0 <= p <= 2147483647 - n
                  for p, n in zip(target, target[2:])), "target")
        _need(type(keys) is tuple and len(keys) <= 6144, "key budget")
        self._write, self._guard = out.write, guard
        self._shape, self._keys = shape, keys
        self._prefix = pack("<4s8I", b"IBP1", *shape, *target, len(keys))
        self._digests, self._index, self._trailer = None, None, None
        self._order = []
        self._wire, self._sequence = sha256(), sha256()
        self._size = self._crc = 0
        self._state = "ready"

    @property
    def ordinals(self):
        """Table indices of complete stored bodies in actual delivery order."""
        return tuple(self._order)

    def _enter(self):
        # A callback cannot resume its outer operation by catching a reentry error.
        if self._state != "ready":
            self._state = "closed"
            raise ValueError("IBP1 meter: closed")
        self._state = "busy"

    def _declare(self, frame):
        _need(frame[:36] == self._prefix, "registration")
        self._digests = []
        listing = bytearray()
        for i, (z, y, x, stored) in enumerate(iter_unpack("<4H", frame[36:])):
            key = self._keys[i]
            check_body(self._shape, key, None)
            _need(key == (z, y, x) and stored <= 1 and
                  (not i or self._keys[i - 1] < key), "declaration")
            # Only a pending stored ordinal can receive a body, even a zero one.
            self._digests.append(None if stored else b"")
            name = f"{z}.{y}.{x}.raw" if stored else "-"
            listing.extend(f"{z} {y} {x} {name}\n".encode("ascii"))
        self._stored = self._digests.count(None)
        if not listing:
            listing.extend(b"\n")
        self._list_bytes, self._packet = len(listing), sha256(listing)

    def _forward(self, frame):
        view = memoryview(frame)
        while view:
            self._guard()
            _need(self._state == "busy", "reentry")
            n = self._write(view)
            _need(self._state == "busy", "reentry")
            if type(n) is not int or not 0 < n <= len(view):
                raise OSError("invalid IBP1 write progress")
            view = view[n:]

    def write(self, data):
        """Accept one complete header, ordinal, cube or trailer from bridge.send."""
        self._enter()
        _need(self._trailer is None, "write after trailer")
        body_index = None
        if self._digests is None:
            frame = _frame(data, 36 + 8 * len(self._keys))
            self._declare(frame)
        elif len(self._order) == self._stored:
            frame = _frame(data, 8)
            _need(frame == pack("<4sI", b"DONE", self._crc), "completion or CRC")
            self._trailer = frame
        elif self._index is None:
            frame = _frame(data, 4)
            i = int.from_bytes(frame, "little")
            _need(i < len(self._keys) and self._digests[i] is None,
                  "unknown, fill or repeated ordinal")
            self._index = i
            self._sequence.update(frame)
        else:
            frame = _frame(data, _CUBE)
            body_index = self._index
            check_body(self._shape, self._keys[body_index], frame)
            self._digests[body_index] = sha256(frame).digest()
            self._index = None
        if self._trailer is None:
            self._forward(frame)
            self._crc = crc32(frame, self._crc)
            if body_index is not None:
                self._order.append(body_index)
        self._wire.update(frame)
        self._size += len(frame)
        self._state = "ready"
        return len(frame)

    def finish(self, packet, *, before_commit=None):
        """Compare the bridge result, run final checks, then send the held trailer.

        ordinalSha256 covers the actual four-byte little-endian ordinals only.
        canonicalOrder means increasing stored indices. Fill gaps are allowed.
        """
        self._enter()
        _need(self._trailer is not None and None not in self._digests and
              self._size == 44 + 8 * len(self._keys) + (4 + _CUBE) * self._stored,
              "incomplete delivery")
        self._guard()
        _need(self._state == "busy", "reentry")
        listing_hash = self._packet.hexdigest()
        for digest in self._digests:
            if digest:
                self._packet.update(digest)
        facts = dict(listBytes=self._list_bytes, listSha256=listing_hash,
                     cubeBytes=_CUBE * self._stored, packetSha256=self._packet.hexdigest())
        _need(type(packet) is dict and packet.keys() == facts.keys() and
              all(type(k) is str for k in packet) and
              all(type(packet[k]) is type(v) and packet[k] == v for k, v in facts.items()),
              "canonical packet mismatch")
        facts.update(wireBytes=self._size, wireSha256=self._wire.hexdigest(),
                     ordinalSha256=self._sequence.hexdigest(),
                     canonicalOrder=all(a < b for a, b in pairwise(self._order)))
        if before_commit is not None:
            _need(before_commit(facts.copy()) is None, "commit refused")
        self._forward(self._trailer)
        self._state = "closed"
        return facts
