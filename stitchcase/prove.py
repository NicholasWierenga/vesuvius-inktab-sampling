# SPDX-License-Identifier: MIT
"""Read-only proof for the four generated direct ITD1 rectangles.

This is a fixed analytical oracle. It does not load a renderer, mesh, CT,
generator, job description or precomputed answer. The inputs must be four
completed, stationary deck files in NW, NE, SW, SE order. A match establishes
content on this fixture only, without attesting how files were produced.
"""

from functools import lru_cache
from hashlib import sha256
from itertools import combinations
import json
import os
from pathlib import Path
import stat
from struct import Struct
import sys
from zlib import crc32


TARGET = (13, 11, 147, 107)
ROIS = ((13, 11, 74, 54), (85, 11, 75, 54),
        (13, 63, 74, 55), (85, 63, 75, 55))
_NAMES = ("nw", "ne", "sw", "se")
_HEADER = Struct("<4sIIIIbbBBII")
_BLANK = bytes(18)
# Tile area minus the invalid knot footprint and the separate black stripe.
_LIVE = (3105, 3675, 3391, 3870)


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _hole(u, v):
    # The cell with top-left node (floor(u/20), floor(v/20)) reads all
    # four corners, even at a zero interpolation weight. Node (4,3) is absent.
    return u // 20 in (3, 4) and v // 20 in (2, 3)


@lru_cache(maxsize=241)
def _profile(phase):
    # At X=60.5+d, d=-8..8, the 17 pairs have 18 integer endpoints.
    # The X term changes its step at X=56 and X=63 in this interval.
    line = [1 + (phase + 7*x + 21 + 3*(x >= 56) + 3*(x >= 63)) % 241
            for x in range(52, 70)]
    values = bytes((a + b + 1) // 2 for a, b in zip(line, line[1:]))
    return bytes([int(any(values))]) + values


def site(u, v):
    """Mask then signed depths -8 through +8 at a parent-grid coordinate."""
    _require(type(u) is int and type(v) is int and 13 <= u < 160 and 11 <= v < 118,
             "outside the registered parent rectangle")
    if _hole(u, v) or 22 <= u <= 25:
        return _BLANK
    # Increasing U and V follow +Y and +Z, so the signed normal is +X.
    # The interpolated integer Y,Z and half-integer X survive float32 exactly.
    y, z = u + 10, v + 8
    return _profile((11*y + 5*(y // 13) + 13*z + z // 9) % 241)


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _identity(path):
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino
             and not getattr(info, "st_file_attributes", 0) & 0x400
             and path.resolve(strict=True) == path, "expected a single-link regular deck")
    return _stamp(info)


def _open_deck(path, stamp, i):
    x, y, w, h = ROIS[i]
    name = _NAMES[i]
    length = 32 + 18 * w * h
    _require(stamp[3] == length, f"{name} length")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as stream:
        descriptor = os.fstat(stream.fileno())
        # Compare ctime only within each API, not across Windows path/fd calls.
        _require(stat.S_ISREG(descriptor.st_mode) and _stamp(descriptor)[:-1] == stamp[:-1],
                 f"{name} changed before open")
        raw = stream.read(length + 1)
        _require(len(raw) == length and _stamp(os.fstat(stream.fileno())) == _stamp(descriptor),
                 f"{name} changed while reading")
    header = _HEADER.unpack_from(raw)
    _require(header[:-2] == (b"ITD1", w, h, x, y, 1, 0, 17, 0), f"{name} orientation or extent")
    body = raw[32:]
    _require(crc32(body, crc32(raw[:28])) == header[-1], f"{name} CRC")
    _require(header[-2] == body[:w*h].count(1), f"{name} stated support count")
    return body, dict(name=name, rect=list(ROIS[i]), bytes=length,
                      sha256=sha256(raw).hexdigest(), supported=header[-2])


def _point(bodies, i, u, v):
    x, y, w, h = ROIS[i]
    return bodies[i][(v-y)*w + u-x::w*h]


def _difference(kind, u, v, a, b):
    _require(len(a) == len(b) == 18, f"{kind} incomplete site")
    for k, (left, right) in enumerate(zip(a, b)):
        if left != right:
            plane = "mask" if k == 0 else f"offset {k-9:+d}"
            raise ValueError(f"{kind} mismatch at ({u},{v}), {plane}")


def _seams(bodies):
    # Check all six intersections from actual bytes before consulting the
    # oracle. A synchronized edit escapes this test but fails the field pass.
    touched = {}
    for a, b in combinations(range(4), 2):
        x, y, w, h = ROIS[a]
        l, t, r, s = ROIS[b]
        for v in range(max(y, t), min(y+h, t+s)):
            for u in range(max(x, l), min(x+w, l+r)):
                first, second = _point(bodies, a, u, v), _point(bodies, b, u, v)
                if first != second:
                    _difference(f"seam {_NAMES[a]}/{_NAMES[b]}", u, v, first, second)
                touched[u, v] = touched.get((u, v), 0) + 1
    # Single overlaps have one pair. Four replicas have six pairs.
    corners = {p for p, n in touched.items() if n == 6}
    _require(corners == {(85, 63), (85, 64), (86, 63), (86, 64)}
             and len(touched) == 504 and sum(touched.values()) == 524,
             "incorrect seam multiplicity")
    return touched


def _landmarks(bodies):
    # Hand-derived asymmetric probes. At (13,11) the central neighbor
    # pair is 229 and 236, hence the upward half tie gives 233.
    p = _point(bodies, 0, 13, 11)
    _require((p[1], p[9], p[17]) == (174, 233, 51), "signed X order")
    _require(_point(bodies, 0, 14, 11)[9] == 123
             and _point(bodies, 0, 13, 12)[9] == 5, "parent axes exchanged")


def _check_field(bodies, reports, shared):
    for i, (x, y, w, h) in enumerate(ROIS):
        for v in range(y, y + h):
            for u in range(x, x + w):
                point = _point(bodies, i, u, v)
                expected = site(u, v)
                if point != expected:
                    _difference(f"oracle {_NAMES[i]}", u, v, point, expected)
        _require(reports[i]["supported"] == _LIVE[i], f"{_NAMES[i]} support footprint")
    _landmarks(bodies)

    # A unique coverage count, independent of the four rectangles' duplicate
    # masks. The hole and the valid all-zero CT columns are disjoint.
    area = 147 * 107
    holes = 40 * 40
    dark = 4 * 107
    support = area - holes - dark
    shared_live = sum(site(u, v)[0] for u, v in shared)
    # All four four-way positions fall in the absent-knot footprint.
    _require(shared_live == 340 and sum(_LIVE) == support + shared_live,
             "unexpected seam support accounting")
    return dict(matched=True, sites=area, samples=17 * area, supported=support,
                holes=holes, validZero=dark, storedSites=sum(w*h for _, _, w, h in ROIS),
                sharedSites=len(shared), sharedSupported=shared_live, cornerSites=4,
                pairwiseSites=sum(shared.values()), tiles=reports)


def check(paths):
    """Validate four ordered files and return metadata only. Reject on any disagreement."""
    paths = tuple(Path(p).absolute() for p in paths)
    _require(len(paths) == 4, "expected NW NE SW SE decks")
    try:
        stamps = tuple(_identity(path) for path in paths)
        _require(len({stamp[:2] for stamp in stamps}) == 4, "repeated deck identity")
        bodies, reports = zip(*(_open_deck(p, stamps[i], i) for i, p in enumerate(paths)))
        result = _check_field(bodies, list(reports), _seams(bodies))
        _require(stamps == tuple(_identity(p) for p in paths), "deck changed during proof")
        return result
    except (OSError, RuntimeError) as exc:
        raise ValueError("unreadable or unstable deck") from exc


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("Usage: prove.py NW.itd NE.itd SW.itd SE.itd")
    try:
        report = check(sys.argv[1:])
    except ValueError as error:
        sys.exit(f"Withhold the four-deck result: {error}")
    print(json.dumps(report, allow_nan=False, separators=(",", ":"), sort_keys=True))
