"""Validate a 16 x 16 x 16 ZYX shard index without reading any block body."""

from struct import Struct

_ENTRY = Struct("<QQ")
TAIL = 16**3 * _ENTRY.size + 4
_ABSENT = (1 << 64) - 1
_MAX_ADDRESS = (1 << 53) - 1
_MAX_LENGTH = (1 << 31) - 1


def _remainder(value):
    # Eight reflected Castagnoli steps. Standard-library crc32 uses another polynomial.
    for _ in range(8):
        value = (value >> 1) ^ (0x82F63B78 if value & 1 else 0)
    return value


_TABLE = tuple(_remainder(i) for i in range(256))


def _crc32c(data):
    state = 0xFFFFFFFF
    for byte in data:
        state = (state >> 8) ^ _TABLE[(state ^ byte) & 255]
    return state ^ 0xFFFFFFFF


def ordinal(key) -> int:
    """Map a global block triple to its X-fast slot. Check the actual shape upstream."""
    if (type(key) not in (tuple, list) or len(key) != 3 or
            any(type(i) is not int or not 0 <= i < 4096 for i in key)):
        raise ValueError("Expected three global ZYX block indices in 0..4095")
    z, y, x = key
    return (z % 16) * 256 + (y % 16) * 16 + x % 16


def parse_index(raw: bytes, total: int) -> tuple[tuple[int, int] | None, ...]:
    """Parse exactly the last TAIL bytes. total includes the index and checksum.

    Each returned slot is (offset, length) in the shard or None for a verified
    absence marker. This profile requires disjoint bodies, including no aliases.
    A valid checksum covers only the index. It cannot certify payload contents.
    """
    if type(raw) is not bytes or len(raw) != TAIL:
        raise ValueError("Expected exactly 65540 immutable index bytes")
    if type(total) is not int or not TAIL <= total <= _MAX_ADDRESS:
        raise ValueError("Invalid total shard size")
    table = memoryview(raw)[:-4]
    if _crc32c(table) != int.from_bytes(raw[-4:], "little"):
        raise ValueError("Shard index CRC32C mismatch")

    limit = total - TAIL
    slots = []
    for i, (offset, length) in enumerate(_ENTRY.iter_unpack(table)):
        if offset == length == _ABSENT:
            slots.append(None)
            continue
        if offset == _ABSENT or length == _ABSENT:
            raise ValueError(f"Incomplete absence marker at slot {i}")
        if not 0 < length <= _MAX_LENGTH or offset + length > limit:
            raise ValueError(f"Invalid body range at slot {i}")
        slots.append((offset, length))

    # Physical order may differ from ZYX. Gaps and touching ranges are legal.
    end = 0
    for offset, length in sorted(slot for slot in slots if slot is not None):
        if offset < end:
            raise ValueError("Overlapping or repeated shard body range")
        end = offset + length
    return tuple(slots)
