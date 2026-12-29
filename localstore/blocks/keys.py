"""Select the in-grid union of two caller-supplied block request streams."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Selection:
    keys: tuple[tuple[int, int, int], ...]
    upstream: int
    exact: int
    shared: int
    outside: int
    calls: int


def _triple(value, label):
    if (type(value) not in (list, tuple) or len(value) != 3 or
            any(type(n) is not int for n in value)):
        raise ValueError(f"Expected three ZYX integers for {label}")
    return tuple(value)


def paired_keys(shape, upstream, exact, *, max_requests=65536, max_keys=4096) -> Selection:
    """Merge flat streams of global 64-cube addresses for one full voxel shape.

    The caller establishes that both streams cover the intended job. Counts for
    each stream and their intersection are distinct in-grid keys. Every request,
    including repeats and outside calls, consumes the shared request budget.
    Outside calls supply no evidence about empty space inside the volume.
    """
    shape = _triple(shape, "shape")
    if any(not 1 <= n <= 262144 for n in shape):
        raise ValueError("Voxel dimensions must be in 1..262144")
    if any(type(n) is not int or n < 1 for n in (max_requests, max_keys)):
        raise ValueError("Expected positive integer request and key budgets")
    grid = tuple((n + 63) // 64 for n in shape)
    membership = {}
    calls = outside = 0
    for bit, stream in ((1, upstream), (2, exact)):
        if isinstance(stream, (str, bytes, bytearray)):
            raise TypeError("Expected an iterable of ZYX block triples")
        for raw in stream:
            calls += 1
            if calls > max_requests:
                raise ValueError("Combined request budget exceeded")
            key = _triple(raw, "block address")
            if any(i < 0 or i >= n for i, n in zip(key, grid)):
                outside += 1
                continue
            prior = membership.get(key, 0)
            if not prior and len(membership) == max_keys:
                raise ValueError("Distinct in-grid key budget exceeded")
            membership[key] = prior | bit
    if not membership:
        raise ValueError("No in-grid requests")
    return Selection(
        keys=tuple(sorted(membership)),
        upstream=sum(v in (1, 3) for v in membership.values()),
        exact=sum(v in (2, 3) for v in membership.values()),
        shared=sum(v == 3 for v in membership.values()),
        outside=outside, calls=calls,
    )
