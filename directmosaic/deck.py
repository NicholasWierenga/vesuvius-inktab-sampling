# SPDX-License-Identifier: MIT
"""Read-only, pinned ITD1 tiles for a stationary local mosaic.

The SHA-256 pin must come from the authenticated bundle. Check source
provenance, common registration and inter-tile seams separately. A held
descriptor and metadata checks can detect ordinary replacement or mutation.
The pin is checked once on entry. Keep files immutable while reading.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from struct import Struct
from threading import RLock
from zlib import crc32


_HEADER = Struct("<4s4IbbBBII")
_CHUNK = 32768
_ACTIVE = bytes(1) + bytes([1]) * 255
_READ_AT = getattr(os, "pread", None)
_FLAGS = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
          | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
          | getattr(os, "O_NOCTTY", 0))


def _need(ok, text):
    if not ok:
        raise ValueError("ITD1: " + text)


def _physical(s):
    return not (stat.S_ISLNK(s.st_mode) or
                getattr(s, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _stamp(s):
    _need(_physical(s) and stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_ino,
          "expected a single-link regular file with a stable identity")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _observe(path):
    parents = []
    for component in reversed(path.parents):
        s = component.lstat()
        _need(_physical(s) and stat.S_ISDIR(s.st_mode), "linked or invalid directory")
        parents.append((s.st_dev, s.st_ino))
    leaf = path.lstat()
    record = _stamp(leaf)
    _need(path.resolve(strict=True) == path, "nonphysical path")
    return leaf, (record, tuple(parents))


def _snapshot(path):
    return _observe(path)[1]


def _held(path, before, fd):
    """Bind a descriptor to its unchanged pathname and return its full stamp.

    Windows lstat and fstat can disagree on ctime_ns for the same regular
    file. Retain each complete stamp and compare it to the same API over
    time. The two APIs must always agree on identity, size and mtime_ns.
    """
    leaf, now = _observe(path)
    _need(now == before, "file or path changed")
    opened = os.fstat(fd)
    stamp = _stamp(opened)
    _need(os.path.samestat(leaf, opened) and stamp[:4] == before[0][:4],
          "descriptor identity, size or modification time changed")
    _need(os.name == "nt" or stamp == before[0], "descriptor change time differs")
    return stamp


class _Lease:
    def __init__(self, path, snapshot):
        self.path = path
        self.snapshot = snapshot
        self.lock = RLock()
        self.depth = 0
        self.held = None
        self.failed = False
        self.fd = os.open(path, _FLAGS)

    def alive(self):
        _need(self.fd is not None and not self.failed, "closed or invalidated deck")

    def confirm(self):
        with self.lock:
            self.alive()
            try:
                current = _held(self.path, self.snapshot, self.fd)
                if self.held is None:
                    self.held = current
                else:
                    _need(current == self.held, "descriptor changed")
            except (OSError, RuntimeError, ValueError) as exc:
                self.failed = True
                raise ValueError("ITD1: cannot confirm stationary deck") from exc
            return True

    def read(self, offset, length):
        # The caller owns the request lock, or this is the opening scan
        # before the handle is available to any reader.
        self.alive()
        try:
            if _READ_AT is not None:
                piece = _READ_AT(self.fd, length, offset)
            else:
                _need(os.lseek(self.fd, offset, os.SEEK_SET) == offset, "seek failed")
                piece = os.read(self.fd, length)
            _need(len(piece) == length, "short read")
            return piece
        except (OSError, ValueError) as exc:
            self.failed = True
            raise ValueError("ITD1: cannot read requested bytes") from exc

    def close(self):
        with self.lock:
            fd, self.fd = self.fd, None
            if fd is not None:
                os.close(fd)


def _pack(binary):
    # Each strided slice yields one of the eight bit positions for *all*
    # output bytes. The final byte can contain fewer than eight valid bits.
    word = 0
    for lane in range(8):
        word |= int.from_bytes(binary[lane::8], "little") << lane
    return word


def _scan(lease, header, sites, supported, checksum, pin):
    digest = sha256(header)
    crc = crc32(header[:28])
    declared = []
    union = [0] * ((sites + _CHUNK - 1) // _CHUNK)
    nonzero = [0] * 17
    pos = _HEADER.size
    for section in range(18):
        for i, start in enumerate(range(0, sites, _CHUNK)):
            n = min(_CHUNK, sites - start)
            raw = lease.read(pos, n)
            pos += n
            digest.update(raw)
            crc = crc32(raw, crc)
            if section == 0:
                _need(raw.count(0) + raw.count(1) == n, "nonbinary support")
                declared.append(_pack(raw))
            else:
                nonzero[section - 1] += n - raw.count(0)
                union[i] |= _pack(raw.translate(_ACTIVE))
    _need(crc == checksum, "CRC mismatch")
    _need(digest.hexdigest() == pin, "file digest mismatch")
    _need(declared == union, "site support disagrees with depth samples")
    _need(sum(word.bit_count() for word in union) == supported, "support count mismatch")
    return tuple(nonzero)


@dataclass(frozen=True, slots=True)
class Deck:
    x: int
    y: int
    width: int
    height: int
    sign: int
    shift: int
    supported: int
    sha256: str
    crc32: int
    size: int
    nonzero: tuple
    identity: tuple
    _lease: _Lease = field(repr=False, compare=False)

    @property
    def target(self):
        return dict(x=self.x, y=self.y, width=self.width, height=self.height)

    def confirm(self):
        """Check the pathname, all containing directories and held file."""
        return self._lease.confirm()

    @contextmanager
    def request(self):
        """Guard one complete read, checking both boundaries before release.

        To read many spans together, enter all tiles in a consistent order
        and publish the resulting data only after the guards exit cleanly.
        Each individual span automatically guards itself when used alone.
        """
        lease = self._lease
        with lease.lock:
            lease.alive()
            if lease.depth == 0:
                lease.confirm()
            lease.depth += 1
            try:
                yield self
            finally:
                lease.depth -= 1
            if lease.depth == 0:
                lease.confirm()

    def span(self, section, x, y, n):
        """Return n bytes on one absolute parent row. 0 mask, 1..17 depths."""
        _need(all(type(i) is int for i in (section, x, y, n))
              and 0 <= section <= 17 and 1 <= n <= self.width
              and self.x <= x <= self.x + self.width - n
              and self.y <= y < self.y + self.height, "span out of range")
        pos = ((section * self.height + y - self.y) * self.width + x - self.x)
        with self.request():
            return self._lease.read(_HEADER.size + pos, n)

    def row(self, section, y):
        """Return a complete registered row for the given absolute y."""
        return self.span(section, self.x, y, self.width)


def _inspect(lease, pin, target, supported):
    lease.confirm()
    stamp = lease.snapshot[0]
    size = stamp[2]
    _need(_HEADER.size + 18 <= size <= _HEADER.size + 18 * 1536**2,
          "file outside tile size limits")
    header = lease.read(0, _HEADER.size)
    magic, w, h, x, y, sign, shift, depth, reserved, count, crc = _HEADER.unpack(header)
    _need((magic, sign, shift, depth, reserved) == (b"ITD1", 1, 0, 17, 0),
          "expected positive centered ITD1")
    _need(1 <= w <= 1536 and 1 <= h <= 1536 and x + w <= 2147483647
          and y + h <= 2147483647 and count <= w*h, "invalid tile extent or count")
    _need(size == _HEADER.size + 18 * w*h, "incorrect exact file size")
    if target is not None:
        _need(type(target) is dict and all(type(v) is int for v in target.values())
              and target == dict(x=x, y=y, width=w, height=h), "wrong registration")
    if supported is not None:
        _need(type(supported) is int and supported == count, "wrong registered support")
    nz = _scan(lease, header, w*h, count, crc, pin)
    lease.confirm()
    return Deck(x, y, w, h, sign, shift, count, pin, crc, size, nz, stamp[:2], lease)


@contextmanager
def open_deck(path, pin, *, target=None, supported=None, sign=1, shift=0):
    """Verify a local ITD1 in one scan, holding its descriptor until exit.

    path must be an absolute physical Path, pin the externally trusted
    lowercase SHA-256. A target, when supplied, has x, y, width and height.
    This mosaic profile admits only sign +1, shift 0 and sides <= 1536.
    """
    _need(isinstance(path, Path) and path.is_absolute() and ".." not in path.parts,
          "absolute physical Path required")
    _need(type(pin) is str and re.fullmatch("[0-9a-f]{64}", pin), "invalid digest")
    _need(type(sign) is int and sign == 1 and type(shift) is int and shift == 0,
          "expected positive centered profile")
    try:
        lease = _Lease(path, _snapshot(path))
    except (OSError, RuntimeError) as exc:
        raise ValueError("ITD1: cannot open physical file") from exc
    try:
        deck = _inspect(lease, pin, target, supported)
        yield deck
        deck.confirm()
    finally:
        lease.close()

