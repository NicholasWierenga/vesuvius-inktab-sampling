# SPDX-License-Identifier: MIT
"""Join metadata from an externally verified, closed 49f2022 direct result.

Caller supplies independent receipt, deck and job digests. No files, deck or
source data are read. This cannot attest process exit or replace ray replay.
"""
from hashlib import sha256
import json
import re
from struct import pack


SOURCES = "49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134"
CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"


def _need(ok):
    if not ok:
        raise ValueError("direct geometry binding refused")


def _pin(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{64}", s) is not None


def _int(n, low, high):
    _need(type(n) is int and low <= n <= high)
    return n


def _sha(data):
    return sha256(data).hexdigest()


def _line(obj, sort=True):
    return (json.dumps(obj, sort_keys=sort, separators=(",", ":"),
                       ensure_ascii=False, allow_nan=False) + "\n").encode()


def _reject(_):
    raise ValueError("noninteger metadata")


def _parse(raw, sort):
    doc = json.loads(raw.decode(), parse_float=_reject, parse_constant=_reject)
    _need(type(doc) is dict and raw == _line(doc, sort))
    return doc


def _match(obj, **wanted):
    # JSON comparison distinguishes a boolean from an integer.
    _need(type(obj) is dict and _line({k: obj[k] for k in wanted}) == _line(wanted))


def _extent(n, start, size):
    _int(n, 2, 1048576)
    _int(size, 1, 1536)
    _int(start, 0, 20 * (n - 1) + 1 - size)
    left = min(start // 20, n - 2)
    return left, min((start + size - 1) // 20 + 2, n) - left


def _layout(q, grid):
    _need(list(q) == ("format shape target parent sign shift depth block coreSha256 "
                      "knotSha256 raysSha256 geometry keys depthMask").split())
    _match(q, format="ITD1-request-1", sign=1, shift=0, depth=17, block=64, coreSha256=CORE)
    dims, parent, box = q["shape"], q["parent"], q["target"]
    _need(type(dims) is list and len(dims) == 3 and all(_int(d, 1, 262144) for d in dims))
    _need(list(parent) == ["w", "h", "W", "H", "step"]
          and list(box) == ["x", "y", "width", "height"])
    w, h = parent["w"], parent["h"]
    x, y, width, height = box.values()
    left, cols = _extent(w, x, width)
    top, rows = _extent(h, y, height)
    _need(12*w*h <= 96 << 20)
    _match(parent, W=20*w-19, H=20*h-19, step=20)
    size = 24 * rows * cols
    _need(len(grid) == 64 + size and grid[:64] == pack(
        "<4s15I", b"SK20", 1, 20, 1, w, h, x, y, width, height, left, top, cols, rows, size, 0))

    sites = width * height
    active = _int(q["geometry"], 0, sites)
    keys, masks = q["keys"], q["depthMask"]
    _need(type(keys) is list and type(masks) is list
          and len(keys) == len(masks) <= min(6144, 8*active))
    previous, possible, runs = [], 0, 0
    for key, bits in zip(keys, masks):
        _need(type(key) is list and len(key) == 3)
        for k, n in zip(key, dims):
            _int(k, 0, (n-1)//64)
        _need(previous < key)
        previous = key
        possible |= _int(bits, 1, (1 << 17)-1)
        runs += _int((bits & ~(bits << 1)).bit_count(), 1, active)
    _need(runs <= 8 * active)
    return sites, possible


def _summary(v, q, deck, sites, possible, grid_bytes):
    box, active, count = q["target"], q["geometry"], len(q["keys"])
    shards = len({tuple(i//16 for i in key) for key in q["keys"]})
    sender = v["producer"]
    stored = _int(sender["stored"], 0, count)
    _need(shards <= 64 and sender["codec"] in ("raw", "vc-delta3d") and _pin(sender["packetSha256"]))
    _match(v, shards=shards, indexReadbackBytes=65540*shards)
    _match(sender, ok=True, protocol="IBP1", step=20, requestSha256=v["requestSha256"],
           shape=q["shape"], target=box, keys=count, fills=count-stored, shards=shards)
    _match(v["wire"], keys=count, stored=stored, fills=count-stored, packetSha256=sender["packetSha256"])
    pair = {k: v[k] for k in ("producer", "renderer", "wire", "product", "preboundPacket",
                              "indexSha256", "indexReadbackBytes")}
    _need(_line(v["pair"]) == _line(dict(pair, ok=True, sourceSha256=_sha(_line(sender)))))

    supported = _int(v["product"]["supported"], 0, active if stored else 0)
    size = 32 + 18 * sites
    _need(_line(v["product"]) == _line(dict(sha256=deck, bytes=size, supported=supported)))
    common = dict(format="ITD1", verified=True, **box, sign=1, shift=0, sites=sites, supported=supported)
    _match(v["renderer"], **common, complete=True, backend="direct", mode="fused", step=20,
           depth=17, threads=4, active=active, blocks=count, stored=stored, zeroBlocks=count-stored,
           knotBytes=grid_bytes, outputBytes=size)
    nz = v["readback"]["nonzero"]
    _need(type(nz) is list and len(nz) == 17 and
          sum(_int(n, 0, supported if possible & (1 << d) else 0) for d, n in enumerate(nz)) >= supported)
    _need(_line(v["readback"]) == _line(dict(**common, bytes=size, unsupported=sites-supported,
          raw_offset=32+sites, raw_bytes=17*sites, registration_compared=True,
          source_compared=False, nonzero=nz)))


def bind(receipt, request, grid, verified, deck, job):
    """Take three immutable byte strings and three trusted lowercase SHA-256 strings."""
    try:
        for raw, cap in ((receipt, 65536), (request, 1 << 21), (grid, 64+24*79**2)):
            _need(type(raw) is bytes and 0 < len(raw) <= cap)
        _need(all(map(_pin, (verified, deck, job))) and _sha(receipt) == verified)
        v = _parse(receipt, True)
        _need(v.keys() == set(("format complete mode jobSha256 sourcesSha256 coreSha256 "
             "buildSha256 requestSha256 gridSha256 meshRequestSha256 preboundPacket parent "
             "knotSha256 raysSha256 plan pack producer renderer wire pair readback product "
             "indexSha256 indexReadbackBytes shards").split()))
        _need(type(v["preboundPacket"]) is bool and all(_pin(v[k]) for k in
              ("meshRequestSha256", "buildSha256", "knotSha256", "raysSha256", "indexSha256")))
        _match(v, format="local-inspect-stream-v1", complete=True, mode="direct",
               sourcesSha256=SOURCES, coreSha256=CORE, jobSha256=job,
               requestSha256=_sha(request), gridSha256=_sha(grid))
        q = _parse(request, False)
        sites, possible = _layout(q, grid)
        _match(v, parent=q["parent"], raysSha256=q["raysSha256"], knotSha256=q["knotSha256"],
               plan=dict(ok=True, mode="plan", keys=len(q["keys"]), sites=sites,
                         geometry=q["geometry"], bytes=len(request)))
        _match(v["pack"], **q["target"], mode="pack", format="SK20", fullSource=True, step=20,
               sign=1, bytes=len(grid), sha256=v["gridSha256"], requestSha256=v["meshRequestSha256"],
               xyzBytes=12*q["parent"]["w"]*q["parent"]["h"])
        _summary(v, q, deck, sites, possible, len(grid))
        return v, q
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError, OverflowError):
        raise ValueError("direct geometry binding refused") from None
