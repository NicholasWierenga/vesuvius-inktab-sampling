"""Prepare one small, aligned native ZYX selection for InkTab's local block reader."""

import json
import math
import os
import re
from contextlib import ExitStack
from itertools import product
from pathlib import Path

import numpy as np

from .inventory import _InventoryCoverage
from .local_paths import packet, write_new
from .npy_source import mapped_npy

__all__ = ["prepare"]
_EDGE = 64
_CUBE = (_EDGE,) * 3
_MAX_BLOCKS = 4096


def _integer(n):
    if type(n) is int or (isinstance(n, np.integer) and n.dtype.kind in "iu"):
        return int(n)
    raise ValueError("Expected an integer, excluding booleans")


def _triple(values, label, convert=_integer):
    if not isinstance(values, (tuple, list)) or len(values) != 3:
        raise ValueError(f"Expected three ZYX values for {label}")
    return tuple(convert(v) for v in values)


def _spacing(n):
    if type(n) not in (int, float) and not (
            isinstance(n, np.generic) and n.dtype.kind in "iuf" and n.dtype.itemsize <= 8):
        raise ValueError("Expected numeric voxel spacing in micrometres")
    if isinstance(n, (int, np.integer)):
        n = int(n)
        if not 0 < n < 2**53:
            raise ValueError("Expected positive safe integer spacing")
    if not math.isfinite(n) or n <= 0:
        raise ValueError("Expected positive finite voxel spacing")
    return float(n)


def _uint8(array):
    dtype = getattr(array, "dtype", None)
    return dtype is np.uint8 or (isinstance(dtype, np.dtype) and
                                 dtype == np.dtype("uint8") and dtype.metadata is None)


def _shape(volume):
    shape = _triple(getattr(volume, "shape", None), "shape")
    if not _uint8(volume) or not all(1 <= n <= 262144 for n in shape):
        raise ValueError("Expected native uint8 ZYX with each dimension in 1..262144")
    return shape


def _plan(shape, start, stop, coverage, limit):
    spans = []
    for lo, hi, n in zip(start, stop, shape):
        if not (0 <= lo < hi <= n) or lo % _EDGE or (hi != n and hi % _EDGE):
            raise ValueError("Use whole aligned blocks, clipped only at physical edges")
        spans.append(range(lo // _EDGE, (hi + _EDGE - 1) // _EDGE))
    if math.prod(map(len, spans)) > limit:
        raise ValueError("Selection exceeds max_blocks, including empty blocks")

    # Preflight the entire selection before requesting any voxel bytes.
    ny, nx = ((n + _EDGE - 1) // _EDGE for n in shape[1:])
    for z, y, x in product(*spans):
        lo = (z * _EDGE, y * _EDGE, x * _EDGE)
        hi = tuple(min(a + _EDGE, n) for a, n in zip(lo, shape))
        state = "stored" if coverage is None else coverage(lo, hi)
        if type(state) is not str or state not in ("stored", "empty"):
            raise ValueError(f"Unverified source coverage at block {(z, y, x)}")
        yield (z * ny + y) * nx + x, f"{z}.{y}.{x}.raw", lo, hi, state


def _read(volume, lo, hi, inventory=None):
    part = volume[tuple(slice(a, b) for a, b in zip(lo, hi))]
    extent = tuple(b - a for a, b in zip(lo, hi))
    if (type(part) not in (np.ndarray, np.memmap) or
            not _uint8(part) or part.shape != extent):
        raise ValueError(f"Expected a complete unmasked uint8 slice at {lo}")
    nonzero = part.any() if inventory is None else inventory.any_checked(part, lo, hi)
    if not nonzero:
        return None
    if extent == _CUBE:
        return part.tobytes(order="C")
    padded = np.zeros(_CUBE, dtype=np.uint8)
    padded[tuple(slice(n) for n in extent)] = part
    return padded.tobytes(order="C")


def _write_blocks(volume, plan, directory, inventory=None):
    directory.mkdir(mode=0o700)
    runs = []
    stored = declared = observed = 0
    for ordinal, filename, lo, hi, state in plan:
        if state == "empty":
            if type(volume) in (np.ndarray, np.memmap) and _read(volume, lo, hi) is not None:
                raise ValueError(f"Declared zero box contains data at {lo}")
            declared += 1
        else:
            data = _read(volume, lo, hi, inventory)
            if data is not None:
                write_new(directory / filename, data)
                stored += 1
                continue
            observed += 1
        if runs and sum(runs[-1]) == ordinal:
            runs[-1][1] += 1
        else:
            runs.append([ordinal, 1])
    return runs, dict(stored=stored, declaredEmpty=declared, readEmpty=observed)


def _json(record):
    return (json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def prepare(volume, destination, *, name, start, stop, voxel_size_zyx,
            coverage=None, max_blocks=_MAX_BLOCKS) -> Path:
    """Write a new packet, returning its absolute root only after publication.

    Supply a local .npy path, plain ndarray or trusted already-open ZYX provider.
    Bounds are half-open native voxel triples. Spacing is in micrometres.
    A provider requires coverage(lo, hi): 'stored' warrants an exact read,
    'empty' certifies zeros, anything else stops the job. Provider certificates
    skip reads. For dense inputs those certificates are checked against the data.
    See README.md for the required stationary snapshot and path contract.
    """
    if type(name) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}", name):
        raise ValueError("Expected the original safe ASCII volume name")
    start, stop = _triple(start, "start"), _triple(stop, "stop")
    spacing = _triple(voxel_size_zyx, "voxel_size_zyx", _spacing)
    limit = _integer(max_blocks)
    if not 1 <= limit <= _MAX_BLOCKS:
        raise ValueError("max_blocks must be in 1..4096")
    destination = os.fspath(destination)
    with ExitStack() as inputs:
        if isinstance(volume, (str, os.PathLike)):
            volume = inputs.enter_context(mapped_npy(volume))
        elif isinstance(volume, np.ndarray) and type(volume) is not np.ndarray:
            raise TypeError("Use a plain ndarray or pass the original .npy path")
        elif not callable(getattr(type(volume), "__getitem__", None)):
            raise TypeError("Expected an array with three-axis slicing")
        elif type(volume) is not np.ndarray and coverage is None:
            raise ValueError("Array-like providers require an explicit coverage callback")
        shape = _shape(volume)
        plan = list(_plan(shape, start, stop, coverage, limit))
        inventory = coverage if type(coverage) is _InventoryCoverage else None
        with packet(destination) as stage:
            runs, counts = _write_blocks(volume, plan, stage / "blocks", inventory)
            if _shape(volume) != shape:
                raise ValueError("Source shape changed during preparation")
            del volume
            inputs.close()  # Check the mapped file before writing either record.
            selection = dict(version=1, name=name, shape=shape, start=start, stop=stop,
                             voxelSizeUmZYX=spacing, **counts)
            write_new(stage / "selection.json", _json(selection))
            # At most 4096 runs of IDs below 2**36, well under the reader's caps.
            write_new(stage / "volume.json", _json(dict(name=name, shape=shape, emptyRuns=runs)))
    return Path(destination)
