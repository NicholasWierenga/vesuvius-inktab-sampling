# SPDX-License-Identifier: MIT
"""Extract one wholly contained absolute pixel box from a processed SK20.

The caller authenticates the parent, original grid and intended target.
No source geometry is recomputed. Every copied record keeps its exact bytes.
"""
from math import isnan
from struct import Struct


_HEADER = Struct("<4s15I")
_RAY = Struct("<6f")


def _axis(knots, start, count):
    """Return the minimal processed corner span for a parent pixel interval."""
    if (type(knots) is not int or type(start) is not int or type(count) is not int
            or not 2 <= knots <= 1048576 or not 1 <= count <= 1536
            or not 0 <= start <= 1 + 20*(knots-1) - count):
        raise ValueError("SK20 parent or target out of bounds")
    # The terminal parent pixel uses the final cell at fraction one.
    # Both ends of every addressed cell are required, even at zero weight.
    first = min(start // 20, knots - 2)
    last = min((start + count - 1) // 20, knots - 2)
    return first, last - first + 2


def _parse(grid):
    """Validate the entire immutable SK20 and return its ten geometry fields."""
    if type(grid) is not bytes or len(grid) < _HEADER.size:
        raise ValueError("expected complete SK20 bytes")
    (magic, version, step, sign, w, h, x, y, width, height,
     left, top, cols, rows, size, reserved) = _HEADER.unpack_from(grid)
    if (magic, version, step, sign, reserved) != (b"SK20", 1, 20, 1, 0):
        raise ValueError("invalid SK20 header")
    if (_axis(w, x, width) != (left, cols)
            or _axis(h, y, height) != (top, rows)):
        raise ValueError("noncanonical SK20 corner rectangle")
    if size != cols * rows * _RAY.size or len(grid) != _HEADER.size + size:
        raise ValueError("invalid SK20 length")

    # Processed holes have three NaN positions. A raw negative sentinel
    # cannot appear here. Inspect the words without rewriting NaN payloads
    # or the signs of zeros in the caller's original buffer.
    for px, py, pz, nx, ny, nz in _RAY.iter_unpack(memoryview(grid)[_HEADER.size:]):
        hole = isnan(px)
        if hole:
            if not (isnan(py) and isnan(pz)):
                raise ValueError("incomplete SK20 hole")
        elif not (0 < px <= 262144 and 0 < py <= 262144 and 0 < pz <= 262144):
            raise ValueError("invalid SK20 position")
        if not all(-1 <= n <= 1 or (hole and isnan(n)) for n in (nx, ny, nz)):
            raise ValueError("invalid SK20 normal")
    return w, h, x, y, width, height, left, top, cols, rows


def crop(grid: bytes, box: tuple[int, int, int, int]) -> bytes:
    """Return a registered SK20 subgrid for an absolute parent (x, y, width, height).

    The box may be a plain tuple or list. Its pixels must lie inside the
    supplied target even if the stored corner knots cover a larger region.
    """
    if type(box) not in (tuple, list) or len(box) != 4:
        raise ValueError("expected an absolute XYWH box")
    x, y, width, height = box
    if any(type(v) is not int for v in (x, y, width, height)):
        raise ValueError("expected integer pixel coordinates and dimensions")

    w, h, x0, y0, width0, height0, left0, top0, cols0, rows0 = _parse(grid)
    left, cols = _axis(w, x, width)
    top, rows = _axis(h, y, height)
    if not (x0 <= x <= x0 + width0 - width and y0 <= y <= y0 + height0 - height):
        raise ValueError("crop outside supplied pixel target")
    col, row = left - left0, top - top0
    if not (0 <= col <= cols0 - cols and 0 <= row <= rows0 - rows):
        raise ValueError("incomplete corner rectangle")

    stride = cols0 * _RAY.size
    span = cols * _RAY.size
    size = rows * span
    out = bytearray(_HEADER.size + size)
    _HEADER.pack_into(out, 0, b"SK20", 1, 20, 1, w, h, x, y, width, height,
                      left, top, cols, rows, size, 0)

    # Copy already processed XYZ and normals as bytes, preserving signed
    # zeros and NaN payloads. The absolute parent frame stays unchanged.
    start = _HEADER.size + row * stride + col * _RAY.size
    with memoryview(grid) as src, memoryview(out) as dst:
        for pos in range(_HEADER.size, len(out), span):
            dst[pos:pos+span] = src[start:start+span]
            start += stride
    return bytes(out)
