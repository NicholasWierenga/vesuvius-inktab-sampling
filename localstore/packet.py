# SPDX-License-Identifier: MIT
"""Write one desktop cube list in a fresh private Linux directory.

The caller owns a stationary parent and supplies checked, edge-padded blocks.
Use packet outside the source context so source close precedes publication.
Ignore failed directories. No cleanup, crash durability or competing writers.
"""

from contextlib import contextmanager
from hashlib import sha256
import os
import stat


@contextmanager
def _directory(parts):
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in parts:
            before, fd = fd, os.open(part, flags, dir_fd=fd)
            os.close(before)
        yield fd
    finally:
        os.close(fd)


def _stamp(s):
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise ValueError("Expected a single-link regular file")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _write(folder, name, data):
    def local(path, flags):
        return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o400, dir_fd=folder)

    with open(name, "xb", opener=local) as stream:
        if stream.write(data) != len(data):
            raise OSError("Short packet write")
        stream.flush()
        version = _stamp(os.fstat(stream.fileno()))
    with open(name, "rb", opener=local) as stream:
        if (version[2] != len(data) or _stamp(os.fstat(stream.fileno())) != version
                or stream.read(len(data)) != data):
            raise OSError("Packet readback failed")
    return version


def _key(k):
    return (type(k) is tuple and len(k) == 3
            and all(type(i) is int and 0 <= i < 4096 for i in k))


@contextmanager
def packet(out, keys, receipt):
    """Yield emit((bz, by, bx), bytes_or_None). Only certified fill is None."""
    if type(out) is not str or not out.startswith("/"):
        raise ValueError("Expected an absolute output path")
    parts = out[1:].split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError("Expected a direct output path")
    if type(keys) is not tuple or len(keys) > 65536:
        raise ValueError("Expected a bounded tuple of keys")
    rows = {}
    for i, key in enumerate(keys):
        if not _key(key) or (i and key <= keys[i - 1]):
            raise ValueError("Expected strictly increasing ZYX block keys")
        rows[key] = None

    with _directory(parts[:-1]) as parent:
        os.mkdir(parts[-1], 0o700, dir_fd=parent)
    with _directory(parts) as folder:
        live = True

        def emit(key, body):
            nonlocal live
            if not live:
                raise RuntimeError("Packet sink unavailable")
            live = False  # A caught validation or write failure still aborts.
            if not _key(key) or key not in rows or rows[key] is not None:
                raise ValueError("Invalid, unplanned or repeated block")
            if body is None:
                rows[key] = ("-", None, None)
            else:
                if type(body) is not bytes or len(body) != 64 ** 3:
                    raise ValueError("Expected an immutable 64-cubed byte block")
                name = "%d.%d.%d.raw" % key
                rows[key] = (name, _write(folder, name, body), sha256(body).digest())
            live = True

        try:
            yield emit
            if not live or None in rows.values():
                raise ValueError("Failed or incomplete block delivery")
        finally:
            live = False

        listing = bytearray()
        for key, (name, _, _) in rows.items():
            listing.extend(("%d %d %d %s\n" % (*key, name)).encode("ascii"))
        if not listing:
            listing.extend(b"\n")
        part = "list.txt.partial"
        written = _write(folder, part, listing)
        commitment = sha256(listing)
        receipt.update(listBytes=len(listing), listSha256=commitment.hexdigest())
        with _directory(parts) as current:
            if not os.path.samestat(os.fstat(folder), os.fstat(current)):
                raise OSError("Packet directory changed")
        stored = 0
        for name, version, digest in rows.values():
            if version is not None and _stamp(os.stat(name, dir_fd=folder, follow_symlinks=False)) != version:
                raise OSError("Stored block changed")
            if digest is not None:
                stored += 1
                commitment.update(digest)
        if receipt["stored"] != stored or receipt["fills"] != len(rows) - stored:
            raise ValueError("Donor accounting mismatch")
        receipt.update(packetSha256=commitment.hexdigest(), cubeBytes=stored * 64**3)
        if _stamp(os.stat(part, dir_fd=folder, follow_symlinks=False)) != written:
            raise OSError("Cube list changed")
        # link refuses an existing destination. The desktop reader accepts the
        # list only once the temporary second link is removed.
        os.link(part, "list.txt", src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        os.unlink(part, dir_fd=folder)
