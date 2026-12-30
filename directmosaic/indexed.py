# SPDX-License-Identifier: MIT
"""Lazy uint8 views over an already checked four-tile ITD1 reader.

Keep the reader open while indexing. It owns provenance, seam checks and the
mapping from local to parent coordinates. Depth indices 0..16 address the
stored planes, so depth index 8 is the center. Support is a separate plane.

Only arrays() imports NumPy. The byte cap applies to one requested array.
Reads use one short contiguous span and, for a stride, a short gather buffer.
No complete deck or tile cache is created here.
"""
from contextlib import contextmanager
from math import prod
from operator import index


DEFAULT_MAX_BYTES = 16 << 20
_SPAN = 8192


def _positive(value, label):
    if isinstance(value, bool):
        raise TypeError(label + " must be a positive integer")
    n = index(value)
    if n < 1:
        raise ValueError(label + " must be a positive integer")
    return n


def _shape(reader, support):
    if type(support) is not bool:
        raise TypeError("support must be bool")
    h = _positive(reader.height, "height")
    w = _positive(reader.width, "width")
    return (h, w) if support else (17, h, w)


def selection(shape, key, *, max_bytes=DEFAULT_MAX_BYTES):
    """Return normalized axis ranges and squeezed result shape without I/O.

    Integers drop an axis. Slices retain it, even if their length is 0 or 1.
    All integers are checked even when a different axis is empty.
    """
    cap = _positive(max_bytes, "max_bytes")
    if not isinstance(shape, (tuple, list)) or len(shape) not in (2, 3):
        raise ValueError("expected YX or ZYX dimensions")
    sizes = tuple(_positive(n, "axis length") for n in shape)
    parts = key if isinstance(key, tuple) else (key,)
    skip = [i for i, item in enumerate(parts) if item is Ellipsis]
    if len(skip) > 1:
        raise IndexError("only one ellipsis is allowed")
    omitted = len(sizes) - len(parts) + len(skip)
    if omitted < 0:
        raise IndexError("too many indices")
    at = skip[0] if skip else len(parts)
    parts = parts[:at] + (slice(None),)*omitted + parts[at+len(skip):]
    axes, dims = [], []
    for item, size in zip(parts, sizes, strict=True):
        if isinstance(item, slice):
            r = range(*item.indices(size))
            dims.append(len(r))
        else:
            if isinstance(item, bool) or getattr(getattr(item, "dtype", None), "kind", None) == "b":
                raise IndexError("boolean indexing is unsupported")
            try:
                pos = index(item)
            except TypeError:
                raise IndexError("use integers, slices and one optional ellipsis") from None
            if pos < 0:
                pos += size
            if not 0 <= pos < size:
                raise IndexError("mosaic index out of range")
            r = range(pos, pos+1)
        axes.append(r)
    if prod(dims) > cap:
        raise MemoryError("slice exceeds max_bytes; request fewer depths or a smaller region")
    return tuple(axes), tuple(dims)


def _confirm(reader):
    verify = getattr(reader, "confirm", None)
    if verify is not None and verify() is False:
        raise RuntimeError("mosaic reader is no longer valid")


@contextmanager
def _request(reader):
    # One request covers all selected rows and planes.
    batch = getattr(reader, "request", None)
    if batch is None:
        _confirm(reader)
        yield
        _confirm(reader)
        return
    complete = False
    with batch():
        yield
        complete = True
    if not complete:
        raise RuntimeError("reader suppressed an incomplete request")
    # A nested batch can defer its own checks until the outermost exit.
    # Confirm the final span now, before returning any result to the caller.
    _confirm(reader)


def _gather(read_row, plane, y, cols, dst):
    # Read in increasing X even for a reversed request. A one-item slice
    # may have an arbitrarily large Python step, so never pass it to a view.
    left, right = sorted((cols[0], cols[-1]))
    width = right-left+1
    raw = read_row(plane, y, left, width)
    try:
        data = memoryview(raw)
    except TypeError:
        raise ValueError("expected a contiguous reader byte span") from None
    if data.ndim != 1 or not data.c_contiguous or data.itemsize != 1 or data.nbytes != width:
        raise ValueError("invalid mosaic row length or byte layout")
    source = data.cast("B")
    if cols.step == 1 or len(cols) == 1:
        dst[:] = source
    else:
        dst[:] = source[::cols.step].tobytes()


def _copy(reader, axes, out):
    planes = axes[0] if len(axes) == 3 else (None,)
    rows, cols = axes[-2:]
    size = len(planes)*len(rows)*len(cols)
    dst = memoryview(out)
    if dst.readonly or not dst.c_contiguous or dst.itemsize != 1 or dst.nbytes != size:
        raise ValueError("output must be an exact-size writable contiguous byte buffer")
    with _request(reader):
        if not size:
            return
        dst = dst.cast("B")
        step = 1 + (_SPAN-1)//abs(cols.step)
        read_row = reader.read_row
        offset = 0
        for plane in planes:
            for y in rows:
                for i in range(0, len(cols), step):
                    group = cols[i:i+step]
                    end = offset + len(group)
                    _gather(read_row, plane, y, group, dst[offset:end])
                    offset = end


def read_into(reader, key, out, *, support=False, max_bytes=DEFAULT_MAX_BYTES):
    """Copy into a caller-owned byte buffer and return its logical shape.

    No NumPy dependency. Discard the buffer on any exception, including a
    change detected by the reader after the final row.
    """
    axes, dims = selection(_shape(reader, support), key, max_bytes=max_bytes)
    _copy(reader, axes, out)
    return dims


class _Indexed:
    """Read-only array facade. Every returned array is an independent copy."""

    __slots__ = ("_reader", "_shape", "_np", "_cap")

    def __init__(self, reader, shape, np, cap):
        self._reader = reader
        self._shape = shape
        self._np = np
        self._cap = cap

    @property
    def shape(self):
        return self._shape

    @property
    def ndim(self):
        return len(self._shape)

    @property
    def dtype(self):
        return self._np.dtype("uint8")

    @property
    def size(self):
        return prod(self._shape)

    @property
    def nbytes(self):
        return self.size

    @property
    def max_bytes(self):
        return self._cap

    def __len__(self):
        return self._shape[0]

    def __repr__(self):
        return f"IndexedITD1(shape={self._shape}, dtype=uint8, max_bytes={self._cap})"

    def __getitem__(self, key):
        parts = key if isinstance(key, tuple) else (key,)
        if any(isinstance(item, self._np.ndarray) for item in parts):
            raise IndexError("array indexing is unsupported")
        axes, dims = selection(self._shape, key, max_bytes=self._cap)
        result = self._np.empty(dims, dtype=self.dtype, order="C")
        _copy(self._reader, axes, result.reshape(-1))
        # A zero-width ellipsis with all axes indexed explicitly retains
        # NumPy's 0-D array result. Integer-only indexing yields a scalar.
        if not dims and not any(item is Ellipsis for item in parts):
            return result[()]
        return result

    def __array__(self, dtype=None, copy=None):
        if copy is False:
            raise ValueError("ITD1 slices require an independent copy")
        if dtype is not None and self._np.dtype(dtype) != self.dtype:
            raise TypeError("convert the dtype of a bounded slice explicitly")
        return self[...]


def arrays(reader, *, max_bytes=DEFAULT_MAX_BYTES):
    """Return (stack, support) for a caller-owned, stationary mosaic reader.

    Use stack[d, y, x] and support[y, x]. The adapter takes local coordinates
    only. The reader supplies width, height, read_row(plane, y, x, width)
    and optionally a request() context manager or confirm() method.
    A support read passes None for plane. The default 16 MiB per returned
    array fits a full native four-tile plane.
    No reader data are touched here. Access after reader closure is invalid.
    """
    cap = _positive(max_bytes, "max_bytes")
    shape = _shape(reader, False)
    if not callable(getattr(reader, "read_row", None)):
        raise TypeError("mosaic reader must supply read_row")
    try:
        import numpy as np
    except ImportError as exc:
        raise ImportError("indexed arrays need NumPy; read_into works without it") from exc
    return _Indexed(reader, shape, np, cap), _Indexed(reader, shape[1:], np, cap)
