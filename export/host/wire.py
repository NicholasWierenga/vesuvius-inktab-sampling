"""One blocking InkTab predictor dialogue over dedicated raw binary pipes.

The caller supplies an already selected CPU owner and supervises both pipes,
the wall deadline and process exit. No model, paths or commands are accepted
over the wire. Only an acknowledged, drained exchange returns to the caller.
"""

from contextlib import contextmanager
from hashlib import sha256
from struct import Struct
import sys

_HEADER = Struct("<4sIIIiIII")
_LOGITS = 256 * 256 * 4
_INPUT = 17 * _LOGITS


class WireError(ValueError):
    """The dialogue cannot establish a complete prediction."""


def _require(ok, reason):
    if not ok:
        raise WireError(reason)


@contextmanager
def _owned(resource, *, predictor=False):
    """Close once. A later cleanup refusal must not replace the first error."""
    def close():
        status = resource.close()
        if predictor:
            _require(status is True, "predictor retirement unconfirmed")

    try:
        yield
    except BaseException as refusal:
        try:
            close()
        except BaseException as cleanup:
            # Never include paths, data, or arbitrary exception text here.
            stage = "predictor retirement" if predictor else "reply close"
            refusal.add_note(f"{stage} also failed ({type(cleanup).__name__})")
        raise
    else:
        close()


def _read(stream, size):
    # size is always a locally computed bound. Pipes can split any frame.
    remaining = size
    buf = bytearray()
    while remaining:
        part = stream.read(remaining)
        _require(type(part) is bytes and 0 < len(part) <= remaining,
                 "incomplete binary frame")
        if len(part) == size:
            return part
        buf.extend(part)
        remaining -= len(part)
    return bytes(buf)


def _send(stream, *parts):
    for part in parts:
        pending = memoryview(part)
        while pending:
            wrote = stream.write(pending)
            _require(type(wrote) is int and 0 < wrote <= len(pending),
                     "incomplete binary write")
            pending = pending[wrote:]
    stream.flush()


def _indices(length):
    # Include each clamped endpoint exactly once, including a sole start at 0.
    stop = max(0, length - 256)
    starts = {p: i for i, p in enumerate(range(0, stop, 128))}
    starts[stop] = len(starts)
    return starts


def _exchange(requests, replies, owner, W, H, k, max_calls):
    _require(sys.byteorder == "little" and requests is not replies,
             "need separate pipes on a little-endian host")
    _require(all(type(n) is int and 1 <= n <= 65536 for n in (W, H))
             and W * H <= 134217728, "invalid raster dimensions")
    _require(type(k) is int and k in (1, 5, 7), "invalid shift preset")
    _require(type(max_calls) is int and 0 <= max_calls < 2**53
             and max_calls % 2 == 0, "invalid call budget")
    columns, rows = _indices(W), _indices(H)
    prefixes = bytearray(len(columns) * len(rows))
    cap = min(max_calls, 2 * k * len(prefixes))
    transcript = sha256()
    origin = -1
    pending = None
    calls = 0
    while True:
        header = _read(requests, _HEADER.size)
        tag, seq, x, y, shift, direction, length, reserved = _HEADER.unpack(header)
        _require(seq == calls and reserved == 0, "invalid sequence or reserved field")
        if tag != b"INQ1":
            _require(pending is None, "missing reverse prediction")
            return _terminal(requests, W, H, k, calls, prefixes, transcript.digest(),
                             tag, x, y, shift, direction, length)

        _require(length == _INPUT and calls < cap and direction == calls % 2,
                 "invalid prediction request or exhausted budget")
        address = (x, y, shift)
        if direction == 0:
            _require(x in columns and y in rows, "off-grid origin")
            index = rows[y] * len(columns) + columns[x]
            count = prefixes[index]
            _require(index >= origin and count < k and shift == 1 - k + 2 * count,
                     "out-of-order origin or shift")
            origin = index
            pending = address
        else:
            _require(address == pending, "reverse address mismatch")

        tensor = _read(requests, _INPUT)
        transcript.update(header)
        transcript.update(tensor)
        logits = owner.predict(tensor)
        del tensor
        _require(type(logits) is bytes and len(logits) == _LOGITS, "invalid logits")
        response = _HEADER.pack(b"INR1", calls, x, y, shift, direction, _LOGITS, 0)
        _send(replies, response, logits)
        transcript.update(response)
        transcript.update(logits)
        del logits
        if direction:
            prefixes[origin] += 1
            pending = None
        calls += 1


def _terminal(requests, W, H, k, calls, prefixes, digest,
              tag, x, y, shift, direction, length):
    _require((tag, x, y, shift, direction, length) == (b"INF1", W, H, k, 0, 32),
             "invalid terminal frame")
    _require(_read(requests, 32) == digest, "transcript mismatch")
    # Only complete directional pairs populated prefixes. The first blank
    # ends an origin immediately, so every proper prefix implies one blank.
    windows = sum(prefixes)
    total = len(prefixes)
    blanks = total - prefixes.count(k)
    _require(calls == 2 * windows, "incomplete directional pairs")
    observed = dict(calls=calls, windows=windows, blanks=blanks,
                    attempts=windows + blanks, total=total, done=total,
                    transcript=digest.hex())
    return observed, prefixes, digest


def serve(requests, replies, owner, *, W, H, k, max_calls, check_terminal):
    """Own the predictor and reply pipe for exactly one blocking exchange.

    owner.predict consumes and returns immutable native little-endian bytes.
    The selected owner checks finiteness of both tensors. check_terminal
    compares a disposable observation against the separately bound terminal
    record, including each origin's prefix. Both it and owner.close must
    return True. The caller retains the request pipe and closes it later.
    """
    with _owned(replies):
        with _owned(owner, predictor=True):
            observed, prefixes, digest = _exchange(
                requests, replies, owner, W, H, k, max_calls
            )
            witness = dict(observed, prefixes=list(prefixes))
            _require(check_terminal(witness) is True, "terminal counters unconfirmed")
        ack = _HEADER.pack(b"INA1", observed["calls"], W, H, k, 0, 32, 0)
        _send(replies, ack, digest)

    # Node can only finish its writer after it observes reply EOF. Waiting
    # for request EOF before closing replies would deadlock that sequence.
    tail = requests.read(1)
    _require(type(tail) is bytes and not tail, "unclean request EOF")
    return dict(observed, originsSha256=sha256(prefixes).hexdigest())
