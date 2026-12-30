# SPDX-License-Identifier: MIT
"""Reconstruct checked SK20 sample positions in level-zero XYZ index space."""
from hashlib import sha256
from itertools import product
from math import ceil, isnan
from re import fullmatch
from struct import Struct


_CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
_HEADER = Struct("<4s15I")
_RAY = Struct("<6f")


def _require(ok, why):
    if not ok:
        raise ValueError("point geometry: " + why)


def _integers(obj, fields):
    names = fields.split()
    _require(type(obj) is dict and obj.keys() == set(names)
             and all(type(v) is int for v in obj.values()), "integer fields")
    return tuple(obj[key] for key in names)


def _axis(n, start, length):
    _require(2 <= n <= 1048576 and 1 <= length <= 1536
             and 0 <= start <= 20*(n-1) + 1 - length, "outside parent")
    # Divide absolute parent coordinates first. At the very last pixel the
    # preceding cell has fraction 1, including for a one-pixel crop.
    first = min(n-2, start//20)
    table = []
    for pixel in range(start, start + length):
        u = pixel / 20.0
        cell = min(n-2, int(u))
        table.append((cell-first, u-cell))
    return first, table[-1][0]+2, table


def _knots(grid, w, h, target):
    x, y, width, height = target
    left, cols, xs = _axis(w, x, width)
    top, rows, ys = _axis(h, y, height)
    size = cols * rows * _RAY.size
    header = _HEADER.pack(b"SK20", 1, 20, 1, w, h, x, y, width, height,
                          left, top, cols, rows, size, 0)
    _require(len(grid) == _HEADER.size + size and grid[:_HEADER.size] == header,
             "grid registration")
    nodes = []
    for node in _RAY.iter_unpack(memoryview(grid)[_HEADER.size:]):
        hole = all(map(isnan, node[:3]))
        _require(hole or all(0 < p <= 262144 for p in node[:3]), "invalid position")
        _require(all(abs(n) <= 1 or (hole and isnan(n)) for n in node[3:]), "invalid direction")
        nodes.append(None if hole else node)
    return nodes, cols, xs, ys


def _projected(nodes, cols, xs, ys, wanted, active, expected):
    # Hash all little-endian Float32 sextets first, then all validity bytes.
    # Invalid sites have six +0 components even when a hole stores NaNs.
    digest = sha256()
    width = len(xs)
    flags = bytearray(width * len(ys))
    found = {}
    for dy, (j, fy) in enumerate(ys):
        row = bytearray(width * _RAY.size)
        for dx, (i, fx) in enumerate(xs):
            a = j*cols + i
            b = a + cols
            tl, tr, bl, br = nodes[a], nodes[a+1], nodes[b], nodes[b+1]
            if tl is None or tr is None or bl is None or br is None:
                continue  # All four corners matter, including zero weights.
            wa, wb = (1-fx)*(1-fy), fx*(1-fy)
            wc, wd = (1-fx)*fy, fx*fy
            # Preserve the binary64 left fold. sum() can compensate or lose -0.
            values = [tl[c]*wa + tr[c]*wb + bl[c]*wc + br[c]*wd for c in range(6)]
            offset = dx * _RAY.size
            _RAY.pack_into(row, offset, *values)
            index = dy*width + dx
            flags[index] = 1
            if index in wanted:
                found[index] = _RAY.unpack_from(row, offset)
        digest.update(row)
    digest.update(flags)
    _require(flags.count(1) == active and digest.hexdigest() == expected, "ray identity")
    return found


def _blocks(q, shape, active):
    keys, masks = q.get("keys"), q.get("depthMask")
    _require(type(keys) is list and type(masks) is list
             and len(keys) == len(masks) <= min(6144, 8*active), "key table")
    previous = ()
    lookup = {}
    for key, mask in zip(keys, masks):
        _require(type(key) is list and len(key) == 3
                 and all(type(i) is int and 0 <= 64*i < n for i, n in zip(key, shape))
                 and type(mask) is int and 0 < mask < 1 << 17, "key or mask")
        address = tuple(key)
        _require(previous < address, "key order")
        lookup[address] = mask
        previous = address
    return lookup


def _point(ray, u, v, d, shape, lookup):
    _require(ray is not None, "surface hole")
    x, y, z, nx, ny, nz = ray
    _require(nx != 0 or ny != 0 or nz != 0, "zero step")
    # The stored step already has the selected sign. No renormalization or
    # second Float32 rounding after this displacement in voxel-index space.
    zyx = (z + d*nz, y + d*ny, x + d*nx)
    axes = []
    for t, length in zip(zyx, shape):
        _require(0 <= t <= length - 1, "outside scan centres")
        # Floor and ceil coincide on an integer. Keep each block once.
        low, high = int(t)//64, ceil(t)//64
        axes.append((low,) if low == high else (low, high))
    count = 0
    for address in product(*axes):
        _require(lookup.get(address, 0) & (1 << (8+d)), "missing donor at depth")
        count += 1
    return (*zyx, u, v, d, nx, ny, nz, count)


def project(request, grid_bytes, picks, *, grid_sha256):
    """Use proof.bind's authenticated request and the same immutable SK20 bytes.

    Return (Z, Y, X, parentX, parentY, depth, Nx, Ny, Nz, distinctBlocks)
    in selection order. This checks point geometry and donor membership only.
    It establishes neither intensity nor support at the selected location.
    """
    q = request
    # The raw halo commitment belongs to the receipt check. Processed SK20
    # knots alone cannot reconstruct the original full XYZ neighborhood.
    _require(type(q) is dict and q.get("format") == "ITD1-request-1"
             and q.get("coreSha256") == _CORE
             and all(type(q.get(k)) is int and q[k] == expected
                     for k, expected in (("block", 64), ("depth", 17), ("sign", 1), ("shift", 0)))
             and all(type(q.get(k)) is str and fullmatch("[a-f0-9]{64}", q[k])
                     for k in ("knotSha256", "raysSha256")), "request")
    _require(type(grid_bytes) is bytes and 64 <= len(grid_bytes) <= 64 + 24*79**2
             and type(grid_sha256) is str and sha256(grid_bytes).hexdigest() == grid_sha256,
             "grid digest")
    shape = q.get("shape")
    _require(type(shape) is list and len(shape) == 3
             and all(type(n) is int and 1 <= n <= 262144 for n in shape), "shape")
    w, h, W, H, step = _integers(q.get("parent"), "w h W H step")
    _require(step == 20 and W == 1+20*(w-1) and H == 1+20*(h-1)
             and 12*w*h <= 96 << 20, "parent grid")
    target = _integers(q.get("target"), "x y width height")
    x, y, width, height = target
    geometry = _knots(grid_bytes, w, h, target)
    active = q.get("geometry")
    _require(type(active) is int and 0 <= active <= width*height, "valid site count")
    lookup = _blocks(q, shape, active)
    _require(type(picks) in (list, tuple) and 1 <= len(picks) <= 4096, "selection count")
    selected = []
    for pick in picks:
        _require(type(pick) in (list, tuple) and len(pick) == 3
                 and all(type(t) is int for t in pick), "integer selection")
        u, v, d = pick
        _require(x <= u < x+width and y <= v < y+height and -8 <= d <= 8, "pick bounds")
        selected.append(((v-y)*width + (u-x), u, v, d))
    rays = _projected(*geometry, {p[0] for p in selected}, active, q["raysSha256"])
    return [_point(rays.get(site), u, v, d, shape, lookup) for site, u, v, d in selected]
