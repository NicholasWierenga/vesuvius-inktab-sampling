"""Validate one response from a caller-supplied byte-range reader. No transport."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import re


MAX_RANGE = 16 * 1024 * 1024
_MAX_SIZE = (1 << 53) - 1
_KEY = re.compile(r"c(?:/(?:0|[1-9][0-9]{0,2})){3}")
_FIELD = re.compile(r"[!#$%&'*+.^_\x60|~0-9A-Za-z-]+")


@dataclass(frozen=True, slots=True)
class ObjectRef:
    """Pinned object under one trusted array root. Each shard spans 16 blocks per axis."""

    key: str
    size: int
    etag: str

    def __post_init__(self):
        if (type(self.key) is not str or not _KEY.fullmatch(self.key)
                or any(int(i) > 255 for i in self.key.split("/")[1:])):
            raise ValueError("Expected canonical c/z/y/x shard indices in 0..255")
        if type(self.size) is not int or not 1 <= self.size <= _MAX_SIZE:
            raise ValueError("Expected a positive safe integer object size")
        # Strong quoted opaque tag, restricted here to visible ASCII.
        if type(self.etag) is not str or not re.fullmatch(r'"[!#-~]{0,1024}"', self.etag):
            raise ValueError("Expected a strong quoted ASCII ETag")


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    headers: Mapping[str, str] | Iterable[tuple[str, str]]
    body: bytes


def _fields(headers):
    pairs = headers.items() if isinstance(headers, Mapping) else headers
    if not isinstance(pairs, Iterable):
        raise ValueError("Expected a mapping or header pairs")
    fields = {}
    for pair in pairs:
        if len(fields) >= 128 or type(pair) not in (tuple, list) or len(pair) != 2:
            raise ValueError("Expected up to 128 header pairs")
        name, value = pair
        if (type(name) is not str or not _FIELD.fullmatch(name)
                or type(value) is not str or re.search(r"[\x00-\x08\x0a-\x1f\x7f]", value)):
            raise ValueError("Malformed response field")
        key = name.lower()
        if key in fields:
            raise ValueError("Duplicate response field")
        fields[key] = value
    return fields


def read_range(fetch: Callable[[ObjectRef, int, int], Reply],
               obj: ObjectRef, start: int, stop: int) -> bytes:
    """Fetch [start, stop) once. A failure never means an absent block.

    The trusted callback binds the object to its root, enforces the requested
    body limit while reading and preserves raw header pairs or verifies unique
    names before constructing a mapping. Do not decompress content in transit.
    """
    if (type(obj) is not ObjectRef or type(start) is not int or type(stop) is not int
            or not 0 <= start < stop <= obj.size or stop - start > MAX_RANGE):
        raise ValueError("Invalid or oversized half-open range")
    reply = fetch(obj, start, stop)
    if type(reply) is not Reply or type(reply.status) is not int or reply.status != 206:
        raise ValueError("Expected a partial response")
    fields = _fields(reply.headers)
    if fields.get("content-range") != f"bytes {start}-{stop - 1}/{obj.size}":
        raise ValueError("Response range or total differs from request")
    if fields.get("etag") != obj.etag:
        raise ValueError("Missing or changed object ETag")
    if (fields.get("content-encoding", "identity").lower() != "identity"
            or fields.get("content-type", "").strip().lower().startswith("multipart/")):
        raise ValueError("Expected one identity-encoded range")
    count = stop - start
    if (type(reply.body) is not bytes or len(reply.body) != count
            or fields.get("content-length", str(count)) != str(count)):
        raise ValueError("Response length differs from request")
    return reply.body