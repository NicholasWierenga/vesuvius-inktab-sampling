# SPDX-License-Identifier: MIT
"""Bind a trusted desktop plan to stationary local metadata for one IBP1 send."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from typing import Callable, NamedTuple


class Bound(NamedTuple):
    level: Path
    layout: object
    shape: tuple[int, int, int]
    target: tuple[int, int, int, int]
    keys: tuple[tuple[int, int, int], ...]
    step: int
    binding_sha256: str
    recheck: Callable[[], None]


def bind(prepare, request, request_pin, group, name, group_pin, array_pin):
    """Use the verified localstore.prepare module and independently supplied pins.

    Run recheck() after successful delivery and source close, before returning
    from bridge.send's source callback. Body custody and matching the external
    geometry and pitch to the pinned plan remain the caller's responsibility.
    """
    path, root = prepare.direct(request), prepare.direct(group)
    if path.is_relative_to(root):
        raise ValueError("request inside store")
    source = prepare.request_bytes(path)  # Exact bytes plus filesystem stamp.
    plan = prepare.parse(source[0], request_pin)
    shape = tuple(plan["shape"])
    target = tuple(plan["target"][k] for k in ("x", "y", "width", "height"))
    # parse already checks parent extent, sorted in-volume keys and depth masks.
    if max(target[2:]) > 1536 or len(plan["keys"]) > 6144:
        raise ValueError("plan exceeds pipe limits")
    keys = tuple(map(tuple, plan["keys"]))

    pins = dict(name=name, shape=shape, group_pin=group_pin, array_pin=array_pin)
    initial = prepare.snapshot(root, pins)
    # The frozen Layout still contains dicts required by the local codec API.
    # Keep the comparison snapshot private even if a consumer mutates a dict.
    layout = deepcopy(initial[1])
    identity = json.dumps(["ct1", name, shape, group_pin, array_pin],
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def recheck():
        if (layout != initial[1] or prepare.snapshot(root, pins) != initial
                or prepare.request_bytes(path) != source):
            raise ValueError("plan or source registration changed")

    return Bound(initial[0], layout, shape, target, keys, plan["parent"]["step"],
                 sha256(identity).hexdigest(), recheck)
