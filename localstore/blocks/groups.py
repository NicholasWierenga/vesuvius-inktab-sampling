"""Plan disjoint half-open byte requests for one 16 x 16 x 16 shard."""

from array import array
from collections import deque
from dataclasses import dataclass

Item = tuple[tuple[int, int, int], int, int]


@dataclass(frozen=True, slots=True)
class Group:
    start: int
    stop: int
    items: tuple[Item, ...]


def _ordered(items, max_span):
    rows, seen, shard = [], set(), None
    for item in items:
        if len(rows) == 4096 or type(item) not in (tuple, list) or len(item) != 3:
            raise ValueError("Expected at most 4096 (key, start, stop) triples")
        key, a, b = item
        if (type(key) not in (tuple, list) or len(key) != 3 or
                any(type(v) is not int or not 0 <= v < 4096 for v in key)):
            raise ValueError("Invalid global ZYX block key")
        key = tuple(key)
        location = tuple(v // 16 for v in key)
        if key in seen or (shard is not None and shard != location):
            raise ValueError("Expected unique keys in one shard")
        if (type(a) is not int or type(b) is not int or
                not 0 <= a < b < 2**53 or b - a > max_span):
            raise ValueError("Invalid or oversized body range")
        seen.add(key)
        shard = location
        rows.append((key, a, b))
    rows.sort(key=lambda item: item[1])
    return tuple(rows)


def _group(rows, lo, hi):
    return Group(rows[lo][1], rows[hi-1][2], rows[lo:hi])


def _budgeted(rows, first, gaps, cap):
    # Each cost row contains consecutive feasible prefix lengths from g up.
    # If the optimum uses r groups, no such prefix exceeds n-r+g items:
    # completing it with singletons would otherwise beat r. At most
    # r*(n-r+1) cuts, with two cost rows and one deque as working space.
    # A last group i..j adds gaps[j] - gaps[i]. Legal starts slide right,
    # so retain increasing values of previous_cost(i) - gaps[i].
    n = len(rows)
    best = [0]
    cuts = []
    for count in range(1, n + 1):
        next_best = []
        window = deque()
        choices = array("H")
        for offset, j in enumerate(range(count - 1, n)):
            while window and window[0][0] < first[j]:
                window.popleft()
            if offset < len(best):
                value = best[offset] - gaps[j]
                while window and window[-1][1] >= value:
                    window.pop()
                window.append((j, value))
            # Any longer feasible prefix could be shortened and, if needed,
            # split back to this count without increasing spill.
            if not window or window[0][1] + gaps[j] > cap:
                break
            i, value = window[0]
            choices.append(i)
            next_best.append(value + gaps[j])
        cuts.append(choices)
        best = next_best
        if len(best) == n - count + 1:
            break

    # Each row starts at a prefix length equal to its number of groups.
    groups, end = [], n
    while cuts:
        start = cuts[-1][end - len(cuts)]
        groups.append(_group(rows, start, end))
        cuts.pop()
        end = start
    return tuple(reversed(groups))


def group_ranges(items, mode="grouped", *, max_span=2_000_000, max_gap=32768,
                 spill_cap=65536) -> tuple[Group, ...]:
    """Sort by offset and partition one shard. No payload bytes are read.

    exact sends singletons. contiguous packs touching bodies. upstream greedily
    extends the current group within the inclusive gap and span limits. grouped
    minimizes requests, then summed intervening gap bytes, under a whole-shard
    spill_cap. Ties prefer the latest final cut, recursively. Only grouped
    charges the cap. Every mode rejects overlaps and oversized singletons.

    Sorting n bodies costs O(n log n). Planning after sorting takes O(n)
    time and space for greedy modes and certified greedy optima, including
    fully scattered keys. Otherwise r output groups require O(r*(n-r+1))
    time and packed cut storage, plus O(n) space for rows and working data.
    """
    if mode not in ("exact", "contiguous", "upstream", "grouped"):
        raise ValueError("Unknown range grouping mode")
    if (any(type(v) is not int for v in (max_span, max_gap, spill_cap)) or
            not 1 <= max_span <= 2_000_000 or min(max_gap, spill_cap) < 0):
        raise ValueError("Invalid range bounds")
    rows = _ordered(items, max_span)
    if not rows:
        return ()
    gap_limit = min(max_gap, spill_cap) if mode == "grouped" else max_gap
    if mode == "contiguous":
        gap_limit = 0
    largest_join, cheapest_cut = 0, gap_limit
    first, gaps = [0], [0]
    greedy = []
    left = start = spill = 0
    for j in range(1, len(rows)):
        gap = rows[j][1] - rows[j-1][2]
        if gap < 0:
            raise ValueError("Overlapping body ranges")
        if gap > gap_limit or mode == "exact":
            left = j
        while rows[j][2] - rows[left][1] > max_span:
            left += 1
        first.append(left)
        gaps.append(gaps[-1] + gap)
        if start < left:
            if left < j:  # This boundary could be crossed in another plan.
                cheapest_cut = min(cheapest_cut, gap)
            greedy.append(_group(rows, start, j))
            start = j
        else:
            largest_join = max(largest_join, gap)
            spill += gap
    greedy.append(_group(rows, start, len(rows)))

    # Farthest-first maximizes each successive cut, hence minimizes count
    # and wins ties. At that count every plan joins equally many gaps.
    # If no joined gap is wider than any optional cut,
    # no exchange can reduce spill. Forced cuts cannot be exchanged.
    if mode != "grouped" or (spill <= spill_cap and largest_join <= cheapest_cut):
        return tuple(greedy)
    return _budgeted(rows, first, gaps, spill_cap)
