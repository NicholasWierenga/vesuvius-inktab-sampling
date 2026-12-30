# SPDX-License-Identifier: MIT
"""Conservative 64-cube declarations for a checked native SK20 crop."""
from itertools import product
from math import ceil, floor, isnan, prod
from struct import Struct


_HEADER = Struct("<4s15I")
_RAY = Struct("<6f")


def _axis(knots, start, size, first, packed):
    if not (2 <= knots <= 1048576 and 1 <= size <= 1536
            and start + size <= 20 * (knots - 1) + 1):
        raise ValueError("invalid SK20 parent or target")
    low = min(start // 20, knots - 2)
    high = min((start + size - 1) // 20, knots - 2)
    if first != low or packed != high - low + 2:
        raise ValueError("wrong SK20 corner rectangle")


def _grid(raw):
    if type(raw) is not bytes or not 64 <= len(raw) <= 64 + 24 * 79**2:
        raise ValueError("expected bounded immutable SK20 bytes")
    header = _HEADER.unpack_from(raw)
    if header[:4] != (b"SK20", 1, 20, 1) or header[15]:
        raise ValueError("invalid SK20 profile")
    w, h, x, y, width, height, left, top, cols, rows, size = header[4:15]
    _axis(w, x, width, left, cols)
    _axis(h, y, height, top, rows)
    if size != cols * rows * _RAY.size or len(raw) != _HEADER.size + size:
        raise ValueError("wrong SK20 length")
    nodes = []
    for ray in _RAY.iter_unpack(memoryview(raw)[_HEADER.size:]):
        xyz = ray[:3]
        hole = all(map(isnan, xyz))
        if not (hole or all(0 < p <= 262144 for p in xyz)):
            raise ValueError("invalid SK20 position")
        if not all(abs(n) <= 1 or (hole and isnan(n)) for n in ray[3:]):
            raise ValueError("invalid SK20 direction")
        nodes.append(None if hole else xyz)
    return cols, rows, nodes


def _span(points, axis, length):
    # Relative to the exact convex blend at the computed fractions, the
    # positive position fold costs at most gamma(7) in binary64 (two
    # complements, weight, product, three sums). Even subnormal binary32
    # knots have a vastly wider relative half-gap, so RN32 stays in the
    # knot hull. The absolute error for normals is <= gamma(7), so |N|<=1
    # after RN32. Monotone binary64 rounding then bounds P+d*N by P +/- 8.
    lower = floor(min(p[axis] for p in points) - 8.0)
    upper = ceil(max(p[axis] for p in points) + 8.0)
    # At an integer, floor and ceil coincide. Clip before block division.
    lo, hi = max(0, lower), min(length - 1, upper)
    return range(lo // 64, hi // 64 + 1) if lo <= hi else range(0)


def required(crop_grid: bytes, shape: tuple[int, int, int]) -> list[tuple[int, int, int]]:
    """Return sorted (bz, by, bx) declarations for a native (Z, Y, X) shape.

    One box covers all non-hole knots. Unused keys may be included. Each
    requested key needs a stored body or an independently confirmed fill.
    No complete cell or no volume intersection yields an empty list.
    """
    if (type(shape) is not tuple or len(shape) != 3
            or not all(type(n) is int and 1 <= n <= 262144 for n in shape)):
        raise ValueError("expected a valid ZYX shape")
    cols, rows, nodes = _grid(crop_grid)
    # Even a zero-weight hole invalidates a cell. Scan knots, never pixels.
    if not any(None not in (nodes[i], nodes[i+1], nodes[i+cols], nodes[i+cols+1])
               for y in range(rows - 1) for i in range(y*cols, (y+1)*cols - 1)):
        return []
    live = [p for p in nodes if p is not None]
    box = tuple(_span(live, i, n) for i, n in zip((2, 1, 0), shape))
    if not all(box):
        return []
    if prod(map(len, box)) > 6144:
        raise ValueError("crop exceeds native block limit")
    return list(product(*box))
