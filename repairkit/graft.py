# SPDX-License-Identifier: MIT
"""In-memory replacement of disjoint, already authorized ITD1 rectangles.

Inputs must belong to the same stationary, registered source and parent.
The caller authenticates all bytes and determines complete edit coverage.
The format alone cannot establish either fact. No files or receipts here.
"""
from struct import Struct
from zlib import crc32

__all__ = ["splice"]
_HEADER = Struct("<4s4IbbBBII")


def _check(data):
    """Validate one immutable centered ITD1 and return its parent XYWH."""
    if type(data) is not bytes or not 50 <= len(data) <= 32 + 18 * 4_194_304:
        raise ValueError("expected immutable ITD1 bytes within format limits")
    magic, w, h, x, y, sign, shift, depth, reserved, count, seal = _HEADER.unpack_from(data)
    sites = w * h
    if ((magic, sign, shift, depth, reserved) != (b"ITD1", 1, 0, 17, 0)
            or not (1 <= w <= 4096 and 1 <= h <= 4096 and sites <= 4_194_304)
            or x + w > 2_147_483_647 or y + h > 2_147_483_647
            or len(data) != 32 + 18 * sites or count > sites):
        raise ValueError("invalid ITD1 registration, size or count")
    body = memoryview(data)[32:]
    if crc32(body, crc32(data[:28])) != seal:
        raise ValueError("ITD1 checksum mismatch")

    # A byte lane of the OR is zero iff all 17 input bytes there are zero.
    # Exact comparison with the normalized lanes also rejects nonbinary masks.
    binary = b"\x00" + b"\x01" * 255
    supported = 0
    for start in range(0, sites, 65_536):
        size = min(65_536, sites - start)
        merged = 0
        for plane in range(1, 18):
            pos = plane * sites + start
            merged |= int.from_bytes(body[pos:pos+size], "little")
        expected = merged.to_bytes(size, "little").translate(binary)
        if data[32+start:32+start+size] != expected:
            raise ValueError("invalid ITD1 support mask")
        supported += expected.count(1)
    if supported != count:
        raise ValueError("ITD1 support count mismatch")
    return x, y, w, h


def _placement(outer, boxes):
    """Check header-validated absolute XYWH patches. Empty placement is valid."""
    left, top, width, height = outer
    right, bottom = left + width, top + height
    for x, y, w, h in boxes:
        if not (left <= x < x+w <= right and top <= y < y+h <= bottom):
            raise ValueError("patch outside predecessor")

    if len(boxes) < 2:
        return
    if len(boxes) == 2:
        x, y, w, h = boxes[0]
        u, v, a, b = boxes[1]
        if x < u+a and u < x+w and y < v+b and v < y+h:
            raise ValueError("overlapping patches")
        return

    # The predecessor header already bounds the site count. A disjoint
    # prefix visits each site at most once, plus at most one rejected patch.
    # Rows use local offsets even when absolute parent coordinates are large.
    used = bytearray(width * height)
    for x, y, w, h in boxes:
        mark = b"\x01" * w
        start = (y-top)*width + x-left
        for row in range(start, start + h*width, width):
            if used.find(b"\x01", row, row+w) != -1:
                raise ValueError("overlapping patches")
            used[row:row+w] = mark


def _paint(old_deck, outer, pieces, boxes):
    """Splice validated, disjoint parent XYWH regions into a checked ITD1."""
    if not pieces and not boxes:
        return old_deck
    left, top, width, height = outer
    sites = width * height
    head = _HEADER.size
    result = bytearray(old_deck)
    dst = memoryview(result)
    for deck, (x, y, w, h) in zip(pieces, boxes, strict=True):
        src = memoryview(deck)
        first = head + (y - top) * width + (x - left)
        rows, span = (1, w * h) if w == width else (h, w)
        pos = head
        # Copy the mask and every signed depth, including newly empty sites.
        for section in range(18):
            at = first + section * sites
            for _ in range(rows):
                dst[at:at + span] = src[pos:pos + span]
                pos += span
                at += width

    count = result.count(b"\x01", head, head + sites)
    dst[24:28] = count.to_bytes(4, "little")
    # Cover the updated prefix and all sections, skipping the old CRC field.
    checksum = crc32(dst[head:], crc32(dst[:28]))
    dst[28:head] = checksum.to_bytes(4, "little")
    return bytes(result)


def splice(old_deck: bytes, pieces: list[bytes]) -> bytes:
    """Replace all 18 planes over the pieces' absolute parent rectangles.

    Accept centered, positive-normal ITD1 bytes in a plain list. Rectangles
    may touch but never overlap. Empty input returns the validated original.
    Invalid inputs raise ValueError. No caller-owned object is modified.
    """
    if type(pieces) is not list or len(pieces) > 4_194_304:
        raise ValueError("expected a list of ITD1 patches")
    patches = tuple(pieces)
    outer = _check(old_deck)
    if not patches:
        return old_deck

    # Every disjoint patch has at least one site. Reject impossible totals
    # before expensive scans of repeated or overlapping large bodies.
    remaining = len(old_deck) - _HEADER.size
    if len(patches) > outer[2] * outer[3]:
        raise ValueError("more patches than sites")
    boxes = []
    for data in patches:
        if type(data) is not bytes or len(data) - _HEADER.size > remaining:
            raise ValueError("invalid patch type or total payload size")
        boxes.append(_check(data))
        remaining -= len(data) - _HEADER.size
    _placement(outer, boxes)
    result = _paint(old_deck, outer, patches, boxes)
    if _check(result) != outer:
        raise ValueError("changed result registration")
    return result
