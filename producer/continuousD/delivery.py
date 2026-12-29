# SPDX-License-Identifier: MIT
"""Adapt the pinned localstore reader to one provisional, blocking delivery."""

_COUNTS = {"shards", "indexBytes", "bodyBytes", "bodyReads", "shardReads", "stored", "fills"}


def deliver(prepare, level, layout, keys, emit, guard):
    """Use a validated level and immutable request. guard() raises to cancel.

    The original reader owns all descriptors, index checks, contiguous grouping,
    decoding and physical padding. The caller rechecks registration after return.
    A blocking read, decode or write must finish before cancellation is observed.
    """
    guard()
    if type(keys) is not tuple or len(keys) > prepare.MAX_KEYS:
        raise ValueError("Invalid delivery selection")
    codec = prepare.check_codecs(layout.codecs)
    pending = {}
    for i, key in enumerate(keys):
        name = prepare.shard_key(key)
        if (type(key) is not tuple or (i and keys[i - 1] >= key)
                or any(64 * j >= n for j, n in zip(key, layout.shape))):
            raise ValueError("Invalid delivery key")
        pending[key] = name
    shards = len(set(pending.values()))
    stored_shards = set()
    stored = 0
    live = True

    def forward(key, body):
        nonlocal stored, live
        if not live:
            raise ValueError("Delivery unavailable")
        live = False  # A caught emit, guard or validation error still aborts.
        guard()
        if (type(key) is not tuple or any(type(i) is not int for i in key)
                or key not in pending):
            raise ValueError("Unplanned or repeated delivery")
        name = pending.pop(key)
        if body is None:
            if stored:
                raise ValueError("Late fill")
        else:
            if type(body) is not bytes or len(body) != prepare.SIZE:
                raise ValueError("Invalid cube")
            stored += 1
            stored_shards.add(name)
        emit(key, body)
        guard()
        live = True

    # On success LocalRanges has rebound every selected name, closed its
    # descriptors and reconciled exact read sizes with the original schedule.
    try:
        stats = prepare.deliver(level, layout, keys, forward)
        if not live:
            raise ValueError("Failed delivery")
    finally:
        live = False
    guard()
    if (pending or type(stats) is not dict or stats.keys() != _COUNTS | {"codec"}
            or type(stats["codec"]) is not str or stats["codec"] != codec
            or any(type(stats[k]) is not int or stats[k] < 0 for k in _COUNTS)):
        raise ValueError("Missing delivery or invalid receipt")
    reads, size = stats["bodyReads"], stats["bodyBytes"]
    if (stats["stored"] != stored or stats["fills"] != len(keys) - stored
            or stats["shards"] != shards or stats["indexBytes"] != shards * prepare.TAIL
            or stats["shardReads"] != shards + reads or not len(stored_shards) <= reads <= stored
            or size > min(prepare.MAX_BODY, 2_000_000 * reads)
            or (codec == "raw" and size != stored * prepare.SIZE)
            or (codec != "raw" and not 8 * stored <= size <= stored * prepare.MAX_ENCODED)):
        raise ValueError("Inconsistent delivery accounting")
    return stats
