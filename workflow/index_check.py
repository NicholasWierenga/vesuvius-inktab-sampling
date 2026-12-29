# SPDX-License-Identifier: MIT
"""Compare requested shard slots to the final raw/fill table, without a second decode."""

from hashlib import sha256
import os
from struct import unpack_from

from contract import encode, require, stamp


def locations(group, keys):
    selected = {}
    for z, y, x in keys:
        name = f"c/{z//16}/{y//16}/{x//16}"
        slot = ((z % 16)*16 + y % 16)*16 + x % 16
        selected.setdefault(name, []).append(((z, y, x), slot))
    require(len(selected) <= 64)
    return {group / "0" / key: entries for key, entries in selected.items()}


def snapshot(selected):
    return {p: stamp(p) for p in selected}


def verify_indexes(selected, before, keys, receipt, raw_codec):
    """Read each selected end index once. Reuse the sealed CRC and overlap rules."""
    from blocks.index import TAIL, parse_index

    files = {}
    reads = length = 0
    indexes = sha256()
    for p, entries in selected.items():
        version = before[p]
        require(version == stamp(p) and TAIL <= version[2] < 2**53)
        with p.open("rb", buffering=0) as f:
            tail = os.pread(f.fileno(), TAIL, version[2] - TAIL)
        require(len(tail) == TAIL and stamp(p) == version)
        parse_index(tail, version[2])
        indexes.update(encode([list(p.parts[-4:]), version[2], sha256(tail).hexdigest()]))
        intervals = []
        for key, slot in entries:
            start, n = unpack_from("<QQ", tail, 16*slot)
            if start == n == (1 << 64) - 1:
                files[key] = "-"
            else:
                require(n == 262144 if raw_codec else 8 <= n <= 1179648)
                files[key] = "%d.%d.%d.raw" % key
                intervals.append((start, start+n))
                length += n

        # The bridge joins only physically touching frames up to 2 MB.
        begin = end = -1
        for start, stop in sorted(intervals):
            if start != end or stop - begin > 2_000_000:
                reads += 1
                begin = start
            end = stop

    body = "".join("%d %d %d %s\n" % (*key, files[tuple(key)]) for key in keys) or "\n"
    require(len(files) == len(keys) and sha256(body.encode("ascii")).hexdigest()
            == receipt["listSha256"] and length == receipt["bodyBytes"]
            and reads == receipt["bodyReads"] and len(selected) == receipt["shards"])
    return indexes.hexdigest()
