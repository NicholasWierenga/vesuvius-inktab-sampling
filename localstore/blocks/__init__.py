"""One pinned Zarr v3 array level. All I/O is supplied by the caller."""

from collections.abc import Mapping
from dataclasses import dataclass
import json

from .decode import MAX_ENCODED, check_codecs, make_decoder
from .groups import Group, group_ranges
from .index import TAIL, ordinal, parse_index
from .keys import Selection, paired_keys
from .layout import parse_layout, shard_key
from .ranges import ObjectRef, Reply, read_range

__all__ = ["Limits", "ObjectRef", "Plan", "Reply", "Stats", "make_decoder",
           "Selection", "paired_keys", "parse_layout", "required_objects",
           "plan", "read_blocks", "replan"]

Key = tuple[int, int, int]
RAW = 64**3


@dataclass(frozen=True, slots=True)
class Limits:
    keys: int = 4096
    shards: int = 64
    requests: int = 4160
    transfer: int = 256 * 1024**2

    def __post_init__(self):
        for value, cap in ((self.keys, 4096), (self.shards, 64),
                           (self.requests, 4160), (self.transfer, 1024**3)):
            if type(value) is not int or not 1 <= value <= cap:
                raise ValueError("Invalid acquisition budget")


@dataclass(frozen=True, slots=True)
class Stats:
    keys: int
    empty: int
    shards: int
    body_requests: int
    body_bytes: int
    payload_bytes: int

    @property
    def spill_bytes(self):
        return self.body_bytes - self.payload_bytes

    @property
    def index_bytes(self):
        return self.shards * TAIL

    @property
    def total_bytes(self):
        return self.index_bytes + self.body_bytes

    @property
    def requests(self):
        return self.shards + self.body_requests


@dataclass(frozen=True, slots=True)
class Shard:
    obj: ObjectRef
    empty: tuple[Key, ...]
    groups: tuple[Group, ...]


@dataclass(frozen=True, slots=True)
class Plan:
    """Transient plan for this process and pinned source only. Never load untrusted plans."""
    shape: Key
    codec_json: str
    mode: str
    shards: tuple[Shard, ...]
    stats: Stats
    limits: Limits
    max_span: int
    max_gap: int
    spill_cap: int

    @property
    def max_shard_spill(self):
        return max(sum(g.stop - g.start - sum(b - a for _, a, b in g.items)
                       for g in shard.groups) for shard in self.shards)


def _options(mode, max_span, max_gap, spill_cap):
    opts = dict(mode=mode, max_span=max_span, max_gap=max_gap, spill_cap=spill_cap)
    group_ranges((), **opts)  # Validate before any I/O.
    if max_gap > 32768 or spill_cap > 65536:
        raise ValueError("Only tighter gap and spill caps are supported")
    return opts


def _selection(meta, keys, limits):
    if type(limits) is not Limits:
        raise TypeError("Expected Limits")
    layout = parse_layout(meta)
    kind = check_codecs(layout.codecs)
    shape = layout.shape
    shards = {}
    seen = set()
    for key in keys:
        if len(seen) >= limits.keys:
            raise ValueError("Selection exceeds key budget")
        name = shard_key(key)
        key = tuple(key)
        if key in seen or any(i * 64 >= n for i, n in zip(key, shape)):
            raise ValueError(f"Duplicate or outside-grid block {key}")
        seen.add(key)
        shards.setdefault(name, []).append(key)
    if not seen or len(shards) > limits.shards:
        raise ValueError("Empty selection or too many shards")
    if len(shards) > limits.requests or len(shards) * TAIL > limits.transfer:
        raise ValueError("Index reads exceed budget")
    return layout, kind, shards


def required_objects(meta, keys, *, limits=Limits()) -> tuple[str, ...]:
    """Validate the proposed acquisition and list relative shard names without I/O."""
    _, _, shards = _selection(meta, keys, limits)
    return tuple(sorted(shards))


def _requests(shards, objects):
    if not isinstance(objects, Mapping):
        raise TypeError("Expected a pinned mapping")
    wanted = []
    for name in sorted(shards):
        obj = objects.get(name)
        if type(obj) is not ObjectRef or obj.key != name or obj.size < TAIL:
            raise ValueError(f"Missing or invalid pinned reference for {name}")
        wanted.append((obj, tuple(shards[name])))
    return wanted


def _finish(shape, codecs, opts, shards, limits):
    empty = sum(len(shard.empty) for shard in shards)
    keys, requests, body, payload = empty, 0, 0, 0
    for shard in shards:
        for group in shard.groups:
            keys += len(group.items)
            requests += 1
            body += group.stop - group.start
            payload += sum(b - a for _, a, b in group.items)
    stats = Stats(keys, empty, len(shards), requests, body, payload)
    if stats.requests > limits.requests or stats.total_bytes > limits.transfer:
        raise ValueError("Index plus planned bodies exceeds request or byte budget")
    return Plan(shape, codecs, shards=tuple(shards), stats=stats, limits=limits, **opts)


def plan(meta, keys, objects, fetch, *, mode="contiguous", max_span=2_000_000,
         max_gap=32768, spill_cap=65536, limits=Limits()) -> Plan:
    """Read one tail per selected shard. No body is fetched by this call.

    Caller-supplied objects and fetch refer to the same pinned array prefix.
    Each key is a distinct in-grid global (z, y, x) block address.
    """
    opts = _options(mode, max_span, max_gap, spill_cap)
    layout, kind, selection = _selection(meta, keys, limits)
    frozen = json.dumps(layout.codecs, sort_keys=True, separators=(",", ":"))
    wanted = _requests(selection, objects)
    shards = []
    for obj, selected in wanted:
        try:
            tail = read_range(fetch, obj, obj.size - TAIL, obj.size)
            entries = parse_index(tail, obj.size)
        except Exception as exc:
            exc.add_note(f"Reading end index of {obj.key}")
            raise
        items, empty = [], []
        for key in selected:
            entry = entries[ordinal(key)]
            if entry is None:
                empty.append(key)
                continue
            start, size = entry
            if ((kind == "raw" and size != RAW) or
                    (kind != "raw" and not 8 <= size <= MAX_ENCODED)):
                raise ValueError(f"Unsupported payload length at {key}")
            items.append((key, start, start + size))
        del entries, tail
        shards.append(Shard(obj, tuple(empty), group_ranges(items, **opts)))
    return _finish(layout.shape, frozen, opts, shards, limits)


def replan(p: Plan, mode, *, max_span=None, max_gap=None, spill_cap=None) -> Plan:
    """Reuse the original verified selections without additional requests.

    Every comparison still charges the same cold index cost for fairness.
    """
    opts = _options(mode, p.max_span if max_span is None else max_span,
                    p.max_gap if max_gap is None else max_gap,
                    p.spill_cap if spill_cap is None else spill_cap)
    shards = []
    for shard in p.shards:
        items = (item for group in shard.groups for item in group.items)
        shards.append(Shard(shard.obj, shard.empty, group_ranges(items, **opts)))
    return _finish(p.shape, p.codec_json, opts, shards, p.limits)


def _physical(data, shape, key):
    # An exterior byte in a stored chunk is not a physical sample. Normalize
    # only these positions to zero, as required by the receiving local reader.
    z, y, x = (min(64, n - 64*i) for n, i in zip(shape, key))
    if min(z, y, x) == 64:
        return data
    out = bytearray(RAW)
    if x == 64:
        for k in range(z):
            a = k * 4096
            out[a:a + 64*y] = data[a:a + 64*y]
    else:
        for k in range(z):
            for j in range(y):
                a = k * 4096 + j * 64
                out[a:a + x] = data[a:a + x]
    return bytes(out)


def read_blocks(p: Plan, fetch, *, emit, decode=None) -> Stats:
    """Stream a trusted local plan once to a provisional emit(key, bytes_or_None).

    None means the tail proved a fill entry. Even an all-zero stored body is
    emitted as bytes. Use a fresh transactional sink. Abort on any exception.
    """
    if type(p) is not Plan or not callable(emit) or not callable(fetch):
        raise TypeError("Expected a plan, a range callback and an emit callback")
    if p.max_shard_spill > p.spill_cap:
        # Keep the uncapped greedy comparator measurable without exceeding policy.
        raise ValueError("Comparison exceeds per-shard spill allowance")
    unpack = None
    if p.stats.body_requests:
        unpack = make_decoder(json.loads(p.codec_json), decode=decode)
    for shard in p.shards:
        for key in shard.empty:
            emit(key, None)
        for group in shard.groups:
            try:
                body = read_range(fetch, shard.obj, group.start, group.stop)
            except Exception as exc:
                exc.add_note(f"Reading {shard.obj.key} bytes [{group.start}, {group.stop})")
                raise
            for key, a, b in group.items:
                try:
                    data = unpack(body[a - group.start:b - group.start])
                    emit(key, _physical(data, p.shape, key))
                    del data
                except Exception as exc:
                    exc.add_note(f"Handling ZYX block {key} of {shard.obj.key}")
                    raise
            del body
    return p.stats
