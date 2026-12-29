# SPDX-License-Identifier: MIT
"""Validate already prepared ZYX donor cubes without changing their contents."""


def _zero(body, start, stop):
    if body.count(0, start, stop) != stop - start:
        raise ValueError("nonzero byte outside physical shape")


def check_body(shape, key, body):
    """Return the original object. Only a verified index fill may supply None."""
    if (type(shape) is not tuple or type(key) is not tuple or
            len(shape) != 3 or len(key) != 3 or any(
                type(n) is not int or not 1 <= n <= 262144 or
                type(i) is not int or not 0 <= i <= (n - 1) // 64
                for n, i in zip(shape, key))):
        raise ValueError("invalid ZYX shape or key")
    if body is None:
        return None
    if type(body) is not bytes or len(body) != 64**3:
        raise ValueError("expected immutable 64-cube")

    # The exterior is a disjoint union of planes, rows and row suffixes.
    # count uses byte offsets directly. Full cubes incur no payload scan.
    z, y, x = (min(64, n - 64*i) for n, i in zip(shape, key))
    if z < 64:
        _zero(body, z * 4096, 64**3)
    if y < 64:
        for plane in range(0, z * 4096, 4096):
            _zero(body, plane + y * 64, plane + 4096)
    if x < 64:
        for plane in range(0, z * 4096, 4096):
            for row in range(plane, plane + y * 64, 64):
                _zero(body, row + x, row + 64)
    return body


def check_edges():
    """Generated in-memory controls. Raise on failure even under python -O."""
    shape, key = (66, 131, 197), (1, 2, 3)  # exactly 2 planes, 3 rows, 5 bytes
    zero = bytes(64**3)

    def accept(s, k, value):
        if check_body(s, k, value) is not value:
            raise AssertionError("changed body or storage class")

    def refuse(s, k, value):
        try:
            check_body(s, k, value)
        except ValueError:
            return
        raise AssertionError("accepted invalid cube")

    accept(shape, key, None)
    accept(shape, key, zero)
    accept((262144,) * 3, (4095,) * 3, b"\xff" * len(zero))
    edge = bytearray(zero)
    edge[0] = edge[4096 + 128 + 4] = 255
    accept(shape, key, bytes(edge))
    for offset in (5, 4096 + 128 + 63, 192, 8191, 8192, len(edge) - 1):
        edge[offset] = 1
        refuse(shape, key, bytes(edge))
        edge[offset] = 0

    for invalid in (False, b"", edge, memoryview(zero), zero[:-1], zero + b"\x00"):
        refuse(shape, key, invalid)
    for invalid in ((True, 2, 3), (1, 2, 4), (1, -1, 3), (1, 2), list(key)):
        refuse(shape, invalid, None)
    for invalid in ((True, 131, 197), (0, 131, 197), (262145, 131, 197), list(shape)):
        refuse(invalid, (0, 0, 0), zero)