"""Coverage from a small, prefiltered inventory for one local selection."""

from dataclasses import dataclass
from itertools import product

import numpy as np


def inventory_coverage(native, present, zero):
    """Build a prepare callback for a regular ZYX grid starting at the origin.

    Supply positive native chunk dimensions and verified chunk indices for the
    selected boxes only. Present chunks must be intact. Intentional omissions
    in zero must read as zero even in mixed slices. Unlisted chunks are unknown.
    """
    def triple(values, minimum):
        coords = tuple(int(n) if isinstance(n, np.integer) and n.dtype.kind in "iu" else n
                       for n in values)
        if len(coords) != 3 or any(type(n) is not int or n < minimum for n in coords):
            raise ValueError("invalid ZYX grid dimensions or chunk index")
        return coords

    native = triple(native, 1)
    present = frozenset(triple(key, 0) for key in present)
    zero = frozenset(triple(key, 0) for key in zero)
    if not present.isdisjoint(zero):
        raise ValueError("contradictory inventory")
    return _InventoryCoverage(native, present, zero)


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _InventoryCoverage:
    native: tuple[int, int, int]
    present: frozenset[tuple[int, int, int]]
    zero: frozenset[tuple[int, int, int]]

    def _spans(self, lo, hi):
        # Native indices touching the global half-open physical box.
        return tuple(range(a // n, (b - 1) // n + 1)
                     for a, b, n in zip(lo, hi, self.native, strict=True))

    def __call__(self, lo, hi):
        status = "empty"
        for key in product(*self._spans(lo, hi)):
            if key in self.present:
                status = "stored"
            elif key not in self.zero:
                return "unknown"
        return status

    def any_checked(self, part, lo, hi):
        """Reduce an already covered stored slice, checking all zero intersections."""
        spans = self._spans(lo, hi)
        if not self.zero or all(len(span) == 1 for span in spans):
            return part.any()

        # At most 64 intervals per axis. Basic slices partition the unpadded
        # array into disjoint views without allocating a voxel mask.
        axes = [
            {i: slice(max(a, i * n) - a, min(b, (i + 1) * n) - a) for i in span}
            for span, a, b, n in zip(spans, lo, hi, self.native)
        ]
        found = False
        for key in product(*spans):
            certified = key in self.zero
            if found and not certified:
                continue
            region = tuple(axis[i] for axis, i in zip(axes, key))
            if part[region].any():
                if certified:
                    raise ValueError(
                        f"Declared zero native chunk {key} contains data in box starting at {lo}"
                    )
                found = True
        return found
