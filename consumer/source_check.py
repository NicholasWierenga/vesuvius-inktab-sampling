# SPDX-License-Identifier: MIT
"""Close one provisional local IBP1 source, after EOF and before releasing DONE.

Use the trusted workflow and localstore modules on sys.path. The caller owns
job, plan and product custody. The observed wire must come from the consumer's
complete parser, including its independent once-only ordinal and CRC checks.
This check rereads selected *indexes*, never an encoded or decoded body.
An unpinned first packet records observed contents, not their provenance.
"""

from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from blocks.decode import MAX_ENCODED, SIZE, check_codecs
from blocks.index import TAIL, parse_index
from blocks.ranges import read_range
from contract import encode, pin, read, require, stamp
from index_check import locations
from local_ranges import LocalRanges
from prepare import MAX_BODY, MAX_KEYS, MAX_SHARDS, snapshot as _admit
from request import parse as _request


def snapshot(group, request):
    """Capture header and selected shard versions before starting the producer."""
    require(isinstance(group, Path) and group.is_absolute() and
            group.resolve(strict=True) == group and len(request["keys"]) <= MAX_KEYS)
    selected = locations(group, request["keys"])
    require(len(selected) <= MAX_SHARDS)
    return {p: stamp(p) for p in (group / "zarr.json", group / "0/zarr.json", *selected)}


def _indexes(level, selected, codec, before):
    """Reconstruct fill declarations and contiguous-read totals in one suffix pass."""
    names = {p.relative_to(level).as_posix(): p for p in selected}
    indexes, stored = sha256(), set()
    reads = length = 0
    if names:
        with LocalRanges(level, tuple(names)) as source:
            refs = source.objects
            for name, path in names.items():
                obj = refs[name]
                require(stamp(path) == before[path] and obj.size == before[path][2])
                tail = read_range(source.fetch, obj, obj.size - TAIL, obj.size)
                table = parse_index(tail, obj.size)
                indexes.update(encode([name.split("/"), obj.size, sha256(tail).hexdigest()]))
                spans = []
                for key, slot in selected[path]:
                    item = table[slot]
                    if item is None:  # Only a complete indexed absence authorizes fill.
                        continue
                    offset, size = item
                    require(size == SIZE if codec == "raw" else 8 <= size <= MAX_ENCODED)
                    length += size
                    require(length <= MAX_BODY)
                    spans.append((offset, offset + size))
                    stored.add(key)
                # Contiguous grouping is per shard, sorted by physical offsets.
                # Unselected slots, unused gaps and index bytes are not body reads.
                begin = end = -1
                for start, stop in sorted(spans):
                    if start != end or stop - begin > 2_000_000:
                        reads += 1
                        begin = start
                    end = stop
        audit = source.audit()
        require(audit["requests"] == audit["suffix_reads"] == len(names)
                and audit["bytes"] == len(names) * TAIL)
    counts = dict(shards=len(names), indexBytes=TAIL * len(names), bodyReads=reads,
                  bodyBytes=length, shardReads=reads + len(names))
    return indexes.hexdigest(), stored, counts


def _account(q, wire, stored, approved_packet):
    keys = q["keys"]
    listing, canonical = bytearray(), sha256()
    for i, pos in enumerate(keys):
        key = tuple(pos)
        if key in stored:
            leaf = "%d.%d.%d.raw" % key
            canonical.update(pack("<I", i))
        else:
            leaf = "-"
        listing.extend(("%d %d %d %s\n" % (*key, leaf)).encode("ascii"))
    if not listing:
        listing.extend(b"\n")
    require(type(wire) is dict and all(pin(wire.get(k)) for k in
            ("packetSha256", "ordinalSha256", "wireSha256")))
    packet = wire["packetSha256"]
    require(approved_packet is None or (pin(approved_packet) and approved_packet == packet))
    ordered = wire["ordinalSha256"] == canonical.hexdigest()
    require(ordered or len(stored) >= 2)
    facts = dict(keys=len(keys), stored=len(stored), fills=len(keys) - len(stored),
                 listBytes=len(listing), listSha256=sha256(listing).hexdigest(),
                 cubeBytes=SIZE * len(stored), packetSha256=packet,
                 wireBytes=44 + 8 * len(keys) + (4 + SIZE) * len(stored))
    require(stored or packet == facts["listSha256"])
    expected = dict(**facts, canonicalOrder=ordered, ordinalSha256=wire["ordinalSha256"],
                    wireSha256=wire["wireSha256"])
    require(encode(wire) == encode(expected))
    return facts


def verify(*, path, request, request_sha, group, binding, wire, before, approved_packet=None):
    """Return the source evidence or raise. Parent withholds DONE on any error.

    before = snapshot(group, request) taken before launching either child.
    path and group are absolute pathlib paths. request is the parsed desktop
    object. binding is the exact group dictionary from the approved job.
    """
    require(isinstance(path, Path) and path.is_absolute() and not path.is_relative_to(group))
    require(type(binding) is dict and binding.keys() ==
            {"name", "groupSha256", "arraySha256", "codec"})
    require(type(request) is dict and pin(request_sha))
    data = (json.dumps(request, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
    q = _request(data, request_sha)
    require(q["parent"]["step"] == 20 and len(q["keys"]) <= MAX_KEYS
            and max(q["target"]["width"], q["target"]["height"]) <= 1536)
    require(snapshot(group, q) == before)
    name, gp, ap = binding["name"], binding["groupSha256"], binding["arraySha256"]
    registration = dict(name=name, shape=q["shape"], group_pin=gp, array_pin=ap)
    level, layout, _ = _admit(group, registration)
    codec = check_codecs(layout.codecs)
    require(codec == binding["codec"])
    identity = json.dumps(["ct1", name, q["shape"], gp, ap],
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    index_sha, stored, counts = _indexes(level, locations(group, q["keys"]), codec, before)
    facts = _account(q, wire, stored, approved_packet)
    sender = dict(ok=True, protocol="IBP1", requestSha256=request_sha, groupSha256=gp,
                  arraySha256=ap, bindingSha256=sha256(identity).hexdigest(),
                  shape=q["shape"], target=q["target"], step=20, codec=codec,
                  wireSha256=wire["wireSha256"], ordinalSha256=wire["ordinalSha256"],
                  canonicalOrder=wire["canonicalOrder"], **facts, **counts)
    raw = read(path, 65536)
    # One canonical flat object. Byte equality also rejects duplicate keys,
    # float/boolean count aliases, extra fields and alternate serializations.
    require(raw == encode(sender) and snapshot(group, q) == before)
    return dict(sender=sender, sourceSha256=sha256(raw).hexdigest(), indexSha256=index_sha,
                indexReadbackBytes=counts["indexBytes"], preboundPacket=approved_packet is not None)
