# SPDX-License-Identifier: MIT
"""Map trusted direct-stream stdout captures to one canonical mosaic authority.

This pure adapter has no file, runner or producer dependencies. It cannot
establish process closure, verify a live installation, check the stored
artifacts or infer which job produced a capture. Use only after independent
job, source, snapshot and checker admission. Keep the plan and captures.
"""
from hashlib import sha256
import json
import re


_ORDER = ("nw", "ne", "sw", "se")
_RUNTIME = dict(
    mode="direct", step=20, sign=1, shift=0, depth=17, overlap=2,
    coreSha256="b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af",
    entrySha256="ebc0936cc81056e3699d93d8873d0e83f0a4330c8db343f81913df813cedd0b7",
    sourcesSha256="49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134",
    checkerSha256="a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1",
)


def _need(ok, what):
    if not ok:
        raise ValueError("direct terminal: " + what)


def _pin(value):
    _need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "digest")
    return value


def _fields(obj, fields):
    _need(type(obj) is dict and obj.keys() == set(fields.split()), "record fields")


def _encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _no_floats(_):
    raise ValueError("direct terminal: nonintegral number")


def _parse(raw, pin, cap):
    _need(type(raw) is bytes and 0 < len(raw) <= cap
          and sha256(raw).hexdigest() == _pin(pin), "byte binding")
    return _document(raw, cap)


def _document(raw, cap):
    _need(type(raw) is bytes and 0 < len(raw) <= cap, "record length")
    try:
        doc = json.loads(raw.decode("utf-8"), parse_constant=_no_floats,
                         parse_float=_no_floats)
        # Canonical equality also rejects duplicate members and extra lines.
        _need(type(doc) is dict and _encode(doc) == raw, "canonical JSON")
    except (ValueError, RecursionError) as exc:
        raise ValueError("direct terminal: invalid canonical document") from exc
    return doc


def _targets(parent, box):
    _fields(parent, "w h W H step")
    _fields(box, "x y width height")
    _need(all(type(n) is int for n in (*parent.values(), *box.values())), "integer axes")
    w, h = parent["w"], parent["h"]
    width, height = parent["W"], parent["H"]
    _need(2 <= min(w, h) and max(w, h) <= 1048576 and 12*w*h <= 96 << 20
          and (width, height, parent["step"]) == (20*w-19, 20*h-19, 20), "parent")
    x, y, dx, dy = (box[k] for k in ("x", "y", "width", "height"))
    _need(4 <= min(dx, dy) and max(dx, dy) <= 3070
          and 0 <= x <= width-dx and 0 <= y <= height-dy, "cutout")
    # Two common rows and columns. Odd extra pixels stay east and south.
    mx, my = x + dx//2, y + dy//2
    return [dict(x=a, y=b, width=c-a, height=d-b)
            for b, d in ((y, my+1), (my-1, y+dy))
            for a, c in ((x, mx+1), (mx-1, x+dx))]


def _plan(raw, pin):
    doc = _parse(raw, pin, 65536)
    _fields(doc, "format requestSha256 parent target ctSha256 sourceSha256 runtime tiles")
    _need(doc["format"] == "inktab-plan-v1" and _encode(doc["runtime"]) == _encode(_RUNTIME),
          "direct 49f2022 profile")
    for field in ("requestSha256", "ctSha256", "sourceSha256"):
        _pin(doc[field])
    boxes = _targets(doc["parent"], doc["target"])
    tiles = doc["tiles"]
    _need(type(tiles) is list and len(tiles) == 4, "four tiles")
    for tile, name, box in zip(tiles, _ORDER, boxes, strict=True):
        _fields(tile, "name target jobSha256 packetSha256")
        _need(tile["name"] == name and _encode(tile["target"]) == _encode(box),
              "position or registration")
        _pin(tile["jobSha256"])
        if tile["packetSha256"] is not None:
            _pin(tile["packetSha256"])
    _need(sum(t["packetSha256"] is None for t in tiles) in (0, 4), "mixed packet policy")
    _need(len({t["jobSha256"] for t in tiles}) == 4, "duplicate job")
    return doc


def _tile(tile, raw, digest):
    msg = _parse(raw, digest, 8192)
    _fields(msg, "complete mode verifiedSha256 deckSha256 bytes supported")
    target = tile["target"]
    sites = target["width"] * target["height"]
    _need(msg["complete"] is True and msg["mode"] == "direct"
          and type(msg["bytes"]) is int and msg["bytes"] == 32 + 18*sites
          and type(msg["supported"]) is int and 0 <= msg["supported"] <= sites,
          "incomplete or inconsistent direct reply")
    return dict(target=target, jobSha256=tile["jobSha256"],
                verifiedSha256=_pin(msg["verifiedSha256"]), deckSha256=_pin(msg["deckSha256"]))


def authority(plan_bytes, plan_sha, stdout_by_job, approved_stdout_sha_by_job, *, clean_closure):
    """Return mosaic-input-v1 bytes for a separately authenticated quartet.

    Both dicts use exactly the four plan jobSha256 strings. Supply original
    entry/run.py stdout bytes and independently approved hashes of those
    same bytes. Checker stdout is a different record. Neither the job ID
    nor the target is in the runner reply, so the trusted pairing matters.

    Pass True only after the controller has authenticated the plan and jobs,
    one common immutable volume, clean exits with empty stderr, full process
    closure, and a successful pinned stream/check_result.py check binding
    each job, exact capture and unchanged output tree. This declaration
    cannot be derived from stdout. Keep the resulting digest separately.
    """
    _need(clean_closure is True, "external acceptance required")
    plan = _plan(plan_bytes, plan_sha)
    jobs = {t["jobSha256"] for t in plan["tiles"]}
    for mapping in (stdout_by_job, approved_stdout_sha_by_job):
        _need(type(mapping) is dict and len(mapping) == 4
              and all(type(k) is str for k in mapping) and mapping.keys() == jobs,
              "job-to-capture binding")
    out = []
    for tile in plan["tiles"]:
        key = tile["jobSha256"]
        out.append(_tile(tile, stdout_by_job[key], approved_stdout_sha_by_job[key]))
    # Targets differ in both the original header and the full receipt.
    for field in ("verifiedSha256", "deckSha256"):
        _need(len({t[field] for t in out}) == 4, "reused tile result")
    return _encode(dict(format="mosaic-input-v1", volumeSha256=plan["ctSha256"],
                        parent=plan["parent"], target=plan["target"], tiles=out))


def _product(tile, box, ident, record, parent):
    _fields(record, "id job verified deck")
    _fields(tile, "target jobSha256 verifiedSha256 deckSha256")
    _need(record["id"] == ident and _encode(tile["target"]) == _encode(box), "tile order")
    job = _parse(record["job"], tile["jobSha256"], 65536)
    receipt = _parse(record["verified"], tile["verifiedSha256"], 65536)
    _need(job.get("format") == "local-inspect-v1" and job.get("mode") == "direct"
          and _encode(job.get("target")) == _encode(box), "job registration")
    _need(receipt.get("format") == "local-inspect-stream-v1"
          and receipt.get("complete") is True and receipt.get("mode") == "direct"
          and receipt.get("jobSha256") == tile["jobSha256"]
          and _encode(receipt.get("parent")) == _encode(parent), "verified job binding")
    deck = record["deck"]
    _fields(deck, "sha256 bytes supported sign shift target")
    sites = box["width"] * box["height"]
    count = deck["supported"]
    _need(type(count) is int and 0 <= count <= sites, "opened support count")
    facts = dict(sha256=_pin(tile["deckSha256"]), bytes=32+18*sites, supported=count)
    _need(_encode(deck) == _encode(dict(**facts, sign=1, shift=0, target=box))
          and _encode(receipt.get("product")) == _encode(facts), "product agreement")
    return _encode(dict(complete=True, mode="direct", verifiedSha256=tile["verifiedSha256"],
                        deckSha256=facts["sha256"], bytes=facts["bytes"], supported=count))


def check_products(authority_bytes, stdout_by_job, records):
    """After full admission, reconcile the exact same approved captures.

    Supply the bytes returned by authority(), an unchanged local copy of
    its stdout mapping, and four admitted records in TL TR BL BR order.
    AUTH omits support and length. Both are checked here by reconstructing
    the complete reply from the opened deck and its pinned receipt.
    """
    auth = _document(authority_bytes, 65536)
    _fields(auth, "format volumeSha256 parent target tiles")
    tiles = auth["tiles"]
    _need(auth["format"] == "mosaic-input-v1" and type(tiles) is list and len(tiles) == 4
          and type(records) in (list, tuple) and len(records) == 4
          and type(stdout_by_job) is dict and len(stdout_by_job) == 4
          and all(type(k) is str for k in stdout_by_job), "quartet")
    _pin(auth["volumeSha256"])
    boxes = _targets(auth["parent"], auth["target"])
    for tile, box, ident, record in zip(tiles, boxes, ("TL", "TR", "BL", "BR"), records,
                                       strict=True):
        expected = _product(tile, box, ident, record, auth["parent"])
        actual = stdout_by_job.get(tile["jobSha256"])
        _need(type(actual) is bytes and actual == expected, "captured product differs")
    for field in ("jobSha256", "verifiedSha256", "deckSha256"):
        _need(len({t[field] for t in tiles}) == 4, "duplicate product binding")
    return True

