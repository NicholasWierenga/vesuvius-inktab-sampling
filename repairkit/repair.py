# SPDX-License-Identifier: MIT
"""Plan and finish registered SK20 repairs in memory.

Supply stationary inputs and independently approved SHA-256 commitments.
The controller binds the context to the source snapshot, shape, registration,
renderer and predecessor, and verifies each render before calling finish.
"""
from hashlib import sha256
from re import fullmatch
from struct import pack, unpack_from

from . import donors, graft, localize, recut

__all__ = ["plan", "finish"]


def _digest(value):
    if type(value) is not str or not fullmatch("[0-9a-f]{64}", value):
        raise ValueError("expected lowercase SHA-256")
    return value


def _inputs(previous, old_grid, new_grid, shape, pins):
    """Check the committed bytes and predecessor. The planner checks SK20 registration."""
    if (type(shape) is not tuple or len(shape) != 3
            or any(type(n) is not int or not 1 <= n <= 262144 for n in shape)):
        raise ValueError("expected a strict ZYX extent")
    if (type(previous) is not bytes or not 50 <= len(previous) <= 32 + 18 * 1536**2
            or any(type(g) is not bytes or not 160 <= len(g) <= 64 + 24 * 79**2
                   for g in (old_grid, new_grid))):
        raise ValueError("expected bounded immutable ITD1 and SK20 bytes")

    names = ("context", "previous", "old", "new")
    if type(pins) is not dict or len(pins) != 4:
        raise ValueError("expected four commitments")
    approved = pins.copy()
    if any(type(k) is not str for k in approved) or approved.keys() != set(names):
        raise ValueError("invalid commitment keys")
    frozen = tuple(_digest(approved[k]) for k in names)
    # Only the external authority can bind the opaque context to the shape and source.
    actual = tuple(sha256(data).hexdigest() for data in (previous, old_grid, new_grid))
    if actual != frozen[1:]:
        raise ValueError("repair input digest mismatch")
    return graft._check(previous), frozen


def _request_id(identity, shape, box, grid, keys):
    """Bind the four ordered commitments, registration, exact crop and donor list."""
    h = sha256(b"repairkit-v1\0")
    for digest in identity:
        h.update(bytes.fromhex(digest))
    h.update(pack("<7I", *shape, *box))
    h.update(sha256(grid).digest())
    h.update(pack("<I", len(keys)))
    for key in keys:
        h.update(pack("<3I", *key))
    return h.hexdigest()


def plan(previous, old_grid, new_grid, shape, pins):
    """Return disjoint render requests in parent row order, or [] if unchanged.

    Keys include possible fills. The caller must supply a verified body or
    independently certify zero fill for each key before rendering a request.
    """
    target, identity = _inputs(previous, old_grid, new_grid, shape, pins)
    boxes = localize.boxes(old_grid, new_grid)
    # Both SK20 headers are now valid and identical, even for an empty plan.
    if unpack_from("<4I", old_grid, 24) != target:
        raise ValueError("SK20 target differs from predecessor")
    if len(boxes) > 64:
        raise ValueError("more than 64 repair regions")

    requests = []
    for box in boxes:
        grid = recut.crop(new_grid, box)
        keys = tuple(donors.required(grid, shape))
        if not keys:
            raise ValueError("repair region has no donor keys")
        request_id = _request_id(identity, shape, box, grid, keys)
        requests.append({"id": request_id, "box": box, "grid": grid, "keys": keys})
    return requests


def finish(previous, old_grid, new_grid, shape, pins, replies):
    """Recompute the plan and splice checked replies in plan order.

    The controller must independently bind each digest to its requested
    execution. A same-box substitution endorsed by it is undetectable.
    """
    if (type(pins) is not dict or len(pins) != 4 or type(replies) is not list
            or len(replies) > 64):
        raise ValueError("expected four pins and at most 64 replies")
    authority = pins.copy()
    batch = tuple(replies)
    if any(type(k) is not str or type(v) is not str for k, v in authority.items()):
        raise ValueError("expected plain authority strings")

    def stationary():
        if (len(pins) != 4 or any(type(k) is not str for k in tuple(pins))
                or any(pins.get(k) is not v for k, v in authority.items())
                or len(replies) != len(batch)
                or any(a is not b for a, b in zip(replies, batch, strict=True))):
            raise ValueError("authority or replies changed during finish")

    # plan verifies the entire predecessor, registration and input identities.
    requests = plan(previous, old_grid, new_grid, shape, authority)
    pending = {r["id"]: r["box"] for r in requests}
    if len(pending) != len(requests) or len(batch) != len(requests):
        raise ValueError("expected exactly one reply per unique request")
    pieces = {}
    for row in batch:
        if type(row) is not tuple or len(row) != 3:
            raise ValueError("expected an (id, deck, digest) tuple")
        identity, deck, expected = row
        if (type(identity) is not str or type(expected) is not str
                or _digest(identity) not in pending):
            raise ValueError("unknown or repeated request or invalid digest type")
        box = pending.pop(identity)
        if type(deck) is not bytes or len(deck) != 32 + 18 * box[2] * box[3]:
            raise ValueError("invalid patch type or length")
        if _digest(expected) != sha256(deck).hexdigest() or graft._check(deck) != box:
            raise ValueError("patch identity or registration mismatch")
        pieces[identity] = deck

    stationary()
    if not requests:
        return previous
    result = graft.splice(previous, [pieces[r["id"]] for r in requests])
    stationary()
    return result
