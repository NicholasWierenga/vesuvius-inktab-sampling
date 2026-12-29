"""Bounded local reads for blocks.plan and blocks.read_blocks on Linux.

The caller independently authenticates a trusted, stationary, read-only
array level, its metadata, the roster and physical registration. One serial
context pins descriptors for only the requested shards. Local tags describe
file snapshots. They provide no source or content authenticity. Reply is
an in-process adapter and records no HTTP transaction.
"""

from contextlib import ExitStack
import errno
from hashlib import sha256
import os
from pathlib import Path
import stat
from struct import pack
import sys

import blocks
from blocks.index import TAIL
from blocks.ranges import MAX_RANGE


def _require(ok):
    if not ok:
        raise ValueError("Invalid or changed local shard selection")


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _open(stack, part, parent, directory):
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    if directory:
        flags |= os.O_DIRECTORY
    fd = os.open(part, flags, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def _walk(stack, base, parts):
    # Each lookup is one component under an open directory descriptor.
    current = base
    for part in parts:
        before = os.stat(part, dir_fd=current, follow_symlinks=False)
        _require(stat.S_ISDIR(before.st_mode) and before.st_ino != 0)
        current = _open(stack, part, current, True)
        _require(os.path.samestat(before, os.fstat(current)))
    return current


def _file_stamp(parent, leaf):
    info = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
             and info.st_ino != 0 and TAIL <= info.st_size < 2**53)
    return _stamp(info)


def _hole_check(fd, start, stop):
    # Some filesystems report EOF even for physically sparse files.
    # Absence of a reported hole cannot prove complete source coverage.
    if not hasattr(os, "SEEK_HOLE"):
        return "unsupported"
    try:
        hole = os.lseek(fd, start, os.SEEK_HOLE)
    except OSError as exc:
        if exc.errno in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):
            return "unsupported"
        raise
    if hole < stop:
        raise ValueError("Requested range intersects a reported hole")
    return "no_reported_hole"


class LocalRanges:
    """One immutable level directory and a tuple from blocks.required_objects.

    Keep emitted output provisional until verify() and successful context exit.
    A missing shard always aborts. Only the package's validated index can
    establish fill. Any failed read or verification invalidates this context.
    """

    def __init__(self, level: Path, names: tuple[str, ...]):
        _require(sys.platform == "linux" and isinstance(level, Path)
                 and level.anchor == "/" and len(level.parts) > 1
                 and ".." not in level.parts and "\0" not in str(level))
        _require(type(names) is tuple and 0 < len(names) <= blocks.Limits().shards)
        for key in names:
            # Reuse exactly the package's canonical relative c/z/y/x grammar
            # before allowing even a single filesystem lookup.
            blocks.ObjectRef(key, TAIL, '"local"')
        _require(len(set(names)) == len(names))
        self._parts = level.parts[1:]
        self._names = names
        self._state = "new"
        self._objects = {}
        self._files = {}
        self._rows = {}
        self._hashes = {}

    def __enter__(self):
        _require(self._state == "new")
        self._state = "failed"
        with ExitStack() as stack:
            self._root = _open(stack, "/", None, True)
            self._level = _walk(stack, self._root, self._parts)
            self._initial = _stamp(os.fstat(self._level))
            for key in self._names:
                *dirs, leaf = key.split("/")
                with ExitStack() as walk:
                    parent = _walk(walk, self._level, dirs)
                    mark = _file_stamp(parent, leaf)
                    fd = _open(stack, leaf, parent, False)
                    _require(mark == _stamp(os.fstat(fd)) == _file_stamp(parent, leaf))
                token = sha256(repr((key, mark)).encode("ascii")).hexdigest()
                self._objects[key] = blocks.ObjectRef(key, mark[4], '"local-' + token + '"')
                self._files[key] = fd, mark
                self._rows[key] = dict(size=mark[4], requests=0, bytes=0,
                                       suffix_reads=0, suffix_sha256=None,
                                       hole_check="unread")
                self._hashes[key] = sha256()
            self._stack = stack.pop_all()
        self._state = "open"
        return self

    @property
    def objects(self) -> dict[str, blocks.ObjectRef]:
        _require(self._state == "open")
        return self._objects.copy()

    def _check(self, key):
        fd, mark = self._files[key]
        *dirs, leaf = key.split("/")
        with ExitStack() as walk:
            parent = _walk(walk, self._level, dirs)
            _require(mark == _file_stamp(parent, leaf) == _stamp(os.fstat(fd)))
        return fd

    def fetch(self, obj: blocks.ObjectRef, start: int, stop: int) -> blocks.Reply:
        """Read one entire index suffix or a bounded range before the suffix."""
        _require(self._state == "open")
        self._state = "failed"
        _require(type(obj) is blocks.ObjectRef and self._objects.get(obj.key) == obj)
        _require(type(start) is int and type(stop) is int
                 and 0 <= start < stop <= obj.size and stop - start <= MAX_RANGE)
        suffix = start == obj.size - TAIL and stop == obj.size
        _require(suffix or stop <= obj.size - TAIL)
        fd = self._check(obj.key)
        status = _hole_check(fd, start, stop)
        data = os.pread(fd, stop - start, start)
        _require(len(data) == stop - start)
        self._check(obj.key)

        row = self._rows[obj.key]
        digest = sha256(data).digest()
        if suffix:
            _require(row["suffix_sha256"] in (None, digest.hex()))
            row["suffix_sha256"] = digest.hex()
            row["suffix_reads"] += 1
        if row["hole_check"] != "unsupported":
            row["hole_check"] = status
        row["requests"] += 1
        row["bytes"] += len(data)
        self._hashes[obj.key].update(pack(">QQ", start, stop) + digest)
        reply = blocks.Reply(206, {
            "Content-Range": f"bytes {start}-{stop-1}/{obj.size}",
            "Content-Length": str(len(data)),
            "ETag": obj.etag,
        }, data)
        self._state = "open"
        return reply

    def verify(self) -> None:
        """Rebind the absolute level and all selected names before commitment."""
        _require(self._state == "open")
        self._state = "failed"
        with ExitStack() as walk:
            level = _walk(walk, self._root, self._parts)
            _require(self._initial == _stamp(os.fstat(level)) == _stamp(os.fstat(self._level)))
            for key in self._names:
                self._check(key)
            _require(self._initial == _stamp(os.fstat(level)))
        self._state = "open"

    def audit(self) -> dict:
        """Successful local requests only, including repeated intervals.

        Per key, ranges_sha256 hashes the concatenation in request order of
        big-endian uint64 start, exclusive stop, and the 32-byte SHA-256 of
        each returned range. An unread suffix has a null digest.
        """
        _require(self._state in ("open", "closed"))
        shards = {k: dict(self._rows[k], ranges_sha256=self._hashes[k].hexdigest())
                  for k in sorted(self._names)}
        return dict(requests=sum(r["requests"] for r in shards.values()),
                    bytes=sum(r["bytes"] for r in shards.values()),
                    suffix_reads=sum(r["suffix_reads"] for r in shards.values()),
                    shards=shards)

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                self.verify()
        finally:
            self._state = "failed"
            self._stack.close()
        if kind is None:
            self._state = "closed"
