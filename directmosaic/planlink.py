# SPDX-License-Identifier: MIT
"""Bind an authenticated direct tiler plan to an admitted four-tile mosaic.

First check the plan against its original request and jobs, independently
verify the runtime, source snapshot and completed jobs, and call provenance.admit
on these records. This in-memory join cannot establish those facts on its own.
"""
from hashlib import sha256
import json
import re


# Public 49f2022ce20635f728409925c51a5271702af093. Respectively workflow
# contract CORE, entry/run.py, stream/SOURCES.json and stream/check_result.py.
_RUNTIME = dict(
    mode="direct", step=20, sign=1, shift=0, depth=17, overlap=2,
    coreSha256="b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af",
    entrySha256="ebc0936cc81056e3699d93d8873d0e83f0a4330c8db343f81913df813cedd0b7",
    sourcesSha256="49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134",
    checkerSha256="a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1",
)
_ORDER = (("nw", "TL"), ("ne", "TR"), ("sw", "BL"), ("se", "BR"))


def _need(ok, label):
    if not ok:
        raise ValueError("mosaic plan link: " + label)


def _pin(value):
    _need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "digest")
    return value


def _encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _noninteger(_):
    raise ValueError("mosaic plan link: nonintegral number")


def _read(raw, digest):
    _need(type(raw) is bytes and 0 < len(raw) <= 65536
          and sha256(raw).hexdigest() == _pin(digest), "document binding")
    doc = json.loads(raw.decode("utf-8"), parse_float=_noninteger, parse_constant=_noninteger)
    # Exact re-encoding rules out duplicate keys, alternate framing and BOMs.
    _need(type(doc) is dict and _encode(doc) == raw, "document encoding")
    return doc


def _same(actual, expected, field):
    _need(_encode(actual) == _encode(expected), field)


def _match(obj, **claims):
    for key, expected in claims.items():
        _same(obj[key], expected, key)


def _boxes(parent, target, split):
    w, h = parent["w"], parent["h"]
    _need(type(w) is int and type(h) is int and 2 <= min(w, h)
          and max(w, h) <= 1048576 and 12*w*h <= 96 << 20, "parent knots")
    _same(parent, dict(w=w, h=h, W=20*w-19, H=20*h-19, step=20), "parent axes")
    x, y, a, b = (target[k] for k in ("x", "y", "width", "height"))
    _need(len(target) == 4 and all(type(n) is int for n in (x, y, a, b))
          and 4 <= min(a, b) and max(a, b) <= 3070 and 0 <= x <= parent["W"]-a
          and 0 <= y <= parent["H"]-b, "parent cutout")
    sx, sy = x+a//2, y+b//2
    _same(split, [sx, sy], "tiler midpoint")
    return [dict(x=l, y=t, width=r-l, height=end-t)
            for t, end in ((y, sy+1), (sy-1, y+b))
            for l, r in ((x, sx+1), (sx-1, x+a))]


def _link(plan, group, records):
    _need(plan.keys() == {"format", "requestSha256", "runtime", "ctSha256",
                         "parent", "target", "sourceSha256", "tiles"}
          and plan["format"] == "inktab-plan-v1", "plan schema")
    source = _pin(group["sourceSha256"])
    _match(plan, runtime=_RUNTIME, sourceSha256=source, ctSha256=_pin(group["snapshotSha256"]),
           parent=group["parent"], target=group["target"])
    _same(group["runtime"], _RUNTIME, "mosaic runtime")
    bound = group["preboundPacket"]
    _need(type(bound) is bool, "packet policy")
    boxes = _boxes(plan["parent"], plan["target"], group["split"])
    _need(type(records) in (tuple, list) and len(records) == 4 and
          all(type(g["tiles"]) is list and len(g["tiles"]) == 4 for g in (group, plan)),
          "tile count")
    for i, (name, ident) in enumerate(_ORDER):
        witness, record, box = group["tiles"][i], records[i], boxes[i]
        _match(witness, id=ident, target=box)
        _match(record, id=ident)
        job_id, packet = _pin(witness["jobSha256"]), _pin(witness["packetSha256"])
        # An observed packet digest does not imply a prior declaration.
        declared = packet if bound else None
        _same(plan["tiles"][i], dict(name=name, target=box, jobSha256=job_id,
                                     packetSha256=declared), "job order, target or declared packet")
        job = _read(record["job"], job_id)
        _match(job, format="local-inspect-v1", mode="direct", step=20, sign=1, shift=0,
               target=box, packetSha256=declared)
        common = {k: v for k, v in job.items() if k not in ("target", "packetSha256")}
        _need(sha256(_encode(common)).hexdigest() == source, "common source")
        receipt = _read(record["verified"], witness["verifiedSha256"])
        _match(receipt, format="local-inspect-stream-v1", complete=True, mode="direct",
               jobSha256=job_id, parent=plan["parent"], buildSha256=_pin(job["buildSha256"]),
               requestSha256=_pin(witness["requestSha256"]), preboundPacket=bound,
               sourcesSha256=_RUNTIME["sourcesSha256"], coreSha256=_RUNTIME["coreSha256"])
        _match(receipt["producer"], target=box, packetSha256=packet)
        deck = record["deck"]
        _match(deck, sha256=_pin(witness["deckSha256"]), target=box, sign=1, shift=0)
        _match(receipt["product"], sha256=deck["sha256"], bytes=deck["bytes"],
               supported=deck["supported"])


def check(plan_bytes, plan_sha256, provenance_record, records):
    """Return path-free facts. requestSha256 names the original tiler request."""
    try:
        plan = _read(plan_bytes, plan_sha256)
        _link(plan, provenance_record, records)
        return dict(linked=True, planSha256=plan_sha256, requestSha256=_pin(plan["requestSha256"]),
                    manifestSha256=_pin(provenance_record["manifestSha256"]),
                    snapshotSha256=plan["ctSha256"], sourceSha256=plan["sourceSha256"],
                    preboundPacket=provenance_record["preboundPacket"], tiles=4)
    except (KeyError, IndexError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("mosaic plan link: malformed record") from exc
