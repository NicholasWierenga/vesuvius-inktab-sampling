# SPDX-License-Identifier: MIT
"""One foreground Linux IBP1 relay between two authenticated, childless tools.

The caller owns executable, argv, environment, mounts, group limits, deadline
and post-close product checks. The synchronous receiver owns frame/CRC checks,
source binding and sidecar acceptance. Its finish() alone sends the trailer.
Cancellation is cooperative during callbacks. Keep every candidate private
until transfer AND the independent outer checks succeed.
"""
from contextlib import ExitStack
import json
import os
import select
import subprocess


_MAX_WIRE = 44 + 6144 * (8 + 4 + 64**3)
_MAX_REPLY = 8192
_TICK_MS = 50


class TransferError(RuntimeError):
    """A refusal, never a valid receipt. No child or callback text is copied."""


class _Stop(Exception):
    pass


def _check_cancel(cancelled):
    if cancelled is not None and cancelled() is not False:
        raise _Stop("cancelled")


def _object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise _Stop("duplicate renderer key")
    return obj


def _no_float(_):
    raise _Stop("noninteger renderer number")


def _report(raw):
    if not raw.endswith(b"\n") or raw.count(b"\n") != 1 or b"\r" in raw:
        raise _Stop("renderer record framing")
    try:
        reply = json.loads(raw[:-1].decode("utf-8"), object_pairs_hook=_object,
                           parse_float=_no_float, parse_constant=_no_float)
    except (ValueError, RecursionError):
        raise _Stop("renderer record syntax") from None
    if type(reply) is not dict:
        raise _Stop("renderer record type")
    return reply


class _Relay:
    """Poll both diagnostic channels even under renderer backpressure.

    Never select producer stdout while handling a fragment. The kernel bounds
    queued bytes, and a busy producer cannot cause recursive calls to feed.
    """
    def __init__(self, cancelled):
        self.cancelled = cancelled
        self._sent = self.received = 0
        self.tail = b""
        self.writable = self.releasing = self.eof = self.poison = False
        self.reply = bytearray()

    @property
    def sent(self):
        return self._sent

    def _check(self):
        _check_cancel(self.cancelled)
        if self.producer.poll() not in (None, 0):
            raise _Stop("producer exit")
        rc = self.renderer.poll()
        if rc is not None and (rc != 0 or not self.eof):
            raise _Stop("renderer exit")

    def _step(self, stream=None, event=select.POLLIN, timeout=_TICK_MS):
        self._check()
        fd = None if stream is None else stream.fileno()
        if fd is not None:
            self.mux.register(fd, event)
        try:
            events = self.mux.poll(timeout)
        finally:
            if fd is not None:
                self.mux.unregister(fd)
        self._check()
        ready = False
        for key, flags in events:
            if flags & select.POLLNVAL:
                raise _Stop("invalid pipe")
            if key == fd:
                ready = True
                continue
            channel = self.watch[key]
            if channel == "reply" and not self.eof:
                raise _Stop("premature renderer reply")
            count = _MAX_REPLY + 1 - len(self.reply) if channel == "reply" else 1
            try:
                data = os.read(key, count)
            except BlockingIOError:
                continue
            if not data:
                self.mux.unregister(key)
                del self.watch[key]
            elif channel != "reply":
                raise _Stop(channel)
            else:
                self.reply.extend(data)
                if len(self.reply) > _MAX_REPLY:
                    raise _Stop("oversized renderer reply")
        return ready

    def write(self, data):
        if not self.writable or self.poison:
            raise _Stop("inactive sink")
        self.poison = True
        pending = memoryview(data).cast("B")
        size = len(pending)
        if not 0 < size <= self.received - self.sent:
            raise _Stop("relay byte count")
        if self.releasing:
            offset = self.sent - (self.received - 8)
            if pending != self.tail[offset:offset + size]:
                raise _Stop("trailer mismatch")
        dest = self.renderer.stdin
        while pending:
            if not self._step(dest, select.POLLOUT):
                continue
            try:
                n = os.write(dest.fileno(), pending)
            except BlockingIOError:
                continue
            if not 0 < n <= len(pending):
                raise _Stop("renderer write")
            self._sent += n
            pending = pending[n:]
        self.poison = False
        return size

    def _join(self, child):
        while True:
            self._check()
            try:
                if child.wait(timeout=_TICK_MS / 1000) != 0:
                    raise _Stop("child exit")
                return
            except subprocess.TimeoutExpired:
                # A tool may close its output channels well before returning.
                self._step(timeout=0)

    def run(self, producer, renderer, feed, finish):
        self.producer, self.renderer = producer, renderer
        self.mux, self.watch = select.poll(), {}
        for stream, channel in ((producer.stderr, "producer diagnostic"),
                                (renderer.stderr, "renderer diagnostic"),
                                (renderer.stdout, "reply")):
            fd = stream.fileno()
            os.set_blocking(fd, False)
            self.mux.register(fd, select.POLLIN)
            self.watch[fd] = channel
        src = producer.stdout
        os.set_blocking(src.fileno(), False)
        os.set_blocking(renderer.stdin.fileno(), False)
        while True:
            if not self._step(src):
                continue
            try:
                data = os.read(src.fileno(), min(65536, _MAX_WIRE + 1 - self.received))
            except BlockingIOError:
                continue
            if not data:
                break
            self.received += len(data)
            if self.received > _MAX_WIRE:
                raise _Stop("IBP1 size")
            self.tail = (self.tail + data[-8:])[-8:]
            self.writable = True
            if feed(data) is not None or self.poison:
                raise _Stop("fragment acceptance")
            self.writable = False

        while producer.stderr.fileno() in self.watch:
            self._step()
        self._join(producer)
        src.close()
        producer.stderr.close()
        self._step(timeout=0)
        if self.received < 44 or self.sent != self.received - 8 or self.tail[:4] != b"DONE":
            raise _Stop("withheld trailer")
        self.releasing = self.writable = True
        proof = finish()
        self.writable = False
        if type(proof) is not dict or self.poison or self.sent != self.received:
            raise _Stop("terminal acceptance")
        self._step(timeout=0)
        renderer.stdin.close()
        self.eof = True
        while self.watch:
            self._step()
        self._join(renderer)
        return proof, _report(self.reply)


def _command(argv, env):
    if (type(argv) not in (list, tuple) or not argv or
            any(type(a) is not str or "\0" in a for a in argv) or
            not os.path.isabs(argv[0]) or type(env) is not dict or
            any(type(k) is not str or not k or "=" in k or "\0" in k or
                type(v) is not str or "\0" in v for k, v in env.items())):
        raise _Stop("command contract")
    return tuple(argv), dict(env)


def _stop(child):
    if child.poll() is None:
        child.kill()


def transfer(*, producer_argv, renderer_argv, producer_env, renderer_env, cwd,
             receiver, cancelled=None):
    """Return (proof, renderer_report) only after two clean exits and pipe EOF.

    receiver(sink) returns (feed, finish). feed(bytes) consumes a complete
    arbitrary fragment and returns None. finish() checks independent source
    evidence, writes exactly the withheld eight bytes, and returns a dict.
    sink.write(bytes_like) returns the full count or refuses. sink.sent is
    cumulative. Optional cancelled() must return exactly False to continue.
    """
    try:
        pa, pe = _command(producer_argv, producer_env)
        ra, re = _command(renderer_argv, renderer_env)
        cwd = os.fspath(cwd)
        if type(cwd) is not str or not os.path.isabs(cwd) or "\0" in cwd:
            raise _Stop("working directory")
        _check_cancel(cancelled)
        relay = _Relay(cancelled)
        feed, finish = receiver(relay)
        if not callable(feed) or not callable(finish):
            raise _Stop("receiver contract")
        opts = dict(cwd=cwd, shell=False, close_fds=True, bufsize=0,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # On failure kill both before waiting or allowing renderer stdin EOF.
        # Popen context exit alone could wait forever on a blocked writer.
        with ExitStack() as files, ExitStack() as reap, ExitStack() as stop:
            def start(argv, env, stdin):
                _check_cancel(cancelled)
                child = subprocess.Popen(argv, env=env, stdin=stdin, **opts)
                stop.callback(_stop, child)
                reap.callback(child.wait)
                for f in (child.stdin, child.stdout, child.stderr):
                    if f is not None:
                        files.callback(f.close)
                return child

            renderer = start(ra, re, subprocess.PIPE)
            producer = start(pa, pe, subprocess.DEVNULL)
            try:
                result = relay.run(producer, renderer, feed, finish)
            finally:
                relay.writable = False
        _check_cancel(cancelled)
        return result
    except _Stop as exc:
        reason = str(exc)
    except Exception:
        reason = "transfer or callback refused"
    raise TransferError(reason)
