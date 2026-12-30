# SPDX-License-Identifier: MIT
"""Read-only joins for four externally checked 49f2022 direct-stream decks.

No file opens or application imports. The authority issuer must first verify
the installation, IBP1-build-v2, successful exits, empty diagnostics, complete
shutdown, original stream/check_result.py checks and the same immutable source
snapshot including stored bodies and known empties. Nothing in a tile receipt
establishes those conditions or physical registration on its own.
"""
from hashlib import sha256
import json
from math import prod
from pathlib import PurePosixPath
import re
from struct import pack
from zlib import crc32


CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
ENTRY = "ebc0936cc81056e3699d93d8873d0e83f0a4330c8db343f81913df813cedd0b7"
SOURCES = "49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134"
CHECKER = "a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1"
_IDS = ("TL", "TR", "BL", "BR")
_AXES = ("x", "y", "width", "height")


def _need(ok, reason):
    if not ok:
        raise ValueError("tile provenance: " + reason)


def _pin(s):
    _need(type(s) is str and re.fullmatch("[a-f0-9]{64}", s), "digest")
    return s


def _int(n, lo=0, hi=2**63-1):
    _need(type(n) is int and lo <= n <= hi, "integer or bound")
    return n


def _keys(doc, fields):
    _need(type(doc) is dict and doc.keys() == set(fields.split()), "field set")


def _sha(data):
    return sha256(data).hexdigest()


def _encode(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                       allow_nan=False) + "\n").encode("utf-8")


def _same(actual, expected, label):
    _need(_encode(actual) == _encode(expected), label)


def _parse(raw, *, canonical=False, cap=65536):
    def unique(entries):
        d = dict(entries)
        _need(len(d) == len(entries), "duplicate key")
        return d

    def reject(_):
        raise ValueError("tile provenance: non-integral JSON")

    _need(type(raw) is bytes and 0 < len(raw) <= cap, "record size")
    try:
        d = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                       parse_float=reject, parse_constant=reject)
        _need(type(d) is dict and (not canonical or raw == _encode(d)), "record encoding")
    except RecursionError:
        raise ValueError("tile provenance: record nesting") from None
    return d


def _authority(raw, pin):
    """Validate the trusted outer cover. A plan may require a midpoint cut."""
    _need(type(raw) is bytes and len(raw) <= 65536 and _sha(raw) == _pin(pin), "authority")
    auth = _parse(raw)
    _keys(auth, "format volumeSha256 parent target tiles")
    _need(auth["format"] == "mosaic-input-v1", "authority version")
    _pin(auth["volumeSha256"])
    parent, outer, tiles = auth["parent"], auth["target"], auth["tiles"]
    _keys(parent, "w h W H step")
    w, h = (_int(parent[k], 2, 1048576) for k in ("w", "h"))
    _need(12*w*h <= 96 << 20, "mesh size")
    _same(parent, dict(w=w, h=h, W=20*w-19, H=20*h-19, step=20), "parent")
    _keys(outer, "x y width height")
    _need(type(tiles) is list and len(tiles) == 4, "four tiles")
    for row in tiles:
        _keys(row, "target jobSha256 verifiedSha256 deckSha256")
        _keys(row["target"], "x y width height")
        for field in ("jobSha256", "verifiedSha256", "deckSha256"):
            _pin(row[field])
    for field in ("jobSha256", "verifiedSha256", "deckSha256"):
        _need(len({row[field] for row in tiles}) == 4, "repeated tile identity")
    split = []
    for bit, origin, length, extent in ((1, "x", "width", "W"), (2, "y", "height", "H")):
        span = _int(outer[length], 4, 3070)
        start = _int(outer[origin], 0, parent[extent]-span)
        stop = start + span
        cut = 1 + _int(tiles[bit]["target"][origin], start+1, stop-3)
        split.append(cut)
        for i, row in enumerate(tiles):
            left, right = (cut-1, stop) if i & bit else (start, cut+1)
            t = row["target"]
            _same([t[origin], t[length]], [left, _int(right-left, 3, 1536)], "cut")
    return auth, split


def _root(s):
    _need(type(s) is str and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", s), "path")
    p = PurePosixPath(s)
    _need(p.anchor == "/" and str(p) == s and len(p.parts) > 1 and ".." not in p.parts
          and not any(part.lower().endswith(".partial") for part in p.parts), "path spelling")
    return p


def _job(job, target):
    _keys(job, "format mode step sign shift meshPath meshSha256 groupPath group shape "
               "target buildSha256 packetSha256")
    _same([job[k] for k in ("format", "mode", "step", "sign", "shift", "target")],
          ["local-inspect-v1", "direct", 20, 1, 0, target], "registered job")
    _pin(job["buildSha256"])
    if job["packetSha256"] is not None:
        _pin(job["packetSha256"])
    xyz, ct = _root(job["meshPath"]), _root(job["groupPath"])
    _need(not xyz.is_relative_to(ct) and not ct.is_relative_to(xyz), "nested source roots")
    _keys(job["meshSha256"], "meta.json x.tif y.tif z.tif")
    for digest in job["meshSha256"].values():
        _pin(digest)
    shape, g = job["shape"], job["group"]
    _need(type(shape) is list and len(shape) == 3, "ZYX")
    for extent in shape:
        _int(extent, 1, 262144)
    _keys(g, "name groupSha256 arraySha256 codec")
    _need(g["name"] == ct.name and g["codec"] in ("raw", "vc-delta3d"), "volume")
    identity = ["ct1", ct.name, shape, _pin(g["groupSha256"]), _pin(g["arraySha256"])]
    base = {k: v for k, v in job.items() if k not in ("target", "packetSha256")}
    return _sha(_encode(base)), _sha(_encode(identity)[:-1])


def _transport(doc, v, binding, active):
    s, g = v["producer"], doc["group"]
    shape, t = doc["shape"], doc["target"]
    limit = prod((a+63)//64 for a in shape)
    n = _int(s["keys"], 0, min(8*active, 6144, limit))
    m = _int(s["stored"], 0, n)
    outer = prod((a+1023)//1024 for a in shape)
    count = _int(s["shards"], (n+4095)//4096, min(n, 64, outer))
    min_reads = max((m+4095)//4096, count-(n-m))
    reads = _int(s["bodyReads"], min_reads, m)
    body = _int(s["bodyBytes"], 8*m, min(3 << 30, 1179648*m, 2000000*reads))
    if g["codec"] == "raw":
        _need(body == m*262144 and 7*reads >= m, "raw spans")

    # A listing line has 1..4 decimal digits per index. Stored rows
    # repeat all three indices in the file name. The empty list is LF.
    order, seq = s["canonicalOrder"], _pin(s["ordinalSha256"])
    _need(type(order) is bool and (order or m > 1), "delivery order")
    wire = dict(keys=n, stored=m, fills=n-m, ordinalSha256=seq, canonicalOrder=order,
                listBytes=_int(s["listBytes"], max(1, 8*(m+n)), max(1, 17*(m+n))),
                listSha256=_pin(s["listSha256"]), packetSha256=_pin(s["packetSha256"]),
                cubeBytes=m*262144, wireBytes=44+8*n+262148*m,
                wireSha256=_pin(s["wireSha256"]))
    _same(v["wire"], wire, "wire")
    if not m:
        _need(seq == _sha(b"") and s["packetSha256"] == s["listSha256"], "fill list")
    elif m == n:
        ascending = _sha(b"".join(i.to_bytes(4, "little") for i in range(n)))
        _need(order == (seq == ascending), "dense sequence")
    index = _pin(v["indexSha256"])
    if not n:
        header = pack("<4s8I", b"IBP1", *shape, *(t[k] for k in _AXES), 0)
        digest = _sha(header + pack("<4sI", b"DONE", crc32(header)))
        _need(index == _sha(b"") and s["listSha256"] == _sha(b"\n")
              and s["wireSha256"] == digest, "empty stream")
    _need(doc["packetSha256"] in (None, wire["packetSha256"]), "prebound packet")
    _same(s, dict(ok=True, protocol="IBP1", step=20, shape=shape, target=t,
                  bindingSha256=binding, requestSha256=_pin(v["requestSha256"]),
                  codec=g["codec"], groupSha256=g["groupSha256"], arraySha256=g["arraySha256"],
                  bodyBytes=body, bodyReads=reads, shardReads=count+reads, shards=count,
                  indexBytes=65540*count, **wire), "producer")
    _same([v["shards"], v["indexReadbackBytes"]], [count, 65540*count], "index readback")
    _same(v["pair"], dict(ok=True, producer=s, sourceSha256=_sha(_encode(s)),
                          renderer=v["renderer"], product=v["product"], wire=wire,
                          indexSha256=index, indexReadbackBytes=count*65540,
                          preboundPacket=doc["packetSha256"] is not None), "pair receipt")
    # Repeated lists select identical blocks and flags. The wire header
    # includes the region, so do not require its digest to match.
    return (s["listSha256"], (index, count, n, m, reads, body, seq, order,
                              s["listBytes"], s["packetSha256"]))


def _clock(d, fields):
    parts = {key: _int(d[key]) for key in fields.split()}
    return dict(**parts, totalNs=sum(parts.values()))


def _grid(doc, v, p):
    t, w, h = doc["target"], p["w"], p["h"]
    req = dict(kind="mesh", sha256=doc["meshSha256"], w=w, h=h, sign=1, step=20, **t)
    req_id = _sha(_encode(req))
    _need(v["meshRequestSha256"] == req_id, "mesh request")

    # The last parent site uses the preceding pair of knots.
    def width(k, a, n):
        return min(k-2, (a+n-1)//20) - min(k-2, a//20) + 2

    size = 64 + 24*width(w, t["x"], t["width"])*width(h, t["y"], t["height"])
    rec = v["pack"]
    times = _clock(rec, "registrationAndCoreNs readAndDecodeNs sheetAndPackNs hashWriteCloseNs")
    _need(times["totalNs"] < 2**53, "pack duration")
    _same(rec, dict(mode="pack", format="SK20", fullSource=True, step=20, sign=1, **t,
                    sourceBytes=_int(rec["sourceBytes"], 1, 96 << 20), xyzBytes=12*w*h,
                    bytes=size, sha256=_pin(v["gridSha256"]), requestSha256=req_id, **times),
          "SK20 pack")
    return size


def _delivery(v, row, deck, sites, active, grid_bytes):
    t, s, r = row["target"], v["producer"], v["renderer"]
    n, m = s["keys"], s["stored"]
    count = _int(deck["supported"], 0, active if m else 0)
    product = dict(sha256=row["deckSha256"], bytes=32+18*sites, supported=count)
    _same(deck, dict(**product, target=t, sign=1, shift=0), "held deck")
    _same(v["product"], product, "product")
    single = _int(r["singleCubeRays"], 0, active)
    edge = _int(r["boundarySamples"], 0, 17*(active-single))
    if n == 0 or min(s["shape"]) == 1:
        _need(edge == 17*active, "empty sampling domain")
    times = _clock(r, "knotsNs blocksNs prepareNs sampleNs sealNs publishNs")
    _int(times["totalNs"], 1)
    base = dict(format="ITD1", verified=True, sign=1, shift=0, sites=sites, supported=count, **t)
    _same(r, dict(**base, complete=True, mode="fused", backend="direct", threads=4,
                  depth=17, step=20, active=active, singleCubeRays=single, boundarySamples=edge,
                  stored=m, blocks=n, zeroBlocks=n-m, blockBytes=m*262144, arenaBytes=m*262144,
                  knotBytes=grid_bytes, directoryBytes=16 << (max(2, 2*n)-1).bit_length(),
                  outputBytes=product["bytes"], crc32=_int(r["crc32"], 0, 0xffffffff),
                  validityCrc32=_int(r["validityCrc32"], 0, 0xffffffff),
                  loadNs=times["knotsNs"]+times["blocksNs"], **times), "direct renderer")
    counts = v["readback"]["nonzero"]
    _need(type(counts) is list and len(counts) == 17
          and sum(_int(i, 0, count) for i in counts) >= count, "signed depth counts")
    _same(v["readback"], dict(**base, registration_compared=True, source_compared=False,
                              bytes=product["bytes"], raw_offset=32+sites, raw_bytes=17*sites,
                              unsupported=sites-count, nonzero=counts), "readback")


def _tile(row, item, parent):
    _keys(item, "id job verified deck")
    doc, v = _parse(item["job"]), _parse(item["verified"], canonical=True)
    _need(_sha(item["job"]) == row["jobSha256"] and
          _sha(item["verified"]) == row["verifiedSha256"], "tile identity")
    _keys(v, "format complete mode jobSha256 sourcesSha256 coreSha256 buildSha256 "
             "requestSha256 gridSha256 meshRequestSha256 preboundPacket parent "
             "knotSha256 raysSha256 plan pack producer renderer wire pair readback "
             "product shards indexSha256 indexReadbackBytes")
    t = row["target"]
    common, binding = _job(doc, t)
    bound = doc["packetSha256"] is not None
    _need(v["sourcesSha256"] == SOURCES, "sourcesSha256")
    _need(v["format"] == "local-inspect-stream-v1" and v["complete"] is True
          and v["mode"] == "direct" and v["coreSha256"] == CORE
          and v["jobSha256"] == row["jobSha256"] and v["preboundPacket"] is bound
          and v["buildSha256"] == doc["buildSha256"], "direct receipt")
    _same(v["parent"], parent, "parent")
    _pin(v["raysSha256"])
    _pin(v["knotSha256"])
    sites = t["width"] * t["height"]
    q = v["plan"]
    active = _int(q["geometry"], 0, sites)
    listing, ledger = _transport(doc, v, binding, active)
    _same(q, dict(ok=True, mode="plan", geometry=active, sites=sites,
                  bytes=_int(q["bytes"], 1, 1 << 21), keys=v["producer"]["keys"]), "plan")
    size = _grid(doc, v, parent)
    _delivery(v, row, item["deck"], sites, active, size)
    facts = dict(sourceSha256=common, bindingSha256=binding, shape=doc["shape"],
                 buildSha256=doc["buildSha256"], preboundPacket=bound,
                 sourceBytes=v["pack"]["sourceBytes"])
    witness = dict(id=item["id"], **row, requestSha256=v["requestSha256"],
                   packetSha256=v["producer"]["packetSha256"])
    return facts, witness, listing, ledger


def admit(manifest_bytes, manifest_sha256, records):
    """Join the independently pinned authority to four held deliveries.

    Each TL/TR/BL/BR record supplies id, exact job and verified bytes, and
    deck facts (sha256, bytes, supported, sign, shift, target). The opener
    verifies the held deck, CRC, per-plane counts and all overlapping pixels.
    The caller compares the immutable snapshot commitment to its trusted
    plan. An observed unbound packet digest is not a freshness guarantee.
    """
    auth, split = _authority(manifest_bytes, manifest_sha256)
    _need(type(records) in (list, tuple) and len(records) == 4, "four records")
    first, tiles, seen = None, [], {}
    try:
        for ident, row, item in zip(_IDS, auth["tiles"], records, strict=True):
            fields, tile, key, info = _tile(row, item, auth["parent"])
            _need(tile["id"] == ident, "tile order")
            _same(seen.setdefault(key, info), info, "inconsistent repeated selection")
            if first is None:
                first = fields
            else:
                _same(first, fields, "inconsistent registration or packet policy")
            tiles.append(tile)
    except (TypeError, KeyError, IndexError, RecursionError, OverflowError) as ex:
        raise ValueError("tile provenance: malformed record") from ex
    runtime = dict(mode="direct", step=20, sign=1, shift=0, depth=17, overlap=2,
                   coreSha256=CORE, entrySha256=ENTRY, sourcesSha256=SOURCES,
                   checkerSha256=CHECKER)
    return dict(parent=auth["parent"], target=auth["target"], split=split,
                snapshotSha256=auth["volumeSha256"], manifestSha256=manifest_sha256,
                runtime=runtime, tiles=tiles, **first)
