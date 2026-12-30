"""Mandatory exact join check for four held, validated, stationary ITD1 decks.

Call verify([TL, TR, BL, BR]) before exposing any mosaic pixels. The caller
binds deck provenance and the requested outer target separately, and keeps
the same verified descriptors open. All coordinates below are global.
The checker holds only a constant number of spans of at most 1536 bytes.
"""
from itertools import combinations


_BINARY = bytes([0]) + bytes([1]) * 255


def _need(ok, reason):
    if not ok:
        raise ValueError("mosaic seam: " + reason)


def _box(d):
    x, y, w, h = d.x, d.y, d.width, d.height
    _need(all(type(k) is int for k in (x, y, w, h, d.sign, d.shift, d.supported))
          and 3 <= w <= 1536 and 3 <= h <= 1536
          and 0 <= x <= 2147483647 - w and 0 <= y <= 2147483647 - h
          and d.sign == 1 and d.shift == 0 and 0 <= d.supported <= w*h,
          "invalid registered tile")
    return x, y, x+w, y+h


def _compare(a, b, pair):
    i, j, left, top, right, bottom = pair
    n = right-left
    count = 0
    for y in range(top, bottom):
        combined = 0
        for section in range(18):
            p = a.span(section, left, y, n)
            q = b.span(section, left, y, n)
            _need(type(p) is bytes and type(q) is bytes and len(p) == len(q) == n,
                  "invalid or short span")
            if p != q:
                x = left + next(k for k in range(n) if p[k] != q[k])
                field = "support" if section == 0 else f"depth {section-9:+d}"
                raise ValueError(f"mosaic seam: tiles {i},{j} differ at ({x},{y}) {field}")
            if section == 0:
                mask = p
                count += p.count(1)
            else:
                combined |= int.from_bytes(p, "little")
        # The direct equality above checks every plane, even outside support.
        # This second condition also rejects equal but invalid mask bytes.
        _need(mask == combined.to_bytes(n, "little").translate(_BINARY),
              "support disagrees with depth union")
    return count


def verify(tiles):
    """Return coverage and support counts only after every check succeeds.

    pairs rows are [i,j,x0,y0,x1,y1] in half-open coordinates, with matching
    counts in pairSupported. A quadruple site adds one to duplicateSites,
    three to extraCopies, and six to pairSites. pairBytes counts one byte
    comparison per channel per pair site, with two input bytes read.
    """
    _need(type(tiles) in (tuple, list) and len(tiles) == 4, "four tiles required")
    tiles = tuple(tiles)
    for d in tiles:
        _need(d.confirm() is not False, "tile unavailable")
    boxes = [_box(d) for d in tiles]
    left, top, x1, y1 = boxes[0]
    x0, y0, right, bottom = boxes[3]
    _need(x1-x0 == y1-y0 == 2 and boxes[1] == (x0, top, right, y1)
          and boxes[2] == (left, y0, x1, bottom), "expected TL TR BL BR with two-pixel overlap")

    pairs, counts = [], []
    for i, j in combinations(range(4), 2):
        a, b = boxes[i], boxes[j]
        pair = [i, j, max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
        pairs.append(pair)
        counts.append(_compare(tiles[i], tiles[j], pair))

    width, height = right-left, bottom-top
    union = width * height
    single = sum((d.width-2)*(d.height-2) for d in tiles)
    double = 2*(width-2) + 2*(height-2)
    quad = 4
    stored = sum(d.width*d.height for d in tiles)
    compared = sum((r-l)*(b-t) for _, _, l, t, r, b in pairs)
    _need(single + double + quad == union and stored == single + 2*double + 4*quad
          and compared == double + 6*quad, "multiplicity accounting")

    # Each diagonal checks the common 2x2 area. A core site occurs in
    # three pair intersections touching any given tile, once on that tile.
    core = counts[2]
    _need(core == counts[3] and core <= quad, "central support")
    alone = 0
    for i, d in enumerate(tiles):
        shared = sum(c for p, c in zip(pairs, counts) if i in p[:2]) - 2*core
        exclusive = d.supported - shared
        _need(0 <= exclusive <= (d.width-2)*(d.height-2), "tile support accounting")
        alone += exclusive
    twice = sum(counts) - 6*core
    supported = alone + twice + core
    extra = twice + 3*core
    _need(0 <= twice <= double and supported + extra == sum(d.supported for d in tiles),
          "overlap support accounting")
    for d in tiles:
        _need(d.confirm() is not False, "tile changed")
    return dict(unionSites=union, inputSites=stored, singleSites=single,
                doubleSites=double, quadSites=quad, duplicateSites=double+quad,
                extraCopies=stored-union, pairSites=compared, pairBytes=18*compared,
                unionSupported=supported, duplicateSupported=twice+core,
                extraSupported=extra, pairs=pairs, pairSupported=counts)
