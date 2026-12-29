"""Private one-shot transport for two trusted, direct local executables.

The controller owns both children. Only the CPU child loads the native runtime.
No inference happens on the controller's watchdog or dialogue threads. A stalled
native call therefore cannot hold the watchdog's interpreter lock.

Use actual executables, including on Windows. A launcher that starts a further
process (including a redirecting venv stub) breaks direct-child containment.
Popen itself and OS failure to deliver a kill are outside Python's time bounds.
"""

from concurrent.futures import Future
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Event, Thread
from time import monotonic


class TransportError(RuntimeError):
    """No completion can be established for this attempt."""


_IN = 17 * 256 * 256 * 4
_OUT = 256 * 256 * 4
_MAX_RECORD = 4096
_STEP = 90.0
_REAP = 5.0


def _require(ok, reason):
    if not ok:
        raise TransportError(reason)


def _take(src, size):
    data = bytearray(size)
    remaining = memoryview(data)
    while remaining:
        count = src.readinto(remaining)
        _require(type(count) is int and 0 < count <= len(remaining), "short CPU frame")
        remaining = remaining[count:]
    return bytes(data)


def _put(dst, *pieces):
    for item in pieces:
        remaining = memoryview(item)
        while remaining:
            count = dst.write(remaining)
            _require(type(count) is int and 0 < count <= len(remaining), "short CPU write")
            remaining = remaining[count:]
    dst.flush()


def _record(calls, pins):
    _require(type(calls) is int and calls >= 0 and type(pins) is dict and pins,
             "missing CPU custody")
    data = json.dumps(dict(calls=calls, pins=pins), ensure_ascii=True, sort_keys=True,
                      allow_nan=False, separators=(",", ":")).encode("ascii")
    _require(len(data) <= _MAX_RECORD, "oversized CPU custody")
    return data


def _worker_io(owner, max_calls, requests, replies):
    # The worker only accepts exact-sized normalized tensors and an explicit
    # final marker plus EOF. It never receives a path, shape or selector here.
    calls = 0
    try:
        _require(type(max_calls) is int and 0 <= max_calls < 2**53 and max_calls % 2 == 0,
                 "invalid CPU budget")
        while True:
            tag = _take(requests, 1)
            if tag == b"F":
                _require(calls % 2 == 0 and requests.read(1) == b"", "unclean CPU finish")
                break
            _require(tag == b"P" and calls < max_calls, "invalid CPU request")
            result = owner.predict(_take(requests, _IN))
            _require(type(result) is bytes and len(result) == _OUT, "invalid CPU response")
            _put(replies, b"R", result)
            del result
            calls += 1
    finally:
        retired = owner.close()
    _require(retired is True and type(owner.calls) is int and owner.calls == calls,
             "CPU retirement failed")
    data = _record(calls, owner.pins)
    _put(replies, b"D", len(data).to_bytes(4, "little"), data)


def worker(owner, *, max_calls):
    """Serve the fixed private worker command, then let the interpreter exit.

    Use only in the separate CPU process with dedicated pipe stdin/stdout.
    A successful return is None. Errors must propagate to a nonzero exit.
    """
    with os.fdopen(0, "rb", buffering=0, closefd=False) as requests, \
         os.fdopen(1, "wb", buffering=0, closefd=False) as replies:
        _worker_io(owner, max_calls, requests, replies)


def _quiet(stream):
    # One unexpected byte disqualifies the process, even if it later exits 0.
    # Never echo, retain or buffer unbounded diagnostics.
    _require(stream.read(1) == b"", "unexpected child output")


class _Owner:
    """Controller proxy. Only a clean worker exit publishes the final pins."""

    def __init__(self, group, process, quiet):
        self._group = group
        self._process = process
        self._quiet = quiet
        self._closed = False
        self._pending = False
        self.calls = 0
        self.pins = None

    def predict(self, data):
        _require(not self._closed and not self._pending
                 and type(data) is bytes and len(data) == _IN,
                 "invalid proxy request")
        self._group.checkpoint()
        # If a frame breaks, never try to send a finish across the same
        # stream. The worker may still be blocked writing its old response.
        self._pending = True
        _put(self._process.stdin, b"P", data)
        _require(_take(self._process.stdout, 1) == b"R", "wrong CPU response")
        result = _take(self._process.stdout, _OUT)
        self._group.checkpoint()
        self._pending = False
        self.calls += 1
        return result

    def close(self):
        _require(not self._closed, "CPU owner already retired")
        self._closed = True
        _require(not self._pending and self.calls % 2 == 0, "incomplete CPU exchange")
        self._group.checkpoint()
        process = self._process
        _put(process.stdin, b"F")
        process.stdin.close()
        _require(_take(process.stdout, 1) == b"D", "missing CPU finish")
        size = int.from_bytes(_take(process.stdout, 4), "little")
        _require(0 < size <= _MAX_RECORD, "invalid CPU custody length")
        raw = _take(process.stdout, size)
        _quiet(process.stdout)
        _require(process.wait() == 0, "CPU exit failed")
        self._quiet.result()
        try:
            pins = json.loads(raw.decode("ascii"))["pins"]
            # Exact canonical equality checks count, keys and duplicate fields.
            _require(raw == _record(self.calls, pins), "CPU custody mismatch")
        except (ValueError, KeyError, TypeError, RecursionError):
            raise TransportError("malformed CPU custody") from None
        self._group.checkpoint()
        self.pins = pins
        return True


def _command(argv):
    _require(isinstance(argv, (tuple, list)) and len(argv) > 1, "missing child command")
    args = tuple(os.fspath(arg) for arg in argv)
    _require(all(type(s) is str and s and "\0" not in s for s in args)
             and Path(args[0]).is_absolute(), "need direct absolute executable")
    if os.name == "nt":
        _require(args[0].lower().endswith(".exe"), "need direct Windows executable")
    return args


def _node_command(argv, mode):
    # paths.argv owns the filesystem checks. At the launch boundary require
    # the exact positional grant vector, without extra switches or preloads.
    args = _command(argv)
    _require(len(args) == (18 if mode == "plan" else 19), "invalid Node command size")
    entry = Path(args[10])
    kit = entry.parent.parent
    core, mesh, blocks, volume, preset, job = args[12:18]
    reads = (str(kit), core, mesh, blocks, volume, job)
    rights = ("--permission", "--no-addons", *(f"--allow-fs-read={p}" for p in reads),
              f"--allow-fs-write={job}")
    _require(Path(args[0]).name == ("node.exe" if os.name == "nt" else "node")
             and args[1:10] == rights and all(Path(p).is_absolute() for p in reads)
             and args[10] == str(kit / "run" / "entry.cjs")
             and args[11] == mode and preset in ("1", "5", "7")
             and (mode == "plan" or re.fullmatch("[0-9a-f]{64}", args[18])),
             "invalid Node entry or grants")
    return args


def _cpu_command(argv):
    if os.name == "nt":
        _require(sys.prefix == sys.base_prefix, "use the native base Python executable")
    args = _command(argv)
    _require(len(args) in (7, 9) and args[:5] == (
        sys.executable, "-I", "-B", str(Path(__file__).with_name("inktab.py").resolve()), "_worker"
    ), "invalid CPU entry")
    _require(re.fullmatch(r"[1-9][0-9]{0,9}", args[5]) and int(args[5]) < 2**31
             and int(args[5]) % 2 == 0, "invalid CPU cap")
    _require((len(args) == 7 and args[6] == "standin" and args[5] == "2") or (
        len(args) == 9 and args[6] == "model" and Path(args[7]).is_absolute()
        and re.fullmatch("[0-9a-f]{64}", args[8])), "invalid CPU binding")
    return args


class _Group:
    """A single calling thread watches finite, blocking child pipe operations."""

    def __init__(self, deadline):
        _require(type(deadline) in (int, float) and math.isfinite(deadline),
                 "invalid wall deadline")
        self._deadline = deadline
        self._until = deadline
        self._children = []
        self._tasks = []
        self._changed = Event()

    def __enter__(self):
        self.checkpoint()
        return self

    def checkpoint(self):
        now = monotonic()
        _require(now < self._until, "transport deadline expired")
        self._until = min(self._deadline, now + _STEP)

    def background(self, operation, *args):
        future = Future()

        def perform():
            try:
                future.set_result(operation(*args))
            except BaseException as exc:
                future.set_exception(exc)
            finally:
                self._changed.set()

        thread = Thread(target=perform, daemon=True)
        self._tasks.append((thread, future))
        thread.start()
        return future

    def launch(self, args, *, cpu=False):
        self.checkpoint()
        env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
        if cpu:
            env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", ORT_DISABLE_TELEMETRY="1")
        process = subprocess.Popen(
            args, executable=args[0], shell=False, close_fds=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            # Keep the invoking directory out of both children. Each entry
            # lives in the corresponding stationary trusted source tree.
            cwd=str(Path(args[3 if cpu else 10]).parent),
            text=False, bufsize=0, env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self._children.append(process)
        self.checkpoint()
        return process, self.background(_quiet, process.stderr)

    def wait(self):
        # The controller never waits on one blocking child or on one pipe.
        while True:
            self._changed.clear()
            complete = True
            for _, future in self._tasks:
                if future.done():
                    future.result()
                else:
                    complete = False
            for process in self._children:
                status = process.poll()
                _require(status in (None, 0), "child exited unsuccessfully")
                if status is None:
                    complete = False
            remaining = self._until - monotonic()
            _require(remaining > 0, "transport deadline expired")
            if complete:
                return
            self._changed.wait(min(remaining, 0.025))

    def __exit__(self, *_):
        # Kill every surviving peer first. A blocked read or write must be
        # released by closing its *other* end before joining the reader.
        until = monotonic() + _REAP
        clean = True
        for process in self._children:
            try:
                if process.poll() is None:
                    process.kill()
            except OSError:
                clean = False
        for process in self._children:
            try:
                process.wait(timeout=max(0, until - monotonic()))
            except (OSError, subprocess.TimeoutExpired):
                clean = False
        for thread, _ in self._tasks:
            if thread.ident is not None:
                thread.join(max(0, until - monotonic()))
                clean &= not thread.is_alive()
        for process in self._children:
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    stream.close()
                except OSError:
                    clean = False
        _require(clean, "unconfirmed child cleanup")


def plan(argv, *, deadline):
    """Require exit 0 and no output on either stream. Deadline is monotonic."""
    with _Group(deadline) as group:
        node, _ = group.launch(_node_command(argv, "plan"))
        node.stdin.close()
        group.background(_quiet, node.stdout)
        group.wait()


def _dialogue(serve, node, owner):
    summary = serve(node.stdout, node.stdin, owner)
    _require(node.stdin.closed and owner.pins is not None, "incomplete dialogue")
    _quiet(node.stdout)
    _require(type(summary) is dict and type(summary.get("calls")) is int
             and summary["calls"] == owner.calls, "dialogue count mismatch")
    return summary


def run(argv, worker_argv, serve, *, deadline):
    """Invoke the caller's fixed Node run command and CPU worker once.

    serve(requests, replies, owner) closes replies and confirms request EOF.
    owner.pins is None until close confirms retirement, count, empty worker
    stderr, EOF and exit zero. At that point owner.calls and owner.pins are
    available for the parent to retain. The same absolute monotonic deadline
    covers both commands and all pipe traffic. No automatic retry.
    """
    node_args, cpu_args = _node_command(argv, "run"), _cpu_command(worker_argv)
    with _Group(deadline) as group:
        cpu, quiet = group.launch(cpu_args, cpu=True)
        owner = _Owner(group, cpu, quiet)
        node, _ = group.launch(node_args)
        result = group.background(_dialogue, serve, node, owner)
        group.wait()
        return result.result()
