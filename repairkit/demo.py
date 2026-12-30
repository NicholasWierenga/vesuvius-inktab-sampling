# SPDX-License-Identifier: MIT
"""Two synthetic edits on a flat sheet. No CT files, renderer or external authority.

The full prediction uses triangular displacement functions. The two replies
instead interpolate the packed crop knots. Voxel intensity is x+y+z in the
integer slab 36 <= x <= 100 and zero elsewhere. Increasing X at both knots
moves one stack into this slab and another out of it.
"""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack_from
import sys
from zlib import crc32

BOX = (7, 5, 110, 31)
SHAPE = (64, 64, 192)
CROPS = ((7, 5, 33, 31), (80, 5, 37, 31))
STORED = {(0, 0, 0), (0, 0, 1)}
FILL = (0, 0, 2)  # Independently zero by the slab law, including donor x=128.


def need(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def grid(edited, box=BOX):
    """Build the three expected SK20 layouts directly from parent knots."""
    # The edited knots touch parent cells 0 and 1, and 4 and 5, in both rows.
    spans = {BOX: (0, 7), (7, 5, 33, 31): (0, 3), (80, 5, 37, 31): (4, 7)}
    if (type(edited) is not bool or type(box) is not tuple or len(box) != 4
            or any(type(v) is not int for v in box) or box not in spans):
        raise ValueError("unexpected demo revision or crop")
    left, stop = spans[box]
    body = bytearray()
    for j in range(3):
        for i in range(left, stop):
            dx = 16 if edited and j == 1 and i in (1, 5) else 0
            body.extend(pack("<6f", 8 + 20*i + dx, 8 + 20*j, 24, 0, 0, 1))
    header = pack("<4s15I", b"SK20", 1, 20, 1, 7, 3, *box, left, 0, stop-left, 3, len(body), 0)
    return header + bytes(body)


def deck(box, planes):
    """Encode support followed by signed offsets -8 through +8."""
    x, y, w, h = box
    need(len(planes) == 17 and all(len(p) == w*h for p in planes), "wrong stack")
    mask = bytes(any(column) for column in zip(*planes, strict=True))
    header = pack("<4s4IbbBBI", b"ITD1", w, h, x, y, 1, 0, 17, 0, sum(mask))
    body = mask + b"".join(planes)
    return header + pack("<I", crc32(header + body)) + body


def reference(edited: bool, box=BOX) -> bytes:
    """Predict a synthetic stack from the knot law alone, in parent coordinates."""
    if type(edited) is not bool:
        raise ValueError("expected a Boolean revision flag")
    x0, y0, width, height = box
    planes = [bytearray() for _ in range(17)]
    for v in range(y0, y0 + height):
        y = 8 + v
        ty = max(0, 20 - abs(v - 20)) if edited else 0
        for u in range(x0, x0 + width):
            # A 16-voxel displacement times two pitch-20 tents gives tx*ty/25.
            tx = sum(max(0, 20 - abs(u - center)) for center in (20, 100))
            x, r = divmod(25 * (8 + u) + tx * ty, 25)
            left = 25 - r if 36 <= x <= 100 else 0
            right = r if 36 <= x + 1 <= 100 else 0
            for z, plane in enumerate(planes, 16):
                value = x + y + z
                # Denominator 25 makes a half tie impossible.
                plane.append((left * value + right * (value + 1) + 12) // 25)
    return deck(box, tuple(bytes(p) for p in planes))


def reply_bytes(req, available):
    """Evaluate just the requested processed knots for this flat synthetic surface."""
    box, grid, keys = req["box"], req["grid"], req["keys"]
    need(set(keys) <= available, "undeclared donor")
    x0, y0, w, h = box
    head = unpack_from("<4s15I", grid)
    left, top, cols, rows, size, reserved = head[10:]
    need(head[:10] == (b"SK20", 1, 20, 1, 7, 3, *box) and not reserved
         and len(grid) == 64 + size == 64 + 24*cols*rows, "wrong demo crop")
    xs = []
    for k in range(cols * rows):
        x, y, z, nx, ny, nz = unpack_from("<6f", grid, 64 + 24*k)
        need(x.is_integer() and 0 < x < 192 and (y, z, nx, ny, nz) ==
             (8 + 20*(top + k//cols), 24, 0, 0, 1), "unexpected demo ray")
        xs.append(int(x))

    def value(x, yz):
        return x + yz if 36 <= x <= 100 else 0

    planes = [bytearray() for _ in range(17)]
    for v in range(y0, y0 + h):
        j, b = divmod(v, 20)
        for u in range(x0, x0 + w):
            i, a = divmod(u, 20)
            need(0 <= i-left < cols-1 and 0 <= j-top < rows-1, "missing crop corners")
            k = (j - top)*cols + i - left
            upper = (20-a)*xs[k] + a*xs[k+1]
            lower = (20-a)*xs[k+cols] + a*xs[k+cols+1]
            x, r = divmod((20-b)*upper + b*lower, 400)
            need((0, 0, x//64) in keys and (not r or (0, 0, (x+1)//64) in keys), "missing donor")
            for z, plane in enumerate(planes, 16):
                yz = 8 + v + z
                total = (400-r)*value(x, yz) + (r*value(x+1, yz) if r else 0)
                need(total % 400 != 200, "unexpected rounding tie")
                plane.append((total + 200)//400)
    return deck(box, tuple(map(bytes, planes)))


def refusals(plan, finish, args, replies):
    """Exercise one broken binding at a time on the two successful replies."""
    refused = []

    def reject(name, function, *values):
        try:
            function(*values)
        except ValueError:
            refused.append(name)
        else:
            raise RuntimeError("unexpected acceptance: " + name)

    left, right = replies
    (a, one, first), (b, two, second) = replies
    pins = args[-1]
    requests = plan(*args)
    need([q["id"] for q in requests] == [a, b] and a != b
         and first not in (second, pins["previous"]), "expected distinct ordered replies")
    context = digest(b"second registration\0" + pins["context"].encode("ascii"))
    changed = (*args[:-1], dict(pins, context=context))
    fresh = plan(*changed)
    need(len(fresh) == 2 and len({a, b, fresh[0]["id"], fresh[1]["id"]}) == 4
         and all(dict(q, id=r["id"]) == r for q, r in zip(fresh, requests)), "context binding")
    reject("stale-context", finish, *changed, replies)
    reject("crossed-boxes", finish, *args, [(a, two, second), (b, one, first)])
    reject("missing", finish, *args, [left])
    reject("duplicate", finish, *args, [left, left])
    reject("wrong-digest", finish, *args, [(a, one, second), right])
    broken = one[:28] + bytes([one[28] ^ 1]) + one[29:]
    reject("corrupt-crc", finish, *args, [(a, broken, digest(broken)), right])
    reject("predecessor-pin", plan, *args[:-1], dict(pins, previous=first))
    reject("controller-undeclared-fill", reply_bytes, requests[1], STORED)
    # At u=116, v=20 the ray reaches X=127.2. Voxel 128 has positive weight.
    short = dict(requests[1], keys=requests[1]["keys"][:-1])
    reject("controller-missing-key", reply_bytes, short, STORED | {FILL})
    # A well-formed deck at the wrong origin, even with a matching digest.
    shifted = reference(True, (8, 5, 33, 31))
    reject("shifted-origin", finish, *args, [(a, shifted, digest(shifted)), right])
    return refused


def main():
    from repairkit import finish, plan

    # Commit the analytical predictions before calling either API.
    old, new = grid(False), grid(True)
    previous, expected = reference(False), reference(True)
    context = digest(b"synthetic-v1:64x64x192;pitch20;+Z;16..32;36<=x<=100:x+y+z;else0;fill=0,0,2")
    pins = dict(previous=digest(previous), old=digest(old), new=digest(new), context=context)
    args = (previous, old, new, SHAPE, pins)
    authorized = [digest(reference(True, box)) for box in CROPS]
    requests = plan(*args)
    need([q["box"] for q in requests] == list(CROPS), "wrong edit coverage")
    keys = (((0, 0, 0),), ((0, 0, 1), FILL))
    replies = []
    for q, box, donors, pin in zip(requests, CROPS, keys, authorized, strict=True):
        need(q["grid"] == grid(True, box) and q["keys"] == donors, "wrong grid or donors")
        piece = reply_bytes(q, STORED | {FILL})
        need(digest(piece) == pin, "crop differs from the independent prediction")
        replies.append((q["id"], piece, pin))

    updated = finish(*args, replies[::-1])
    need(type(updated) is bytes and updated == expected != previous, "whole deck mismatch")
    sites = BOX[2] * BOX[3]
    for u, start, gain in ((25, 81, True), (90, 137, False)):
        i = 32 + (15 - BOX[1])*BOX[2] + u - BOX[0]
        before, after = (previous, updated) if gain else (updated, previous)
        need(before[i::sites] == bytes(18) and after[i::sites] == bytes([1, *range(start, start+17)]),
             "support transition or signed depth order")
    same = (previous, old, old, SHAPE, dict(pins, new=pins["old"]))
    need(plan(*same) == [] and finish(*same, []) is previous, "no-op changed the original")
    failures = refusals(plan, finish, args, replies)
    return dict(ok=True, patches=len(requests), sites=sites, samples=17*sites,
                matched=True, refused=failures, sha256=digest(updated))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    print(json.dumps(main(), sort_keys=True))
