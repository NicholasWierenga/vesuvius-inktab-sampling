# SPDX-License-Identifier: MIT
"""Build synthetic ITD1 reference bytes for the small direct stitch case.

The chart and volume are the two original generator modules passed by the
caller. This writes no application records and certifies no renderer run.
The caller keeps the private destination stationary through readback.
"""

from hashlib import sha256
from pathlib import Path
import os
import stat
from struct import Struct
from zlib import crc32


NAMES = ("nw", "ne", "sw", "se")
TARGET = (13, 11, 147, 107)
ROIS = ((13, 11, 74, 54), (85, 11, 75, 54),
        (13, 63, 74, 55), (85, 63, 75, 55))
_SHAPE = (192, 256, 128)
_PREFIX = Struct("<4s4IbbBBI")
_WORD = Struct("<I")
_OFFSETS = range(-8, 9)
_FILES = tuple(name + ".itd" for name in NAMES)


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _sources(chart, volume):
    _require(chart.TARGET == TARGET and chart.ROIS == ROIS and
             chart.SHAPE == volume.SHAPE == _SHAPE,
             "wrong chart or volume geometry")
    _require(callable(chart.valid) and callable(chart.sample) and callable(volume.voxel),
             "expected generated chart and scalar voxel source")


def _profile(x, y, chart, voxel):
    # Every interpolation cell checks all four knots, even on a cell edge.
    # The NaN at column 4, row 3 invalidates the four touching cells.
    present = chart.valid(x, y)
    _require(present is (not (60 <= x < 100 and 40 <= y < 80)),
             "unexpected knot-hole propagation")
    if not present:
        return bytes(18)

    result = bytearray(18)
    for plane, offset in enumerate(_OFFSETS, 1):
        # On this plane only the X coordinate is fractional. The chart's
        # direct sampler rounds the two equal weights halfway upward.
        value = chart.sample(x, y, offset, voxel)
        _require(type(value) is int and 0 <= value <= 255, "invalid sample byte")
        result[plane] = value
    # A valid ray can also have no signal, including the generated zero slab.
    result[0] = int(any(result))
    return bytes(result)


def site(x, y, chart, volume):
    """One mask byte and 17 offset bytes for an absolute parent pixel."""
    _sources(chart, volume)
    left, top, width, height = TARGET
    _require(type(x) is int and type(y) is int and left <= x < left + width
             and top <= y < top + height, "site outside the reference target")
    return _profile(x, y, chart, volume.voxel)


def reference_deck(index, chart, volume):
    """Encode one NW, NE, SW or SE deck, selected by a zero-based integer."""
    _require(type(index) is int and 0 <= index < 4, "invalid tile number")
    _sources(chart, volume)
    x, y, w, h = ROIS[index]
    n = w * h
    payload = bytearray(18 * n)
    for row in range(h):
        for col in range(w):
            profile = _profile(x + col, y + row, chart, volume.voxel)
            # Write a strided column of the [section, flattened YX] matrix.
            payload[row * w + col::n] = profile
    count = payload[:n].count(1)
    prefix = _PREFIX.pack(b"ITD1", w, h, x, y, 1, 0, 17, 0, count)
    checksum = crc32(payload, crc32(prefix))
    return prefix + _WORD.pack(checksum) + bytes(payload)


def _root(root, *, new):
    folder = Path(root)
    _require(folder.is_absolute() and folder.name and ".." not in folder.parts
             and not folder.as_posix().startswith("//"), "expected a direct local path")
    if os.name == "nt":
        _require(all(not p.endswith((" ", ".")) and ":" not in p
                     and not Path(p).is_reserved() for p in folder.parts[1:]),
                 "invalid Windows directory")
    for path in reversed(folder.parents):
        _directory(path)
    if new:
        folder.mkdir(mode=0o700)
    _directory(folder)
    return folder


def _directory(path):
    info = path.lstat()
    _require(stat.S_ISDIR(info.st_mode)
             and not getattr(info, "st_file_attributes", 0) & 0x400
             and path.resolve(strict=True) == path, "expected a physical directory")
    return info.st_dev, info.st_ino, info.st_mtime_ns


def _stamp(info):
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
             and not getattr(info, "st_file_attributes", 0) & 0x400,
             "expected a regular reference deck")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _inventory(folder):
    stamp = _directory(folder)
    _require({p.name for p in folder.iterdir()} == set(_FILES),
             "unexpected synthetic reference inventory")
    return stamp, tuple(_stamp((folder / file).lstat()) for file in _FILES)


def _readback(folder, expected):
    before = _inventory(folder)
    tiles = []
    for index, contents in enumerate(expected):
        filename = _FILES[index]
        stamp = before[1][index]
        _require(stamp[2] == len(contents), "wrong reference size")
        with (folder / filename).open("rb") as src:
            _require(_stamp(os.fstat(src.fileno())) == stamp, "reference changed at open")
            actual = src.read(len(contents) + 1)
            _require(_stamp(os.fstat(src.fileno())) == stamp, "reference changed at read")
        _require(actual == contents, "mismatched synthetic reference " + filename)
        x, y, width, height = ROIS[index]
        tiles.append(dict(name=NAMES[index], file=filename,
                          target=dict(x=x, y=y, width=width, height=height),
                          bytes=len(actual), supported=_WORD.unpack_from(actual, 24)[0],
                          sha256=sha256(actual).hexdigest(),
                          crc32=_WORD.unpack_from(actual, 28)[0]))
    _require(_inventory(folder) == before, "changed reference inventory")
    return dict(format="synthetic-itd1-reference-v1", tiles=tiles)


def write_decks(root, chart, volume):
    """Create exactly four analytical references in a fresh directory."""
    expected = tuple(reference_deck(i, chart, volume) for i in range(4))
    folder = _root(root, new=True)
    for name, data in zip(_FILES, expected, strict=True):
        with (folder / name).open("xb") as out:
            if out.write(data) != len(data):
                raise OSError("short synthetic deck write")
    return _readback(folder, expected)


def validate_decks(root, chart, volume):
    """Require the exact inventory and recompute every byte from both sources."""
    try:
        folder = _root(root, new=False)
        expected = tuple(reference_deck(i, chart, volume) for i in range(4))
        return _readback(folder, expected)
    except OSError as exc:
        raise ValueError("unavailable or changing synthetic references") from exc
