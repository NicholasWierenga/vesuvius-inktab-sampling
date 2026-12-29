# SPDX-License-Identifier: MIT
"""Check the closed pair's commitments before independent deck and index checks."""
from hashlib import sha256
import json
import re
from struct import pack
from zlib import crc32


_PAIR = set("ok producer renderer wire sourceSha256 indexSha256 indexReadbackBytes "
            "preboundPacket product".split())
_WIRE = "keys stored fills listBytes listSha256 cubeBytes packetSha256 wireBytes wireSha256 ordinalSha256 canonicalOrder".split()
_COUNTS = set("step keys shards indexBytes bodyReads bodyBytes shardReads stored fills "
              "listBytes cubeBytes wireBytes".split())
_PINS = set("requestSha256 groupSha256 arraySha256 bindingSha256 listSha256 "
            "packetSha256 wireSha256 ordinalSha256".split())
_FIELDS = _COUNTS | _PINS | {"ok", "protocol", "shape", "target", "codec", "canonicalOrder"}
_CUBE = 64 ** 3


def _check(ok):
    if not ok:
        raise ValueError("IBP1 receipt mismatch")


def _pin(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{64}", s) is not None


def _json(value, *, sort=True):
    return json.dumps(value, sort_keys=sort, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha(data):
    return sha256(data).hexdigest()


def _declarations(s, keys):
    """Mixed lists require the separate index check. Pure tables are recoverable."""
    m = s["stored"]
    _check(m >= 2 or s["canonicalOrder"])
    if 0 < m < len(keys):
        # Each stored filename replaces a single '-'. Bound its added length
        # without inferring which slots were sparse from the ordinal hash.
        lengths = [len(f"{z} {y} {x}") for z, y, x in keys]
        base = sum(lengths) + 3 * len(keys)
        _check(base + m * (min(lengths) + 3) <= s["listBytes"]
               <= base + m * (max(lengths) + 3))
        return
    listing = bytearray()
    for z, y, x in keys:
        name = f"{z}.{y}.{x}.raw" if m else "-"
        listing.extend(f"{z} {y} {x} {name}\n".encode("ascii"))
    if not listing:
        listing.extend(b"\n")
    _check(s["listBytes"] == len(listing) and s["listSha256"] == _sha(listing))
    ordinal = _sha(b"".join(pack("<I", i) for i in range(m)))
    _check(s["canonicalOrder"] == (s["ordinalSha256"] == ordinal))
    if not m:
        target = s["target"]
        xywh = (target[k] for k in ("x", "y", "width", "height"))
        table = pack("<4s8I", b"IBP1", *s["shape"], *xywh, len(keys))
        table += b"".join(pack("<4H", *row, 0) for row in keys)
        _check(s["packetSha256"] == s["listSha256"]
               and s["wireSha256"] == _sha(table + pack("<4sI", b"DONE", crc32(table))))


def validate_pair(admission, plan, paired, sidecar_bytes):
    """Consume the parsed job, fresh ordered plan and clean consumer reply.

    Returns the producer summary for Station.finish. Its index digest must
    still match paired["indexSha256"]. The wire was observed by the consumer.
    """
    _check(type(paired) is dict and paired.keys() == _PAIR and paired["ok"] is True)
    s, doc, q = paired["producer"], admission.doc, plan["request"]
    _check(type(s) is dict and s.keys() == _FIELDS and s["ok"] is True
           and s["protocol"] == "IBP1" and type(s["canonicalOrder"]) is bool
           and type(s["shape"]) is list and type(s["target"]) is dict
           and type(s["codec"]) is str and type(paired["wire"]) is dict
           and all(type(s[k]) is int and s[k] >= 0 for k in _COUNTS)
           and all(_pin(s[k]) for k in _PINS))
    _check(type(sidecar_bytes) is bytes and len(sidecar_bytes) <= 65536
           and sidecar_bytes == _json(s) + b"\n"
           and paired["sourceSha256"] == _sha(sidecar_bytes)
           and _json(paired["wire"]) == _json({k: s[k] for k in _WIRE}))
    g, expected = doc["group"], doc["packetSha256"]
    identity = ["ct1", g["name"], doc["shape"], g["groupSha256"], g["arraySha256"]]
    _check(s["requestSha256"] == plan["requestSha256"] == _sha(_json(q, sort=False) + b"\n")
           and s["bindingSha256"] == _sha(_json(identity))
           and all(s[k] == g[k] for k in ("groupSha256", "arraySha256", "codec"))
           and all(_json(s[k]) == _json(doc[k]) == _json(q[k]) for k in ("shape", "target"))
           and s["step"] == q["parent"]["step"] == 20
           and paired["preboundPacket"] is (expected is not None)
           and (expected is None or expected == s["packetSha256"]))

    keys, active = q["keys"], q["geometry"]
    n, m, reads, size = s["keys"], s["stored"], s["bodyReads"], s["bodyBytes"]
    _check(type(active) is int and 0 <= active <= admission.sites
           and n == len(keys) == m + s["fills"] <= min(6144, 8 * active))
    shards = len({(z // 16, y // 16, x // 16) for z, y, x in keys})
    _check(shards == s["shards"] <= 64 and s["indexBytes"] == 65540 * shards
           and type(paired["indexReadbackBytes"]) is int
           and paired["indexReadbackBytes"] == s["indexBytes"] and _pin(paired["indexSha256"])
           and (shards or paired["indexSha256"] == _sha(b""))
           and s["shardReads"] == shards + reads and reads <= m
           and size <= min(3 << 30, reads * 2000000) and s["cubeBytes"] == m * _CUBE
           and s["wireBytes"] == 44 + 8 * n + (4 + _CUBE) * m)
    if s["codec"] == "raw":
        _check(size == m * _CUBE and m <= 7 * reads)
    else:
        _check(s["codec"] == "vc-delta3d" and 8 * m <= size <= 1179648 * m)
    _declarations(s, keys)

    product, renderer = paired["product"], paired["renderer"]
    _check(type(product) is dict and product.keys() == {"sha256", "bytes", "supported"}
           and _pin(product["sha256"]) and type(product["bytes"]) is int
           and product["bytes"] == 32 + 18 * admission.sites
           and type(product["supported"]) is int
           and 0 <= product["supported"] <= (active if m else 0))
    match = dict(sites=admission.sites, blocks=n, stored=m, zeroBlocks=n-m,
                 blockBytes=m*_CUBE, active=active, outputBytes=product["bytes"],
                 supported=product["supported"])
    _check(type(renderer) is dict and all(type(renderer.get(k)) is int
           and renderer[k] == v for k, v in match.items()))
    return s
