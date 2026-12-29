# SPDX-License-Identifier: MIT
"""Send a registered local pitch-20 request through a single blocking IBP1 writer."""
import re

import bridge
import prepare
from continuousD.binding import bind
from continuousD.delivery import deliver

from .framing import Meter
from .schedule import audit


def send_plan(out, *, request, request_pin, group, name, group_pin, array_pin,
              approved_packet=None, cancelled=None, confirm=None):
    """Return a flat provisional sender receipt. The caller owns out on every exit.

    Supply a pinned plan and headers for an authenticated stationary local store.
    An optional packet pin binds the ordered list and decoded body digests.
    confirm() checks external custody on entry and before the trailer, returning
    None or raising. cancelled() returns a bool and cannot interrupt a system call.
    Close even on failure. Never retry this stream or accept this receipt alone.
    """
    if not callable(getattr(out, "write", None)):
        raise TypeError("expected a blocking binary writer")
    if any(f is not None and not callable(f) for f in (cancelled, confirm)):
        raise TypeError("expected callable controls")
    if approved_packet is not None and (type(approved_packet) is not str or
                                        not re.fullmatch("[0-9a-f]{64}", approved_packet)):
        raise ValueError("invalid packet pin")

    def guard():
        if cancelled is not None:
            stop = cancelled()
            if type(stop) is not bool:
                raise TypeError("expected boolean cancellation")
            if stop:
                raise InterruptedError("IBP1 delivery cancelled")

    def custody():
        guard()
        if confirm is not None and confirm() is not None:
            raise ValueError("external confirmation must return None")
        guard()

    custody()
    b = bind(prepare, request, request_pin, group, name, group_pin, array_pin)
    if b.step != 20:
        raise ValueError("IBP1 native rendering requires pitch 20")
    meter = Meter(out, b.shape, b.target, b.keys, guard)
    stats = None

    def source(emit):
        nonlocal stats
        # Delivery closes and rebinds the selected shards. Meter verifies the
        # physical padding of each actual frame at its observed table ordinal.
        stats = deliver(prepare, b.level, b.layout, b.keys, emit, guard)
        b.recheck()
        guard()
        return stats

    packet = bridge.send(meter, b.shape, b.target, b.keys, source,
                         approved_packet=approved_packet)

    def check(facts):
        # Even a zero-body header is now out. The trailer is still private.
        if audit(prepare, b.keys, meter.ordinals, stats) is not facts["canonicalOrder"]:
            raise ValueError("inconsistent delivery order")
        custody()
        b.recheck()
        guard()

    final = meter.finish(packet, before_commit=check)
    guard()  # A late stop voids the receipt even if all bytes were accepted.
    return dict(ok=True, protocol="IBP1", requestSha256=request_pin,
                groupSha256=group_pin, arraySha256=array_pin,
                bindingSha256=b.binding_sha256, shape=list(b.shape),
                target=dict(zip(("x", "y", "width", "height"), b.target)),
                step=b.step, keys=len(b.keys), **stats, **final)
