# SPDX-License-Identifier: MIT
"""Absolute parent pixels for a checked 2 x 2 ITD1 cover.

The caller binds the parent, source snapshot, sign, shift and accepted jobs.
Pass actual tile targets in TL TR BL BR order. Provenance and the equality
of all six pairs of overlaps must be checked separately before reading.
This module performs no I/O and never allocates an image-sized array.
"""
from itertools import combinations, product


IDS = ("TL", "TR", "BL", "BR")
_FIELDS = ("x", "y", "width", "height")
_MAX = 2**31 - 1
_TILE = 1536


def _need(ok, what):
    if not ok:
        raise ValueError("mosaic geometry: " + what)


def _parent(parent):
    """Allow a small pixel-only mock, a tiler parent or a full request parent."""
    _need(type(parent) is dict and all(type(v) is int for v in parent.values()),
          "parent integers")
    keys = set(parent)
    if keys == {"W", "H"}:
        full = parent["W"], parent["H"]
        mesh = None
    else:
        _need(keys in ({"w", "h"}, {"w", "h", "step", "W", "H"}), "parent schema")
        w, h, pitch = parent["w"], parent["h"], parent.get("step", 20)
        _need(2 <= w <= 1048576 and 2 <= h <= 1048576 and 1 <= pitch <= 64,
              "knot extent or pitch")
        full = 1 + (w-1)*pitch, 1 + (h-1)*pitch
        if "W" in keys:
            _need(full == (parent["W"], parent["H"]), "parent extent disagreement")
        mesh = w, h, pitch
    _need(all(1 <= n <= _MAX for n in full), "parent pixel extent")
    return full, mesh


def _bounds(rect, *, signed=False):
    _need(type(rect) is dict and rect.keys() == set(_FIELDS)
          and all(type(v) is int for v in rect.values()), "integer XYWH")
    x, y, w, h = (rect[k] for k in _FIELDS)
    minimum = -_MAX if signed else 0
    _need(minimum <= x <= _MAX and minimum <= y <= _MAX and
          1 <= w <= _MAX and 1 <= h <= _MAX, "rectangle")
    _need(signed or max(x+w, y+h) <= _MAX, "coordinate limit")
    return x, y, x+w, y+h


def _xywh(box):
    x, y, right, bottom = box
    _need(x < right and y < bottom, "empty rectangle")
    return dict(x=x, y=y, width=right-x, height=bottom-y)


def clip(parent, target):
    """Explicit geometric intersection only. No automatic clipping in check()."""
    (width, height), _ = _parent(parent)
    x, y, right, bottom = _bounds(target, signed=True)
    return _xywh((max(0, x), max(0, y), min(width, right), min(height, bottom)))


def _frame(parent, target, split):
    (width, height), _ = _parent(parent)
    x, y, right, bottom = outer = _bounds(target)
    _need(right <= width and bottom <= height, "cutout outside parent")
    _need(2 <= right-x <= 2*(_TILE-1) and 2 <= bottom-y <= 2*(_TILE-1),
          "cutout cannot have four native tiles")
    if split is None:
        split = (x+(right-x)//2, y+(bottom-y)//2)
    _need(type(split) in (list, tuple) and len(split) == 2
          and all(type(v) is int for v in split), "absolute split")
    sx, sy = split
    sizes = (sx-x, right-sx, sy-y, bottom-sy)
    _need(min(sizes) > 0 and max(sizes) < _TILE, "empty owner or oversized tile")
    return outer, sx, sy, min(sizes) >= 2


def layout(parent, target, *, split=None):
    """Return TL,TR,BL,BR with absolute XYWH target and owned rectangles.

    Each owner extends its read one pixel across each internal cut. The
    caller chooses the approved split. The default matches floor midpoint.
    """
    (x, y, right, bottom), sx, sy, _ = _frame(parent, target, split)
    cols, rows = (x, sx, right), (y, sy, bottom)
    records = []
    for i, label in enumerate(IDS):
        row, col = divmod(i, 2)
        a, b, c, d = cols[col], rows[row], cols[col+1], rows[row+1]
        extended = max(x, a-1), max(y, b-1), min(right, c+1), min(bottom, d+1)
        records.append(dict(id=label, row=row, col=col, target=_xywh(extended),
                            owned=_xywh((a, b, c, d))))
    return records


def _records(records):
    _need(type(records) in (tuple, list) and len(records) == 4, "four tiles")
    reads, owners = [], []
    for i, record in enumerate(records):
        row, col = divmod(i, 2)
        _need(type(record) is dict and record.get("id") == IDS[i], "tile order or label")
        for key, value in (("row", row), ("col", col)):
            if key in record:
                _need(type(record[key]) is int and record[key] == value, "tile cell")
        left, top, right, bottom = read = _bounds(record.get("target"))
        _need(2 <= right-left <= _TILE and 2 <= bottom-top <= _TILE, "native tile extent")
        # Remove the interior-facing copy, retaining the other seam site.
        owned = left+col, top+row, right-(1-col), bottom-(1-row)
        if "owned" in record:
            _need(_bounds(record["owned"]) == owned, "incorrect claimed owner")
        reads.append(read)
        owners.append(owned)
    return reads, owners


def _pairs(reads):
    result = []
    for i, j in combinations(range(4), 2):
        a, b = reads[i], reads[j]
        left, top = max(a[0], b[0]), max(a[1], b[1])
        right, bottom = min(a[2], b[2]), min(a[3], b[3])
        _need(left < right and top < bottom, "missing overlap")
        result.append([i, j, left, top, right, bottom])
    return result


def _members(boxes, x, y):
    return [i for i, (a, b, right, bottom) in enumerate(boxes)
            if a <= x < right and b <= y < bottom]


def _cuts(outer, boxes, axis, split):
    low, high = outer[axis], outer[axis+2]
    cuts = {low, high, split-1, split, split+1}
    for box in boxes:
        a, b = box[axis], box[axis+2]
        _need(low <= a < b <= high, "tile outside registered cutout")
        cuts.update((a, b))
    points = sorted(cuts)
    return tuple(zip(points, points[1:]))


def check(parent, target, records, *, split=None):
    """Check actual absolute targets against the independent registered cutout.

    Require id and target on each record. Check row, col, owned and a common
    parent when supplied. Additional fields such as provenance pins are left
    to the caller. Each pairs row gives [i,j,x0,y0,x1,y1] in global half-open
    coordinates. strictGrid means each tile has a nonempty exclusive region.
    """
    outer, sx, sy, strict_grid = _frame(parent, target, split)
    reads, owners = _records(records)
    if any("parent" in t for t in records):
        supplied = [_parent(t.get("parent")) for t in records]
        _need(all(p == supplied[0] for p in supplied), "mixed parents")
        full, mesh = _parent(parent)
        _need(full == supplied[0][0] and (mesh is None or mesh == supplied[0][1]),
              "wrong registered parent")

    # Every input and expected boundary is a cut. Membership is constant
    # inside each resulting cell, so one corner proves its entire extent.
    xs = _cuts(outer, reads+owners, 0, sx)
    ys = _cuts(outer, reads+owners, 1, sy)
    counts = {1: 0, 2: 0, 4: 0}
    for (x, right), (y, bottom) in product(xs, ys):
        columns = (0, 1) if sx-1 <= x <= sx else (int(x >= sx),)
        rows = (0, 1) if sy-1 <= y <= sy else (int(y >= sy),)
        wanted = [2*r+c for r in rows for c in columns]
        _need(_members(reads, x, y) == wanted, "gap, misplaced tile or wrong overlap")
        owner = 2*int(y >= sy) + int(x >= sx)
        _need(_members(owners, x, y) == [owner], "ownership gap or duplication")
        counts[len(wanted)] += (right-x)*(bottom-y)

    pairs = _pairs(reads)
    pair_sites = sum((r-x)*(b-y) for _, _, x, y, r, b in pairs)
    sites = target["width"]*target["height"]
    stored = sum((r-x)*(b-y) for x, y, r, b in reads)
    single, double, quad = counts[1], counts[2], counts[4]
    _need(quad == 4 and single+double+quad == sites
          and single+2*double+4*quad == stored and double+6*quad == pair_sites,
          "multiplicity")
    return dict(unionSites=sites, inputSites=stored, singleSites=single,
                doubleSites=double, quadSites=quad, duplicateSites=double+quad,
                extraCopies=stored-sites, pairSites=pair_sites, pairBytes=18*pair_sites,
                pairs=pairs, sites=sites, storedSites=stored, sharedSites=double+quad,
                extraSites=stored-sites, split=[sx, sy], strictGrid=strict_grid,
                center=dict(x=sx-1, y=sy-1, width=2, height=2),
                owned=[_xywh(box) for box in owners])


def intersections(records):
    """Six pair windows of an already checked cover, including both diagonals."""
    reads, _ = _records(records)
    return _pairs(reads)


def locate(records, x, y):
    """Resolve an absolute parent point on a checked cover to local tile XY."""
    _need(type(x) is int and type(y) is int, "integer parent point")
    reads, owners = _records(records)
    choices = _members(owners, x, y)
    _need(len(choices) == 1, "point outside cutout or ambiguous owner")
    i = choices[0]
    left, top, right, _ = reads[i]
    return dict(id=IDS[i], tile=i, x=x-left, y=y-top,
                index=(y-top)*(right-left) + x-left)
