# SPDX-License-Identifier: MIT
"""Generated, axis-permuted TIFXYZ chart for the four direct-stream jobs.

Chart columns point along scan +Y and rows along scan +Z. A single missing
knot crosses both joins. The separate intensity gap belongs to volume.py.
Nothing is opened or created on import.
"""

from hashlib import sha256
from math import nan
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from struct import pack_into


SHAPE = (192, 256, 128)  # scan Z,Y,X
COLS, ROWS, STEP = 10, 8, 20
PARENT_KNOTS = {"w": COLS, "h": ROWS}
PARENT = dict(PARENT_KNOTS, W=181, H=141, step=STEP)
TARGET = (13, 11, 147, 107)
ROIS = ((13, 11, 74, 54), (85, 11, 75, 54),
        (13, 63, 74, 55), (85, 63, 75, 55))
HOLE = (4, 3)
NORMAL = (1, 0, 0)
SIGN, SHIFT = 1, 0
DEPTHS = range(-8, 9)


def _index(value, extent):
    if type(value) is not int or not 0 <= value < extent:
        raise ValueError("Coordinate outside the generated grid")


def position(c, r):
    """Raw knot in XYZ order. The hole has no positional or directional sample."""
    _index(c, COLS)
    _index(r, ROWS)
    if (c, r) == HOLE:
        return nan, nan, nan
    return 60.5, 10 + STEP*c, 8 + STEP*r


def valid(u, v):
    """Geometric admission at an absolute parent site, before sampling CT."""
    _index(u, PARENT["W"])
    _index(v, PARENT["H"])
    # All four knots participate, including corners with zero coefficient.
    # The four incident cells cover [60,100) x [40,80) even on knot lines.
    c = min(u // STEP, COLS - 2)
    r = min(v // STEP, ROWS - 2)
    hc, hr = HOLE
    return not (c <= hc <= c+1 and r <= hr <= r+1)


def sample(u, v, depth, voxel):
    """Return a generated intensity at signed depth -8..8 using voxel(z,y,x)."""
    if type(depth) is not int or depth not in DEPTHS:
        raise ValueError("Expected a signed layer offset from -8 through 8")
    if not valid(u, v):
        return 0
    # All live knots lie in the same plane. Its oriented normal is +X.
    # Y and Z are integral, X is a half voxel. Plane +3 straddles X=64.
    z, y, x = 8 + v, 10 + u, 60 + depth
    a, b = voxel(z, y, x), voxel(z, y, x+1)
    return (int(a) + int(b) + 1) // 2


def _plane(axis):
    """Classic little-endian TIFF. Store a canonical quiet NaN in all three planes."""
    fields = {
        256: (4, COLS), 257: (4, ROWS), 258: (3, 32),
        259: (3, 1), 262: (3, 1), 273: (4, 160),
        274: (3, 1), 277: (3, 1), 278: (4, ROWS),
        279: (4, 4*COLS*ROWS), 284: (3, 1), 339: (3, 3),
    }
    blob = bytearray(160 + 4*COLS*ROWS)
    pack_into("<2sHIH", blob, 0, b"II", 42, 8, len(fields))
    for index, (tag, (kind, value)) in enumerate(sorted(fields.items())):
        pack_into("<HHII", blob, 10 + index*12, tag, kind, 1, value)
    for r in range(ROWS):
        for c in range(COLS):
            at = 160 + 4*(r*COLS + c)
            if (c, r) == HOLE:
                pack_into("<I", blob, at, 0x7FC00000)
            else:
                pack_into("<f", blob, at, position(c, r)[axis])
    return bytes(blob)


def _files():
    result = {"meta.json": b'{"name":"axis-turn","scale":[0.05,0.05]}\n'}
    for k, axis in enumerate("xyz"):
        result[axis + ".tif"] = _plane(k)
    return result


def _root(path):
    mesh = Path(path)
    if (not mesh.is_absolute() or not mesh.name or ".." in mesh.parts
            or mesh.as_posix().startswith("//") or not mesh.parent.is_dir()
            or mesh.parent.resolve(strict=True) != mesh.parent):
        raise ValueError("Use a direct absolute path below an existing local directory")
    return mesh


def validate_mesh(path):
    """Reconstruct the four expected leaves and check a stationary private directory."""
    mesh = _root(path)
    info = mesh.lstat()
    if not S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Expected an ordinary mesh directory")
    expected = _files()
    if {p.name for p in mesh.iterdir()} != expected.keys():
        raise ValueError("Expected only meta.json, x.tif, y.tif and z.tif")
    hashes = {}
    for name, body in expected.items():
        leaf = mesh / name
        st = leaf.lstat()
        if (not S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400
                or st.st_nlink != 1 or st.st_size != len(body) or leaf.read_bytes() != body):
            raise ValueError("Generated mesh identity mismatch for " + name)
        hashes[name] = sha256(body).hexdigest()
    return dict(meshPath=str(mesh), meshSha256=hashes, step=STEP, sign=SIGN, shift=SHIFT)


def write_mesh(path):
    """Create a new four-file mesh and return its direct job registration fields."""
    mesh = _root(path)
    mesh.mkdir(mode=0o700)
    for name, body in _files().items():
        with (mesh / name).open("xb") as stream:
            if stream.write(body) != len(body):
                raise OSError("Incomplete mesh write")
    return validate_mesh(mesh)
