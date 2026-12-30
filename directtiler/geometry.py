# SPDX-License-Identifier: MIT
"""Four separate step-20 inspection rectangles on one registered pixel grid."""

_TILE_SIDE = 1536
_STEP = 20
_MAX_KNOTS = 1_048_576


def _knots(extent):
    if not 1 + _STEP <= extent <= 1 + _STEP * (_MAX_KNOTS - 1) or (extent - 1) % _STEP:
        raise ValueError("expected a step-20 parent pixel extent")
    return 1 + (extent - 1) // _STEP


def _halves(start, size, extent):
    # Each half keeps at least one exclusive pixel plus the two shared ones.
    if not 4 <= size <= 2 * _TILE_SIDE - 2 or not 0 <= start <= extent - size:
        raise ValueError("expected an in-bounds interval of 4 to 3070 pixels")
    cut = start + size // 2
    # Half-open intersection [cut - 1, cut + 1) in parent coordinates.
    return (start, cut + 1 - start), (cut - 1, start + size - cut + 1)


def split4(x, y, width, height, parent_width, parent_height):
    """Return absolute (x, y, width, height) tuples in NW, NE, SW, SE order.

    Supply full parent pixel extents, each 1 + 20 * (knot count - 1).
    All four jobs retain the same parent. The two shared columns and two
    shared rows include a central 2 by 2 square present in all four jobs.
    The full request can exceed the 2048-pixel desktop job limit.
    """
    if any(type(v) is not int for v in (x, y, width, height, parent_width, parent_height)):
        raise ValueError("expected integer coordinates and pixel dimensions")
    if 12 * _knots(parent_width) * _knots(parent_height) > (96 << 20):
        raise ValueError("parent XYZ grid exceeds 96 MiB")
    cols = _halves(x, width, parent_width)
    rows = _halves(y, height, parent_height)
    return tuple((left, top, w, h) for top, h in rows for left, w in cols)
