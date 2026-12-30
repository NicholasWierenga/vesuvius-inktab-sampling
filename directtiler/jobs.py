# SPDX-License-Identifier: MIT
"""Prepare four direct InkTab stream jobs without reading any files."""
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re

if __package__:
    from .geometry import split4
else:
    from geometry import split4


_FIELDS = set("format mode step sign shift meshPath meshSha256 groupPath group "
              "shape target buildSha256 packetSha256".split())
_BOX = ("x", "y", "width", "height")


def _need(ok, what):
    if not ok:
        raise ValueError("invalid inspection " + what)


def _pin(text):
    return type(text) is str and re.fullmatch("[0-9a-f]{64}", text) is not None


def _path(text):
    """Check spelling only. The controller authenticates each live path."""
    _need(type(text) is str and 0 < len(text) <= 65536, "path")
    path = PurePosixPath(text)
    _need(path.anchor == "/" and len(path.parts) > 1 and str(path) == text
          and ".." not in path.parts and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", text)
          and not any(part.lower().endswith(".partial") for part in path.parts), "path")
    return path


def _apart(a, b):
    return not (a.is_relative_to(b) or b.is_relative_to(a))


def _template(doc):
    _need(type(doc) is dict and doc.keys() == _FIELDS
          and doc["format"] == "local-inspect-v1" and doc["mode"] == "direct"
          and doc["packetSha256"] is None and _pin(doc["buildSha256"]), "template")
    for name, fixed in (("step", 20), ("sign", 1), ("shift", 0)):
        _need(type(doc[name]) is int and doc[name] == fixed, name)
    shape = doc["shape"]
    _need(type(shape) is list and len(shape) == 3
          and all(type(n) is int and 1 <= n <= 262144 for n in shape), "ZYX shape")
    mesh, store = _path(doc["meshPath"]), _path(doc["groupPath"])
    _need(_apart(mesh, store), "source layout")
    hashes, group = doc["meshSha256"], doc["group"]
    _need(type(hashes) is dict and hashes.keys() == {"meta.json", "x.tif", "y.tif", "z.tif"}
          and all(map(_pin, hashes.values())), "mesh pins")
    _need(type(group) is dict and group.keys() == {"name", "groupSha256", "arraySha256", "codec"}
          and group["name"] == store.name and group["codec"] in ("raw", "vc-delta3d")
          and _pin(group["groupSha256"]) and _pin(group["arraySha256"]), "group")
    target = doc["target"]
    _need(type(target) is dict and target.keys() == set(_BOX), "target")
    return tuple(target[k] for k in _BOX)


def build(template, targets, *, parent, packet_pins):
    """Return four (UTF-8 job bytes, SHA-256) pairs in NW, NE, SW, SE order.

    Only position, size and the independently supplied per-job packet pin vary.
    The template is never emitted. Depth 17 follows from the fixed profile.
    """
    source = _template(template)
    _need(type(parent) is dict and parent.keys() == {"w", "h"}
          and all(type(n) is int and 2 <= n <= 1048576 for n in parent.values()), "parent")
    extents = (1 + 20 * (parent[k] - 1) for k in ("w", "h"))
    expected = split4(*source, *extents)
    _need(type(targets) in (tuple, list) and len(targets) == 4, "region count")
    _need(type(packet_pins) in (tuple, list) and len(packet_pins) == 4
          and (all(p is None for p in packet_pins) or all(map(_pin, packet_pins))),
          "region packet pins")

    records = []
    for box, wanted, pin in zip(targets, expected, packet_pins, strict=True):
        _need(type(box) in (tuple, list) and len(box) == 4 and all(type(n) is int for n in box)
              and tuple(box) == wanted, "region order or overlap")
        job = dict(template, target=dict(zip(_BOX, wanted, strict=True)), packetSha256=pin)
        raw = (json.dumps(job, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        _need(len(raw) <= 65536, "job size")
        records.append((raw, sha256(raw).hexdigest()))
    return tuple(records)


def commands(python, root, node, core, job, job_sha256, new_dir, bin_dir, stdout):
    """Return runner and checker argv. Use the same verified direct-stream checkout.

    The caller supplies absolute Linux paths, captures stdout separately and
    checks successful exit, empty stderr and full shutdown before the checker.
    """
    _need(_pin(job_sha256), "job hash")
    py, app, js, reader, doc, out, bins, capture = (
        _path(str(v) if isinstance(v, PurePosixPath) else v)
        for v in (python, root, node, core, job, new_dir, bin_dir, stdout))
    _need(_apart(doc, out) and _apart(doc, capture) and _apart(capture, out)
          and all(_apart(target, protected) for target in (out, capture)
                  for protected in (app, bins, reader, js, py)), "output layout")
    flags = (str(py), "-I", "-B", "-S")
    run = (*flags, str(app / "entry/run.py"), "local", str(js), str(reader),
           str(doc), job_sha256, str(out), str(bins))
    check = (*flags, str(app / "stream/check_result.py"), str(doc), job_sha256,
             str(capture), str(out))
    return run, check
