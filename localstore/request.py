# SPDX-License-Identifier: MIT
"""Validate the private request emitted by desktop/cli.mjs plan."""
import hashlib
import json
import re

MAX_BYTES = 1 << 21
_CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
_FIELDS = ("format shape target parent sign shift depth block "
           "coreSha256 knotSha256 raysSha256 geometry keys depthMask").split()


def _check(ok):
    if not ok:
        raise ValueError("invalid desktop request")


def _numbers(obj, fields):
    _check(type(obj) is dict and list(obj) == fields.split())
    _check(all(type(v) is int for v in obj.values()))
    return obj.values()


def parse(raw: bytes, pin: str) -> dict:
    """Require an independent whole-file digest. Desktop render rechecks the rays."""
    _check(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    _check(type(pin) is str and hashlib.sha256(raw).hexdigest() == pin)
    try:
        text = raw.decode("ascii")
        doc = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("invalid desktop request JSON") from None

    _check(type(doc) is dict and list(doc) == _FIELDS)
    _check(doc["format"] == "ITD1-request-1" and doc["coreSha256"] == _CORE)
    for field in ("knotSha256", "raysSha256"):
        _check(type(doc[field]) is str and re.fullmatch("[0-9a-f]{64}", doc[field]))
    for field, value in (("sign", 1), ("shift", 0), ("depth", 17), ("block", 64)):
        _check(type(doc[field]) is int and doc[field] == value)

    shape = doc["shape"]
    _check(type(shape) is list and len(shape) == 3)
    _check(all(type(n) is int and 1 <= n <= 262144 for n in shape))
    w, h, W, H, step = _numbers(doc["parent"], "w h W H step")
    _check(2 <= w <= 1048576 and 2 <= h <= 1048576 and 1 <= step <= 64)
    _check(W == 1 + (w - 1) * step and H == 1 + (h - 1) * step)
    x, y, width, height = _numbers(doc["target"], "x y width height")
    _check(1 <= width <= 2048 and 1 <= height <= 2048)
    _check(0 <= x <= W - width and 0 <= y <= H - height)

    geometry, keys, masks = doc["geometry"], doc["keys"], doc["depthMask"]
    _check(type(geometry) is int and 0 <= geometry <= width * height)
    _check(type(keys) is list and type(masks) is list)
    _check(len(keys) == len(masks) <= min(65536, 8 * geometry))
    # A ray may miss the volume. Otherwise it visits at most two blocks
    # per axis, contributing one contiguous depth interval per visited key.
    runs = 0
    previous = None
    for key, mask in zip(keys, masks):
        _check(type(key) is list and len(key) == 3)
        _check(all(type(i) is int and 0 <= i * 64 < n for i, n in zip(key, shape)))
        _check(previous is None or previous < key)
        previous = key
        _check(type(mask) is int and 0 < mask < 1 << 17)
        count = (mask & ~(mask << 1)).bit_count()
        _check(count <= geometry)
        runs += count
    _check(runs <= 8 * geometry)

    # All accepted fields are ASCII strings, bounded integers or containers.
    # Round-tripping also rejects duplicate keys, escapes, -0 and extra space.
    _check(text == json.dumps(doc, separators=(",", ":")) + "\n")
    return doc
