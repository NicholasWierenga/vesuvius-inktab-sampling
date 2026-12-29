"""Private stationary local paths only. The caller vouches for local mounts
and no concurrent changes. Failed .partial directories are never reused.
"""
import errno
import os
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


def _indirect(info):
    return (stat.S_ISLNK(info.st_mode) or
            (os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _candidate(value):
    """Match the Node CLI spelling and check the existing parent from the root."""
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise ValueError("Expected a text path") from exc
    if not isinstance(raw, str):
        raise ValueError("Expected a text path")
    raw.encode("utf-8")  # Node consumes UTF-8, never surrogate escapes.
    path = Path(raw)
    if (not path.is_absolute() or not path.name or str(path) != raw or
            ".." in path.parts or raw.startswith(("//", "/\\")) or
            re.search(r"[\x00-\x1f*,?]", raw)):
        raise ValueError("Use a canonical absolute local path")
    if os.name == "nt":
        if (not re.match(r"^[A-Za-z]:\\", raw) or re.search(r'[<>:"|]', raw[2:]) or
                any(part.endswith((" ", ".")) or
                    (os.path.isreserved(part) if hasattr(os.path, "isreserved")
                     else Path(part).is_reserved()) for part in path.parts[1:])):
            raise ValueError("Use a canonical local drive path")
    for directory in reversed(path.parents):
        info = directory.lstat()
        if _indirect(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Expected direct parent directories")
    if os.path.realpath(path.parent, strict=True) != str(path.parent):
        raise ValueError("Use the canonical parent spelling")
    return path


def direct_file(path) -> Path:
    source = _candidate(path)
    info = source.lstat()
    if (_indirect(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            os.path.realpath(source, strict=True) != str(source)):
        raise ValueError("Expected a direct, single-link regular file")
    return source


def _check_member(path: Path, size: int | None = None) -> None:
    """Check a closed file, or the blocks directory when size is omitted."""
    info = path.lstat()
    valid = (stat.S_ISDIR(info.st_mode) if size is None else
             stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == size)
    if (not valid or _indirect(info) or not info.st_ino or
            os.path.realpath(path, strict=True) != str(path)):
        raise OSError(errno.EIO, "Invalid packet member after writing")


def write_new(path, data: bytes) -> None:
    """Write a generated packet member exclusively. A failed write aborts publication."""
    member = _candidate(path)
    with member.open("xb") as stream:
        if stream.write(data) != len(data):
            raise OSError(errno.EIO, "Short packet write")
    _check_member(member, len(data))


def _publisher():
    # Plain POSIX rename can replace an empty destination directory.
    if os.name == "nt":
        return os.rename
    if sys.platform not in ("linux", "darwin"):
        raise OSError(errno.ENOTSUP, "Exclusive directory rename unavailable")
    linux = sys.platform == "linux"
    try:
        import ctypes as c
        libc = c.CDLL(None, use_errno=True)
        rename = libc.renameat2 if linux else libc.renamex_np
    except (ImportError, AttributeError) as exc:
        raise OSError(errno.ENOTSUP, "Exclusive directory rename unavailable") from exc
    rename.argtypes = ([c.c_int, c.c_char_p, c.c_int, c.c_char_p, c.c_uint] if linux
                       else [c.c_char_p, c.c_char_p, c.c_uint])
    rename.restype = c.c_int

    def publish(stage, destination):
        src, dst = os.fsencode(stage), os.fsencode(destination)
        # Linux AT_FDCWD, RENAME_NOREPLACE. Darwin RENAME_EXCL.
        result = rename(-100, src, -100, dst, 1) if linux else rename(src, dst, 4)
        if result:
            code = c.get_errno()
            raise OSError(code, os.strerror(code), str(destination))

    return publish


@contextmanager
def packet(destination):
    """Publish a sibling directory only on normal exit. No crash-durability guarantee."""
    target = _candidate(destination)
    if target.name.casefold().endswith(".partial"):
        raise ValueError("The .partial suffix is reserved for staging")
    # Budget for the longest published member (262144 / 64 blocks per axis).
    # Include the NUL in native limits and avoid requiring Win32 long paths.
    longest = str(target / "blocks" / "4095.4095.4095.raw")
    if os.name == "nt":
        size, limit = len(longest.encode("utf-16-le")) // 2, 260
    else:
        size, limit = len(os.fsencode(longest)), 1024 if sys.platform == "darwin" else 4096
    if size >= limit:
        raise ValueError("Published block paths would be too long")
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError(errno.EEXIST, "Destination already exists", str(target))
    publish = _publisher()
    stage = Path(tempfile.mkdtemp(prefix=".inktab-", suffix=".partial", dir=target.parent))
    yield stage
    _check_member(stage / "blocks")
    publish(stage, target)
