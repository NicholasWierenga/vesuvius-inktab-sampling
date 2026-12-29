"""Admit two independently pinned headers of a stationary local Linux store.

For a raw control use one OME 0.5 spatial ZYX series, dataset 0 at unit
index scale, no zarr_transform. Level 0 is v3 uint8 fill 0, regular 1024^3
shards, default / keys, indexed 64^3 blocks with inner [{"name":"bytes"}]
and an end index of little-endian bytes followed by CRC32C.

The caller authenticates the store and its registration separately. Repeat
admission before accepting results. Header pins do not authenticate bodies.
"""

from contextlib import ExitStack
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys

from blocks import parse_layout
from blocks.decode import check_codecs
from local_ranges import _open, _stamp, _walk


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _snapshot(stack, base, parts):
    root = _walk(stack, base, parts)
    level = _walk(stack, root, ("0",))
    files = [os.stat("zarr.json", dir_fd=d, follow_symlinks=False) for d in (root, level)]
    _require(all(stat.S_ISREG(s.st_mode) and s.st_ino and s.st_nlink == 1
                 and 0 < s.st_size <= 1 << 20 for s in files), "Invalid header file")
    return (root, level), tuple(map(_stamp, (os.fstat(root), os.fstat(level), *files)))


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "Duplicate JSON key")
    return obj


def _invalid_number(_):
    raise ValueError("Non-finite JSON number")


def _document(stack, directory, stamp, pin):
    fd = _open(stack, "zarr.json", directory, False)
    info = os.fstat(fd)
    _require(_stamp(info) == stamp, "Header replaced")
    raw = os.pread(fd, info.st_size, 0)
    _require(len(raw) == info.st_size and _stamp(os.fstat(fd)) == stamp
             and sha256(raw).hexdigest() == pin, "Header changed or pin mismatch")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                      parse_float=Decimal, parse_constant=_invalid_number)


def _group(group, codec):
    _require(type(group["zarr_format"]) is int and group["zarr_format"] == 3
             and group["node_type"] == "group", "Expected a v3 group")
    attrs = group["attributes"]
    ome = attrs["ome"]
    series = ome["multiscales"]
    _require(ome["version"] == "0.5" and type(series) is list and len(series) == 1,
             "Expected one OME 0.5 multiscale")
    scale = series[0]
    _require([(a["name"], a["type"]) for a in scale["axes"]] ==
             [(axis, "space") for axis in "zyx"], "Expected spatial ZYX")
    datasets = scale["datasets"]
    _require(type(datasets) is list and datasets and datasets[0]["path"] == "0"
             and sum(d["path"] == "0" for d in datasets) == 1
             and scale.get("coordinateTransformations", []) == [], "Ambiguous level 0")
    transforms = datasets[0]["coordinateTransformations"]
    _require(transforms == [{"type": "scale", "scale": [1, 1, 1]}]
             and all(type(v) in (int, Decimal) for v in transforms[0]["scale"]),
             "Expected unit native scale")
    encoding = attrs.get("zarr_transform")
    if codec == "raw":
        _require(encoding is None, "Unexpected compression declaration")
        return
    _require(codec == "vc-delta3d" and encoding["vc_delta3d_version"] == "0.3.2"
             and type(encoding["chunk_size"]) is int and encoding["chunk_size"] == 64
             and type(encoding["shard_chunks"]) is int and encoding["shard_chunks"] == 16,
             "Expected VC-Delta3D 0.3.2")
    declared = encoding["level0_compressor"]
    _require(declared == {"id": "vc-delta3d", "predictor": "fast", "quant": 1}
             and type(declared["quant"]) is int, "Conflicting level-zero compressor")


def admit(root, *, name, shape, group_pin, array_pin):
    """Return (level directory, array metadata) without opening any shard."""
    path = Path(root)
    _require(sys.platform == "linux" and sys.byteorder == "little"
             and path.anchor == "/" and len(path.parts) > 1 and ".." not in path.parts
             and os.fspath(root) == str(path) and type(name) is str and name == path.name
             and not name.lower().endswith(".partial"), "Expected a direct local store")
    _require(type(shape) in (list, tuple) and len(shape) == 3
             and all(type(v) is int for v in shape), "Expected an integer ZYX shape")
    _require(all(type(p) is str and re.fullmatch("[0-9a-f]{64}", p)
                 for p in (group_pin, array_pin)), "Expected two lowercase SHA-256 pins")
    with ExitStack() as stack:
        base = _open(stack, "/", None, True)
        (store, level), before = _snapshot(stack, base, path.parts[1:])
        group = _document(stack, store, before[2], group_pin)
        meta = _document(stack, level, before[3], array_pin)
        layout = parse_layout(meta)
        _require(layout.shape == tuple(shape), "Level-zero shape mismatch")
        try:
            _group(group, check_codecs(layout.codecs))
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Malformed OME group") from exc
        _require(_snapshot(stack, base, path.parts[1:])[1] == before, "Store changed")
    return path / "0", meta