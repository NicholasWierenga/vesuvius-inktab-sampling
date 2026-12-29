"""Read a single stationary, local NumPy uint8 array in native ZYX coordinates."""

import ast
import math
import os
from contextlib import contextmanager

import numpy as np

from .local_paths import direct_file


def _header(stream):
    # All three NPY versions use ASCII for this plain, unnamed dtype.
    version = np.lib.format.read_magic(stream)
    if version not in ((1, 0), (2, 0), (3, 0)):
        raise ValueError("Unsupported NPY version")
    width = 2 if version == (1, 0) else 4
    prefix = stream.read(width)
    size = int.from_bytes(prefix, "little")
    if len(prefix) != width or not 0 < size <= 10_000:
        raise ValueError("Invalid or oversized NPY header")
    raw = stream.read(size)
    if len(raw) != size or not raw.endswith(b"\n") or stream.tell() % 16:
        raise ValueError("Truncated or malformed NPY header")
    try:
        node = ast.parse(raw.decode("ascii").strip(), mode="eval").body
        if not isinstance(node, ast.Dict) or len(node.keys) != 3:
            raise ValueError("Expected three NPY fields")
        fields = ast.literal_eval(node)
    except (SyntaxError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid NPY header literal") from exc
    if fields.keys() != {"shape", "descr", "fortran_order"} or fields["descr"] != "|u1":
        raise ValueError("Expected a plain NumPy uint8 array")
    shape = fields["shape"]
    if (type(shape) is not tuple or len(shape) != 3 or
            any(type(n) is not int or not 0 < n <= 262144 for n in shape)):
        raise ValueError("Invalid NPY ZYX shape")
    if type(fields["fortran_order"]) is not bool:
        raise ValueError("Invalid NPY storage order")
    return shape, "F" if fields["fortran_order"] else "C"


def _opener(path, flags):
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    return os.open(path, flags)


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_nlink,
            info.st_mtime_ns, info.st_ctime_ns, info.st_mode)


@contextmanager
def mapped_npy(path):
    """Borrow a read-only array. Keep its file stationary and discard all views on exit.

    The mapping reserves virtual address space for the payload. Only selected
    pages need to be read. Successful exit checks for visible source changes
    before the caller publishes its output. This check is not a writer lock.
    """
    path = direct_file(path)
    before = path.lstat()
    if not before.st_ino:
        raise OSError("Cannot establish NPY file identity")
    expected = _stamp(before)
    with open(path, "rb", opener=_opener) as stream:
        if _stamp(os.fstat(stream.fileno())) != expected:
            raise OSError("NPY source changed during open")
        shape, order = _header(stream)
        offset = stream.tell()
        if before.st_size != offset + math.prod(shape):
            raise ValueError("NPY length does not match its uint8 shape")
        # Map this checked descriptor directly. No pickle, archive dispatch,
        # path reopen, axis transposition or whole-array conversion.
        yield np.memmap(stream, dtype=np.uint8, mode="r", offset=offset,
                        shape=shape, order=order)
        if (_stamp(os.fstat(stream.fileno())) != expected or
                _stamp(direct_file(path).lstat()) != expected):
            raise OSError("NPY source changed during export")
