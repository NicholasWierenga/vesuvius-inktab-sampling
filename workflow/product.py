# SPDX-License-Identifier: MIT
"""Independent Linux readback for a centered positive-normal ITD1 rectangle."""

from hashlib import sha256
import os
from pathlib import Path
import stat
from struct import pack
from zlib import crc32


def _identity(s):
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise ValueError("expected a single-link regular deck")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _open(name, flags):
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def _payload(f, prefix, sites, supported):
    header = f.read(32)
    if len(header) != 32 or header[:28] != prefix:
        raise ValueError("ITD1 header or registration mismatch")
    digest = sha256(header)
    checksum = crc32(prefix)
    sizes = [min(65536, sites - i) for i in range(0, sites, 65536)]
    flags = [0] * len(sizes)
    # One byte lane per site. Bit 0 is the declared mask. Bit 1 records
    # any nonzero depth. Chunked integer OR never carries between lanes.
    seen = bytes([0]) + bytes([2]) * 255
    nonzero = [0] * 17
    for section in range(18):
        for i, size in enumerate(sizes):
            piece = f.read(size)
            if len(piece) != size:
                raise ValueError("short ITD1 payload")
            digest.update(piece)
            checksum = crc32(piece, checksum)
            if section == 0:
                if piece.count(0) + piece.count(1) != size:
                    raise ValueError("nonbinary ITD1 mask")
                flags[i] = int.from_bytes(piece, "little")
            else:
                nonzero[section-1] += size - piece.count(0)
                flags[i] |= int.from_bytes(piece.translate(seen), "little")
    if f.read(1) or checksum != int.from_bytes(header[28:], "little"):
        raise ValueError("ITD1 trailing bytes or CRC mismatch")
    count = 0
    for word, size in zip(flags, sizes, strict=True):
        lanes = word.to_bytes(size, "little")
        both = lanes.count(3)
        if lanes.count(0) + both != size:
            raise ValueError("ITD1 support disagrees with depth samples")
        count += both
    if count != supported:
        raise ValueError("ITD1 support count mismatch")
    return digest.hexdigest(), checksum, nonzero


def check_deck(path: Path, target: dict, supported: int, *, native=None) -> dict:
    """Reopen a stationary local product and check its structure and support."""
    names = ("x", "y", "width", "height")
    if not isinstance(path, Path) or type(target) is not dict or target.keys() != set(names):
        raise ValueError("invalid deck path or target")
    x, y, w, h = (target[k] for k in names)
    if (any(type(v) is not int for v in (x, y, w, h, supported))
            or not (1 <= w <= 2048 and 1 <= h <= 2048)
            or not (0 <= x <= 0x7fffffff - w and 0 <= y <= 0x7fffffff - h)
            or not 0 <= supported <= w * h):
        raise ValueError("invalid ITD1 rectangle or support count")
    size = 32 + 18 * w * h
    prefix = pack("<4s4IbbBBI", b"ITD1", w, h, x, y, 1, 0, 17, 0, supported)
    try:
        initial = path.lstat()
        identity = _identity(initial)
        if initial.st_size != size or path.resolve(strict=True) != path.absolute():
            raise ValueError("unexpected deck size or linked path")
        with open(path, "rb", opener=_open) as f:
            if _identity(os.fstat(f.fileno())) != identity:
                raise ValueError("deck replaced before readback")
            digest, crc, nz = _payload(f, prefix, w * h, supported)
            if _identity(os.fstat(f.fileno())) != identity:
                raise ValueError("deck changed during readback")
        if _identity(path.lstat()) != identity or path.resolve(strict=True) != path.absolute():
            raise ValueError("deck path changed during readback")
    except (OSError, RuntimeError) as exc:
        raise ValueError("cannot reopen stable ITD1") from exc
    if native is not None:
        if crc != native["render"]["crc32"] or nz != native["readback"]["nonzero"]:
            raise ValueError("native proof differs from reopened bytes")
    return {"sha256": digest, "bytes": size, "supported": supported}
