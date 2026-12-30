# SPDX-License-Identifier: MIT
"""Bind four direct inspection jobs to one independently pinned request.

The caller authenticates the immutable CT snapshot, including cube contents
and known-empty declarations. No mesh, packet or volume is opened here.
"""
from hashlib import sha256
import json
import re

if __package__:
    from . import geometry, jobs
else:
    import geometry
    import jobs


# The released manifest covers 89 runtime files, including the entry.
# The independent checker sits outside it. The job pins the native build.
_RUNTIME = dict(
    mode="direct", step=20, sign=1, shift=0, depth=17, overlap=2,
    coreSha256="b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af",
    entrySha256="ebc0936cc81056e3699d93d8873d0e83f0a4330c8db343f81913df813cedd0b7",
    sourcesSha256="49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134",
    checkerSha256="a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1",
)
_XYWH = ("x", "y", "width", "height")


def encode(obj):
    """Canonical job and plan bytes, including the single final LF."""
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _pin(text):
    return type(text) is str and re.fullmatch("[0-9a-f]{64}", text) is not None


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate key")
    return obj


def _reject(_):
    raise ValueError("expected an integer")


def plan(raw_request: bytes, expected_sha256: str):
    """Return (path-free plan, ordered tuple of (job bytes, SHA-256) pairs)."""
    if (type(raw_request) is not bytes or not 0 < len(raw_request) <= 65536
            or not _pin(expected_sha256) or sha256(raw_request).hexdigest() != expected_sha256):
        raise ValueError("expected a bounded request with its trusted SHA-256")
    try:
        doc = json.loads(raw_request.decode("utf-8"), object_pairs_hook=_unique,
                         parse_float=_reject, parse_constant=_reject)
        if (type(doc) is not dict or doc.keys() != {"format", "parent", "ctSha256", "job", "packetSha256"}
                or doc["format"] != "inktab-tiler-v1" or not _pin(doc["ctSha256"])):
            raise ValueError
        parent, template, pins = doc["parent"], doc["job"], doc["packetSha256"]
        if (type(parent) is not dict or parent.keys() != {"w", "h"}
                or any(type(n) is not int or not 2 <= n <= 1048576 for n in parent.values())
                or type(template) is not dict or template["mode"] != "direct"
                or template["packetSha256"] is not None
                or type(pins) is not list or len(pins) != 4
                or not (all(p is None for p in pins) or all(map(_pin, pins)))):
            raise ValueError
        target = template["target"]
        if type(target) is not dict or target.keys() != set(_XYWH):
            raise ValueError
        width, height = (1 + 20 * (parent[k] - 1) for k in ("w", "h"))
        boxes = geometry.split4(*(target[k] for k in _XYWH), width, height)
        records = jobs.build(template, boxes, parent=parent, packet_pins=pins)
        common = {k: v for k, v in template.items() if k not in ("target", "packetSha256")}
        tiles = []
        for name, box, pin, (raw, digest) in zip(("nw", "ne", "sw", "se"), boxes, pins,
                                                 records, strict=True):
            roi = dict(zip(_XYWH, box, strict=True))
            if (raw != encode(dict(common, target=roi, packetSha256=pin))
                    or digest != sha256(raw).hexdigest()):
                raise ValueError
            tiles.append(dict(name=name, target=roi, jobSha256=digest, packetSha256=pin))
        result = dict(format="inktab-plan-v1", requestSha256=expected_sha256,
                      parent=dict(parent, W=width, H=height, step=20),
                      target=target, ctSha256=doc["ctSha256"],
                      sourceSha256=sha256(encode(common)).hexdigest(),
                      runtime=dict(_RUNTIME), tiles=tiles)
        return result, records
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise ValueError("invalid four-region inspection request") from None
