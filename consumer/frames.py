# SPDX-License-Identifier: MIT
"""One-shot IBP1 relay for a trusted blocking native pipe.

The owner checks the full desktop registration, observes producer EOF and
clean exit, and verifies the independent source receipt in before_commit.
Close the sink on every outcome and separately check the renderer and deck.
This module verifies the received bytes. It cannot certify a source fill.
"""
from hashlib import sha256
from struct import iter_unpack, pack, unpack
from zlib import crc32

_CUBE = 64 ** 3


def _need(ok, reason):
    if not ok:
        raise ValueError("IBP1 " + reason)


def _selection(q):
    # Check exactly the subset of the independently parsed request on this wire.
    _need(type(q) is dict, "request")
    s, t, rows = q.get("shape"), q.get("target"), q.get("keys")
    _need(type(s) is list and len(s) == 3 and
          all(type(n) is int and 1 <= n <= 262144 for n in s), "shape")
    _need(type(t) is dict and t.keys() == {"x", "y", "width", "height"}
          and all(type(n) is int for n in t.values()), "target")
    xywh = t["x"], t["y"], t["width"], t["height"]
    _need(all(1 <= size <= 1536 and 0 <= pos <= 2147483647 - size
              for pos, size in zip(xywh[:2], xywh[2:])), "rectangle")
    _need(type(rows) is list and len(rows) <= 6144, "selection size")
    keys = []
    for row in rows:
        _need(type(row) is list and len(row) == 3 and
              all(type(b) is int and 0 <= b * 64 < n for b, n in zip(row, s)), "key")
        key = tuple(row)
        _need(not keys or keys[-1] < key, "key order")
        keys.append(key)
    return tuple(s), xywh, tuple(keys)


def _check_edge(cube, shape, key):
    """Check all physical overhang without making any raw subarray copies."""
    nz, ny, nx = (min(64, n - 64 * b) for n, b in zip(shape, key))
    if nz < 64:
        _need(cube.count(b"\0", nz * 4096) == (64 - nz) * 4096, "z padding")
    if ny == nx == 64:
        return
    for z in range(nz):
        plane = z * 4096
        if ny < 64:
            _need(cube.count(b"\0", plane + ny * 64, plane + 4096) == (64 - ny) * 64,
                  "y padding")
        if nx < 64:
            for row in range(plane, plane + ny * 64, 64):
                _need(cube.count(b"\0", row + nx, row + 64) == 64 - nx, "x padding")


class Frames:
    """feed accepts contiguous binary fragments. All writes are borrowed.

    The sink must consume its accepted prefix synchronously, reporting a
    positive integer length. One reusable 64-cubed buffer suffices for stored
    payloads. Empty and all-fill streams allocate only declaration storage.
    No sink access from another thread or reentry from a callback is allowed.
    """
    def __init__(self, sink, request):
        self._shape, self._target, self._keys = _selection(request)
        self._request, self._sink = request, sink
        n = len(self._keys)
        self._head = pack("<4s8I", b"IBP1", *self._shape, *self._target, n)
        self._buf = bytearray(36 + 8 * n)
        self._phase, self._need, self._used = "declarations", len(self._buf), 0
        self._wire, self._ordinals = sha256(), sha256()
        self._crc = self._size = 0
        self._last, self._ordered = -1, True
        self._state = "ready"

    def _enter(self):
        if self._state != "ready":
            self._state = "closed"
            raise ValueError("IBP1 closed")
        self._state = "busy"

    def _write(self, view):
        while view:
            sent = self._sink.write(view)
            _need(self._state == "busy", "reentry")
            if type(sent) is not int or not 0 < sent <= len(view):
                raise OSError("IBP1 sink made invalid progress")
            view = view[sent:]

    def _table(self, table):
        # b"" is an explicit fill. None is an outstanding stored ordinal.
        self._digests, self._packet, self._list_bytes = [], sha256(), 0
        for key, row in zip(self._keys, iter_unpack("<4H", table), strict=True):
            _need(row[:3] == key and row[3] in (0, 1), "declaration")
            z, y, x = key
            name = f"{z}.{y}.{x}.raw" if row[3] else "-"
            line = f"{z} {y} {x} {name}\n".encode("ascii")
            self._packet.update(line)
            self._list_bytes += len(line)
            self._digests.append(None if row[3] else b"")
        if not self._keys:
            self._packet.update(b"\n")
            self._list_bytes = 1
        self._list_sha = self._packet.hexdigest()
        self._stored = self._remaining = self._digests.count(None)
        if self._stored:
            self._buf = bytearray(_CUBE)

    def _advance(self):
        raw = memoryview(self._buf)[:self._need].toreadonly()
        self._wire.update(raw)
        self._size += len(raw)
        self._used = 0
        if self._phase == "trailer":
            _need(raw == pack("<4sI", b"DONE", self._crc), "invalid trailer")
            self._trailer = bytes(raw)
            self._phase, self._need, self._buf = "pending", 0, None
            return
        if self._phase == "declarations":
            self._table(raw[36:])
        elif self._phase == "ordinal":
            i, = unpack("<I", raw)
            _need(i < len(self._keys) and self._digests[i] is None, "invalid ordinal")
            self._ordinals.update(raw)
            self._ordered = self._ordered and self._last < i
            self._last = i
        else:
            _need(self._phase == "body", "frame")
            _check_edge(self._buf, self._shape, self._keys[self._last])
            self._digests[self._last] = sha256(raw).digest()
            self._remaining -= 1
        self._crc = crc32(raw, self._crc)
        self._write(raw)
        if self._phase == "ordinal":
            self._phase, self._need = "body", _CUBE
        elif self._remaining:
            self._phase, self._need = "ordinal", 4
        else:
            self._phase, self._need = "trailer", 8

    def feed(self, chunk):
        """Consume the fragment in full. Never forward the eight-byte trailer."""
        self._enter()
        try:
            view = memoryview(chunk).cast("B")
            while view:
                _need(self._need, "trailing bytes")
                count = min(len(view), self._need - self._used)
                end = self._used + count
                memoryview(self._buf)[self._used:end] = view[:count]
                if self._phase == "declarations" and self._used < 36 <= end:
                    _need(self._buf[:36] == self._head, "header")
                self._used = end
                if end == self._need:
                    self._advance()
                view = view[count:]
            self._state = "ready"
        except BaseException:
            self._state, self._buf = "closed", None
            raise

    def finish(self, before_commit=None):
        """After EOF and clean producer exit, require a synchronous source verdict.

        before_commit receives a copy of the observed facts. It must raise to
        veto, or return exactly None to authorize forwarding DONE once.
        """
        self._enter()
        try:
            _need(self._phase == "pending" and self._remaining == 0
                  and None not in self._digests, "truncated")
            n, stored = len(self._keys), self._stored
            _need(self._size == 44 + 8 * n + (4 + _CUBE) * stored, "length")
            for digest in self._digests:
                if digest:
                    self._packet.update(digest)
            facts = dict(keys=n, stored=stored, fills=n-stored, cubeBytes=_CUBE*stored,
                         listBytes=self._list_bytes, listSha256=self._list_sha,
                         packetSha256=self._packet.hexdigest(), wireBytes=self._size,
                         wireSha256=self._wire.hexdigest(), canonicalOrder=self._ordered,
                         ordinalSha256=self._ordinals.hexdigest())
            original = self._shape, self._target, self._keys
            _need(_selection(self._request) == original, "request changed")
            _need(callable(before_commit) and before_commit(facts.copy()) is None,
                  "commit refused")
            _need(self._state == "busy" and _selection(self._request) == original,
                  "commit invalidated")
            self._write(memoryview(self._trailer))
            return facts
        finally:
            self._state, self._buf = "closed", None
