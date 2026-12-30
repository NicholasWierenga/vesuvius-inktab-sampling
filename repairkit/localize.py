# SPDX-License-Identifier: MIT
"""Localize edits in two stationary, identically registered processed SK20 grids.

Scope: pitch 20, positive sign. The caller binds the volume, registration,
unchanged sampling setup and prior artifact independently. No input is opened.
"""

__all__ = ["boxes"]


def boxes(old: bytes, new: bytes) -> list[tuple[int, int, int, int]]:
    """Return disjoint absolute (x, y, width, height) refresh regions in row order.

    Compare all position and direction bits. Conservative bounds can cover
    unchanged sites. Raise ValueError for malformed or inconsistent grids.
    An unchanged valid pair yields an empty list.
    """
    header = _parse(old)
    if _parse(new) != header:
        raise ValueError("SK20 registrations differ")
    return _cover(_cells(old, new, header), header)


def _parse(grid: bytes) -> tuple[int, ...]:
    """Validate a processed SK20 crop and return its 15 little-endian words."""
    from math import isnan
    from struct import iter_unpack, unpack_from

    if type(grid) is not bytes or len(grid) < 64 or grid[:4] != b"SK20":
        raise ValueError("expected SK20 bytes")
    words = unpack_from("<15I", grid, 4)
    if words[:3] != (1, 20, 1) or words[-1] != 0:
        raise ValueError("unsupported SK20 profile")
    w, h, x, y, width, height, left, top, cols, rows, payload = words[3:14]
    for n, start, length, origin, span in ((w, x, width, left, cols),
                                           (h, y, height, top, rows)):
        if not (2 <= n <= 1048576 and 1 <= length <= 1536
                and start + length <= 20 * (n - 1) + 1):
            raise ValueError("invalid SK20 extent")
        # The far endpoint still uses both knots of the final cell.
        first = min(n - 2, start // 20)
        stop = min(n, (start + length - 1) // 20 + 2)
        if origin != first or span != stop - first:
            raise ValueError("inconsistent SK20 corner coverage")
    if payload != 24 * cols * rows or len(grid) != 64 + payload:
        raise ValueError("inconsistent SK20 length")

    for knot in iter_unpack("<6f", memoryview(grid)[64:]):
        xyz = knot[:3]
        hole = all(map(isnan, xyz))
        if not hole and not all(0 < p <= 262144 for p in xyz):
            raise ValueError("invalid SK20 position")
        if not all(-1 <= a <= 1 or (hole and isnan(a)) for a in knot[3:]):
            raise ValueError("invalid SK20 direction")
    return words


def _cells(old, new, header):
    """Return absolute lower cell corners for two parsed SK20 blobs with equal headers."""
    left, top, cols, rows = header[9:13]
    changed = set()
    for k in range(cols * rows):
        pos = 64 + 24 * k
        # Compare all six words, including signed zeros and distinct NaN payloads.
        if old[pos:pos + 24] == new[pos:pos + 24]:
            continue
        row, col = divmod(k, cols)
        # The minimal grid spans occupied cells plus their far knots. At the last
        # parent pixel the preceding cell owns the site. Even zero-weight knots
        # can change its validity, so include every incident cell in that span.
        for y in range(max(0, row - 1), min(rows - 1, row + 1)):
            for x in range(max(0, col - 1), min(cols - 1, col + 1)):
                changed.add((left + x, top + y))
    return changed


def _cover(cells, header):
    """Enclose four-connected components and close overlaps in cell space."""
    w, h, x, y, width, height = header[3:9]

    def area(box):
        a, b, c, d = box
        for j in range(b, d+1):
            for i in range(a, c+1):
                yield i, j

    todo = cells.copy()
    owner, boxes = {}, set()
    for seed in sorted(cells):
        if seed not in todo:
            continue
        todo.remove(seed)
        stack = [seed]
        a, b = c, d = seed
        while stack:
            i, j = stack.pop()
            a, b, c, d = min(a, i), min(b, j), max(c, i), max(d, j)
            for p in ((i-1, j), (i+1, j), (i, j-1), (i, j+1)):
                if p in todo:
                    todo.remove(p)
                    stack.append(p)

        # Index occupied cells, avoiding all-pairs work on isolated components.
        # Expansion may expose another overlap. Merely abutting edges stay apart.
        while True:
            box = a, b, c, d
            for p in area(box):
                other = owner.get(p)
                if other in boxes:
                    boxes.remove(other)
                    u, v, s, t = other
                    a, b, c, d = min(a, u), min(b, v), max(c, s), max(d, t)
            if box == (a, b, c, d):
                break
        boxes.add(box)
        for p in area(box):
            owner[p] = box

    result = []
    for a, b, c, d in boxes:
        x0, y0 = max(x, 20*a), max(y, 20*b)
        # Only the last cell owns its upper knot as a pixel.
        x1 = min(x+width, 20*(c+1) + int(c == w-2))
        y1 = min(y+height, 20*(d+1) + int(d == h-2))
        result.append((x0, y0, x1-x0, y1-y0))
    return sorted(result, key=lambda r: (r[1], r[0]))
