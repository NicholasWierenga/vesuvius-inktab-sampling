# SPDX-License-Identifier: MIT
"""Prepare a single desktop donor list from a trusted, stationary local store."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys

# -I excludes the working directory. Only this private, verified stage is added.
if __name__ == "__main__":
    if not (sys.flags.isolated and sys.dont_write_bytecode and sys.platform == "linux"
            and sys.byteorder == "little" and sys.version_info[:2] == (3, 12)):
        sys.exit("Expected little-endian Linux Python 3.12 -I -B")
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from blocks import _physical, parse_layout
from blocks.decode import MAX_ENCODED, SIZE, check_codecs, make_decoder
from blocks.groups import group_ranges
from blocks.index import TAIL, ordinal, parse_index
from blocks.layout import shard_key
from blocks.ranges import read_range
from headers import admit
from local_ranges import LocalRanges, _open, _stamp, _walk
from packet import packet
from request import MAX_BYTES, parse

USAGE = "prepare.py REQUEST REQUEST_SHA GROUP NAME GROUP_SHA ARRAY_SHA NEW_DIR"
MAX_KEYS, MAX_SHARDS, MAX_BODY = 6144, 64, 3 << 30


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def direct(name):
    p = Path(name)
    need(p.anchor == "/" and len(p.parts) > 1 and str(p) == name and ".." not in p.parts
         and not any(ord(c) < 32 or c in "*,?" for c in name)
         and not any(part.lower().endswith(".partial") for part in p.parts), "direct path")
    return p


def request_bytes(path):
    with ExitStack() as stack:
        base = _open(stack, "/", None, True)
        parent = _walk(stack, base, path.parts[1:-1])
        info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        need(stat.S_ISREG(info.st_mode) and info.st_ino and info.st_nlink == 1
             and 0 < info.st_size <= MAX_BYTES, "request file")
        fd = _open(stack, path.name, parent, False)
        mark = _stamp(info)
        need(_stamp(os.fstat(fd)) == mark, "request replaced")
        raw = os.pread(fd, info.st_size, 0)
        need(len(raw) == info.st_size and _stamp(os.fstat(fd)) == mark
             and _stamp(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) == mark,
             "request changed")
        return raw, mark


def snapshot(root, binding):
    level, meta = admit(root, **binding)
    pins = tuple(_stamp(p.lstat()) for p in
                 (root, level, root / "zarr.json", level / "zarr.json"))
    return level, parse_layout(meta), pins


def schedule(local, selection, codec):
    # Read only one index at a time. Retain just the selected rows.
    empty, groups = [], []
    objects = local.objects
    total = 0
    for name, keys in selection.items():
        obj = objects[name]
        tail = read_range(local.fetch, obj, obj.size - TAIL, obj.size)
        entries = parse_index(tail, obj.size)
        items = []
        for key in keys:
            entry = entries[ordinal(key)]
            if entry is None:
                empty.append(key)
                continue
            start, size = entry
            need(size == SIZE if codec == "raw" else 8 <= size <= MAX_ENCODED,
                 "invalid encoded size")
            total += size
            need(total <= MAX_BODY, "encoded byte budget")
            items.append((key, start, start + size))
        del entries, tail
        # No gap bytes. The 2,000,000-byte cap also bounds transient buffers.
        groups.extend((obj, group) for group in group_ranges(items, mode="contiguous"))
    return empty, groups, total


def deliver(level, layout, keys, emit):
    codec = check_codecs(layout.codecs)
    selection = {}
    for key in keys:
        selection.setdefault(shard_key(key), []).append(key)
    n = len(selection)
    need(n <= MAX_SHARDS, "shard budget")
    if not n:
        return dict(codec=codec, shards=0, indexBytes=0, bodyBytes=0,
                    bodyReads=0, shardReads=0, stored=0, fills=0)
    with LocalRanges(level, tuple(selection)) as local:
        empty, groups, size = schedule(local, selection, codec)
        decode = make_decoder(layout.codecs) if groups else None
        for key in empty:
            emit(key, None)
        stored = 0
        for obj, group in groups:
            body = read_range(local.fetch, obj, group.start, group.stop)
            for key, start, end in group.items:
                data = decode(body[start - group.start:end - group.start])
                emit(key, _physical(data, layout.shape, key))
                stored += 1
                del data
            del body
    audit = local.audit()
    need(stored + len(empty) == len(keys) and audit["suffix_reads"] == n
         and all(row["suffix_reads"] == 1 for row in audit["shards"].values())
         and audit["requests"] == n + len(groups) and audit["bytes"] == n * TAIL + size,
         "source accounting")
    return dict(codec=codec, shards=n, indexBytes=n*TAIL, bodyBytes=size,
                bodyReads=len(groups), shardReads=audit["requests"], stored=stored,
                fills=len(empty))


def prepare(request, request_pin, group, name, group_pin, array_pin, out):
    path, root, dest = map(direct, (request, group, out))
    need(not any(p.is_relative_to(root) for p in (path, dest)), "input overlap")
    source = request_bytes(path)
    doc = parse(source[0], request_pin)
    keys = tuple(map(tuple, doc["keys"]))
    need(len(keys) <= MAX_KEYS, "key budget")
    binding = dict(name=name, shape=doc["shape"], group_pin=group_pin, array_pin=array_pin)
    initial = snapshot(root, binding)
    # Same metadata binding as the private local source. Body trust stays external.
    identity = json.dumps(["ct1", name, doc["shape"], group_pin, array_pin],
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    receipt = dict(requestSha256=request_pin, groupSha256=group_pin, arraySha256=array_pin,
                   bindingSha256=sha256(identity).hexdigest(),
                   shape=doc["shape"], target=doc["target"], keys=len(keys))
    with packet(out, keys, receipt) as emit:
        receipt.update(deliver(initial[0], initial[1], keys, emit))
        need(snapshot(root, binding) == initial and request_bytes(path) == source,
             "registration changed")
    return dict(ok=True, **receipt)


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(USAGE)
    elif len(sys.argv) != 8:
        sys.exit(USAGE)
    else:
        try:
            result = prepare(*sys.argv[1:])
        except Exception:
            sys.exit("Local donor preparation refused. Withhold all output.")
        print(json.dumps(result, separators=(",", ":")))
