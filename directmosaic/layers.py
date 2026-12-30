# SPDX-License-Identifier: MIT
"""Headless layer descriptors for a verified, open, centered InkTab mosaic.

Use the checked reader on an authenticated, stationary local bundle. With the
module directory on the import path, construct the descriptors as follows.

    from mosaic import open_mosaic
    from layers import layer_data, plane_data, readout

    with open_mosaic(auth_path, trusted_sha256, job_paths, delivery_roots) as reader:
        stack, mask = reader.arrays()
        layers = layer_data(stack, mask, x=reader.x, y=reader.y)
        first = readout(reader, d=0, y=reader.y, x=reader.x)
        # Use layers inside this context for a client that indexes lazily.
        # For a client that converts its entire input, choose a 2-D pair instead.
        surface = plane_data(reader, d=0)  # Independent after successful close.

These are napari-style (data, options, "image") triples. No napari, Qt,
Dask, rendering or event loop is required here. Keep the reader open until
all lazy consumers finish. Detached planes remain usable afterward. A client
may still request whole planes or the entire stack. The array result cap
applies to each request. A single 3070 by 3070 plane fits 16 MiB. The full
17-plane stack at that size does not. No viewer compatibility test is implied.

Integer parent pixels have X right and Y down. Plane 8 is the surface.
The first axis is a signed sampling offset along each local normal, sign +1
and shift 0. No physical length, volume Z or inferred labels are supplied.
"""
from numbers import Integral


DEFAULT_PLANE_BYTES = 18 << 20
_NONZERO = bytes([0]) + bytes([1])*255


def _integer(v):
    if isinstance(v, bool) or not isinstance(v, Integral):
        raise TypeError("expected an integer coordinate")
    return int(v)


def _extent(x, y, width, height):
    x, y, width, height = map(_integer, (x, y, width, height))
    if not (width > 0 and height > 0 and 0 <= x <= 2147483647-width
            and 0 <= y <= 2147483647-height):
        raise ValueError("invalid ITD1 parent extent")
    return x, y, width, height


def _shape(array, rank):
    dims = getattr(array, "shape", None)
    dtype = getattr(array, "dtype", None)
    if (not isinstance(dims, tuple) or len(dims) != rank
            or getattr(array, "ndim", rank) != rank
            or getattr(dtype, "name", dtype) != "uint8"):
        raise ValueError("expected an unsigned byte mosaic array of the correct rank")
    return tuple(map(_integer, dims))


def layer_data(stack, support, *, x, y):
    """Return two image descriptors without indexing or coercing either array.

    Use both outputs from the same reader.arrays() call and that reader's
    global parent origin. Source verification belongs to the mosaic reader.
    Fixed ranges specify contrast without querying values. Layers preserve
    the original bytes. The hidden 2-D union mask is shared by every depth.
    """
    planes, height, width = _shape(stack, 3)
    if planes != 17 or _shape(support, 2) != (height, width):
        raise ValueError("expected 17 depths and an aligned YX support mask")
    x, y, _, _ = _extent(x, y, width, height)
    # Check the owning reader when the sibling lazy views expose it.
    owner = getattr(stack, "_reader", None)
    if owner is not getattr(support, "_reader", None):
        raise ValueError("mosaic views belong to different readers")
    if owner is not None and hasattr(owner, "x") and hasattr(owner, "y"):
        if _extent(owner.x, owner.y, owner.width, owner.height) != (x, y, width, height):
            raise ValueError("array extent differs from the registered mosaic")
    return _descriptors(stack, support, x, y)


def _descriptors(stack, support, x, y, d=None):
    base = dict(parent_origin_xy=(x, y), sign=1, shift=0)
    axes = ("parent Y", "parent X")
    if d is None:
        position, scale = (-8, y, x), (1, 1, 1)
        label = "InkTab signed depth"
        metadata = dict(base, axes=("normal offset", *axes))
    else:
        position, scale = (y, x), (1, 1)
        label = f"InkTab signed depth {d:+d}"
        metadata = dict(base, axes=axes, signed_depth=d, plane=d+8)
    intensity = dict(
        name=label, rgb=False, multiscale=False, visible=True,
        scale=scale, translate=position, contrast_limits=(0, 255),
        colormap="gray", metadata=metadata)
    mask = dict(
        name="InkTab support across all depths", rgb=False, multiscale=False, visible=False,
        scale=(1, 1), translate=(y, x), contrast_limits=(0, 1),
        colormap="magenta", opacity=0.35, blending="additive",
        metadata=dict(base, axes=("parent Y", "parent X"),
                      meaning="1 if any of the 17 stored sample bytes is nonzero"))
    return [(stack, intensity, "image"), (support, mask, "image")]


def data_index(reader, *, d, y, x):
    """Map a signed offset and absolute parent pixel to (plane, row, col)."""
    left, top, width, height = _extent(reader.x, reader.y, reader.width, reader.height)
    d, y, x = map(_integer, (d, y, x))
    if not (-8 <= d <= 8 and top <= y < top+height and left <= x < left+width):
        raise IndexError("signed offset or parent pixel outside this mosaic")
    return d+8, y-top, x-left


def world_point(reader, *, plane, row, col):
    """Invert a local integer array index to (d, parent Y, parent X)."""
    left, top, width, height = _extent(reader.x, reader.y, reader.width, reader.height)
    plane, row, col = map(_integer, (plane, row, col))
    if not (0 <= plane < 17 and 0 <= row < height and 0 <= col < width):
        raise IndexError("array index outside this mosaic")
    return plane-8, top+row, left+col


def readout(reader, *, d, y, x):
    """Read one signed sample and the stack-wide support bit in parent coordinates.

    A zero sample may have support 1. Neither a failed read nor an invalid
    address is converted to a zero. The verified reader owns the descriptors.
    """
    plane, row, col = data_index(reader, d=d, y=y, x=x)

    def one(channel):
        span = memoryview(reader.read_row(channel, row, col, 1))
        if span.ndim != 1 or not span.c_contiguous or span.itemsize != 1 or span.nbytes != 1:
            raise ValueError("expected a single-byte span")
        return span.cast("B")[0]

    batch = getattr(reader, "request", None)
    if batch is None:
        if reader.confirm() is False:
            raise ValueError("mosaic unavailable")
        value, support = one(plane), one(None)
        if reader.confirm() is False:
            raise ValueError("mosaic changed during readout")
    else:
        complete = False
        with batch():
            value, support = one(plane), one(None)
            complete = True
        if not complete:
            raise ValueError("incomplete mosaic readout")
    if support > 1 or (value and not support):
        raise ValueError("sample contradicts support")
    return dict(d=plane-8, y=_integer(y), x=_integer(x), plane=plane, row=row, col=col,
                value=value, support=support)


def plane_data(reader, *, d, max_bytes=DEFAULT_PLANE_BYTES):
    """Return a detached pair of read-only NumPy image layers, both in parent YX.

    d is an integer from -8 to +8. The hidden support plane remains the union
    across all depths, even when the selected intensity is zero. max_bytes
    limits both output arrays together. The default 18 MiB covers 18,849,800
    bytes for two 3070-square uint8 planes. Temporary row spans, Python and
    renderer overhead are outside that payload cap. No full stack is built.
    """
    x, y, width, height = _extent(reader.x, reader.y, reader.width, reader.height)
    d, limit = _integer(d), _integer(max_bytes)
    if not -8 <= d <= 8:
        raise IndexError("expected a signed depth from -8 to +8")
    if limit <= 0:
        raise ValueError("max_bytes must be positive")
    if 2*width*height > limit:
        raise MemoryError("requested plane and support together exceed max_bytes")
    try:
        import numpy as np
    except ImportError as exc:
        raise ImportError("plane_data needs NumPy. Point readout works without it.") from exc

    def span(plane, row):
        data = reader.read_row(plane, row, 0, width)
        if type(data) is not bytes or len(data) != width:
            raise ValueError("invalid mosaic row")
        return data

    complete = False
    with reader.request():
        image = np.empty((height, width), dtype=np.uint8)
        support = np.empty_like(image)
        with memoryview(image).cast("B") as pixels, memoryview(support).cast("B") as mask:
            for row in range(height):
                values = span(d+8, row)
                flags = span(None, row)
                # One integer lane per pixel, with only bit zero in each lane.
                # A dark sample can be supported by another depth.
                if flags.count(0) + flags.count(1) != width:
                    raise ValueError("nonbinary support")
                present = int.from_bytes(values.translate(_NONZERO), "little")
                if present & ~int.from_bytes(flags, "little"):
                    raise ValueError("sample contradicts support")
                start = row*width
                pixels[start:start+width] = values
                mask[start:start+width] = flags
        complete = True
    if not complete:
        raise ValueError("incomplete plane request")
    image.setflags(write=False)
    support.setflags(write=False)
    return _descriptors(image, support, x, y, d)
