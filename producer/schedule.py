# SPDX-License-Identifier: MIT
"""Read-free consistency checks for the released localstore delivery callback."""

_SPAN = 2_000_000  # Localstore's contiguous group cap, including touching bodies.
_COUNTS = {"shards", "indexBytes", "bodyBytes", "bodyReads", "shardReads", "stored", "fills"}


def audit(prepare, keys, ordinals, stats) -> bool:
    """Return whether stored ordinals are increasing. Raise on inconsistent evidence.

    Supply the bound ZYX table, the recorded stored ordinals and the unmodified
    prepare.deliver receipt. The sender checks fill declarations and completion.
    The reader checks actual offsets, lengths, ranges and index integrity. None
    of these can be reconstructed from key order or totals alone.
    """
    if (type(keys) is not tuple or len(keys) > prepare.MAX_KEYS or
            type(ordinals) is not tuple or len(ordinals) > len(keys)):
        raise ValueError("invalid selection or delivery")
    if (type(stats) is not dict or stats.keys() != _COUNTS | {"codec"} or
            type(stats["codec"]) is not str or stats["codec"] not in ("raw", "vc-delta3d") or
            any(type(stats[k]) is not int or stats[k] < 0 for k in _COUNTS)):
        raise ValueError("invalid source receipt")

    # First encounter includes fills, even if the first stored key is elsewhere.
    ranks, order = {}, []
    for i, key in enumerate(keys):
        name = prepare.shard_key(key)
        if type(key) is not tuple or (i and key <= keys[i - 1]):
            raise ValueError("expected sorted distinct keys")
        order.append(ranks.setdefault(name, len(ranks)))
    shards, stored = len(ranks), len(ordinals)
    reads, size = stats["bodyReads"], stats["bodyBytes"]
    if (shards > prepare.MAX_SHARDS or stats["shards"] != shards or
            stats["indexBytes"] != shards * prepare.TAIL or stats["shardReads"] != shards + reads or
            stats["stored"] != stored or stats["fills"] != len(keys) - stored or
            reads > stored or size > min(prepare.MAX_BODY, reads * _SPAN)):
        raise ValueError("inconsistent delivery totals")

    counts, seen = [0] * shards, bytearray(len(keys))
    previous, canonical = -1, True
    for i in ordinals:
        if type(i) is not int or not 0 <= i < len(keys) or seen[i]:
            raise ValueError("invalid or repeated stored ordinal")
        if previous >= 0 and order[i] < order[previous]:
            raise ValueError("shard delivered out of sequence")
        seen[i] = 1
        counts[order[i]] += 1
        canonical = canonical and previous < i
        previous = i

    if stats["codec"] == "raw":
        per_read = _SPAN // prepare.SIZE
        minimum = sum((n + per_read - 1) // per_read for n in counts)
        if size != stored * prepare.SIZE or reads < minimum:
            raise ValueError("inconsistent raw ranges")
    else:
        # Each non-singleton group needs a pair from one shard. Singletons
        # cannot reach the range cap because MAX_ENCODED is smaller.
        singles = max(sum(n == 1 for n in counts), reads - sum(n // 2 for n in counts),
                      2 * reads - stored)
        limit = singles * prepare.MAX_ENCODED + (reads - singles) * _SPAN
        if (reads < sum(n > 0 for n in counts) or
                not 8 * stored <= size <= min(stored * prepare.MAX_ENCODED, limit)):
            raise ValueError("inconsistent compressed ranges")
    return canonical


def check_schedule(prepare):
    """Generated checks using only constants and the released shard name function."""
    keys = ((0, 0, 16), (0, 1, 0), (0, 1, 16), (0, 1, 17))
    mixed = dict(codec="raw", shards=2, indexBytes=131080, bodyBytes=3 * 64**3,
                 bodyReads=2, shardReads=4, stored=3, fills=1)
    ten = tuple((0, 0, x) for x in range(9)) + ((0, 0, 16),)
    many = dict(mixed, bodyBytes=10 * 64**3, stored=10, fills=0, bodyReads=3, shardReads=5)
    for table, seq, claim, expected in (
        (keys, (3, 2, 1), mixed, False),
        (keys, (0, 3), dict(mixed, stored=2, fills=2, bodyBytes=2 * 64**3), True),
        (keys, (), dict(mixed, stored=0, fills=4, bodyBytes=0, bodyReads=0, shardReads=2), True),
        (ten, tuple(range(10)), many, True),
        (keys, (2, 3, 1), dict(mixed, codec="vc-delta3d", bodyBytes=600_000), False),
    ):
        if audit(prepare, table, seq, claim) is not expected:
            raise AssertionError("incorrect observed order")
    for table, seq, claim in (
        (keys, (1, 2, 3), mixed),   # First key is a fill in the first shard.
        (keys, (3, 1, 2), mixed),   # A shard cannot restart later.
        (keys, (2, 2, 1), mixed),
        (keys, (False, 2, 1), mixed),
        (keys, (3, 2, 1), dict(mixed, fills=True)),
        (ten, tuple(range(10)), dict(many, bodyReads=2, shardReads=4)),
        (keys, (3, 2, 1), dict(mixed, codec="vc-delta3d", bodyBytes=3_300_000)),
    ):
        try:
            audit(prepare, table, seq, claim)
        except ValueError:
            continue
        raise AssertionError("accepted inconsistent delivery")
