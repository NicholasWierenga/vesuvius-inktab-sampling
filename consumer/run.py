# SPDX-License-Identifier: MIT
"""One IBP1 handoff. The trusted entry owns the full job and final publication."""
from hashlib import sha256
import os
from pathlib import Path
import signal
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KIT, PRODUCER = ROOT / "inspect", ROOT / "producer/run.py"
ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", CUDA_VISIBLE_DEVICES="-1",
           OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1",
           OMP_NUM_THREADS="1", OMP_THREAD_LIMIT="1", OMP_DYNAMIC="FALSE")
NATIVE = dict(ENV, OMP_NUM_THREADS="4", OMP_THREAD_LIMIT="4")
USAGE = "run.py JOB_JSON JOB_SHA256 REQUEST REQUEST_SHA256 GRID GRID_SHA256 BIN_DIR NEW_PAIR_DIR"
phase = "arguments"
stopping = False


def cancel(_signal, _frame):
    global stopping
    stopping = True


def cancelled():
    return stopping


def active():
    if cancelled():
        raise InterruptedError("consumer cancelled")


def execute(args):
    global phase
    import build
    import deck
    import request
    import source_check
    import transport
    from contract import (LEAVES, digest, encode, parse, path, pin, read,
                          registration, require, stamp)
    from frames import Frames
    from native_check import _grid

    require(len(args) == 8)
    job_arg, job_sha, req_arg, req_sha, grid_arg, grid_sha, bins_arg, pair_arg = args
    require(all(pin(v) for v in (job_sha, req_sha, grid_sha)))
    job, req, grid, bins = map(path, (job_arg, req_arg, grid_arg, bins_arg))
    pair = path(pair_arg, new=True)
    require(bins.is_dir() and path(str(ROOT)) == ROOT and HERE.name == "consumer")
    require(os.path.isabs(sys.executable) and os.access(sys.executable, os.X_OK))
    active()

    phase = "job and plan"
    raw = read(job, 65536)
    require(sha256(raw).hexdigest() == job_sha)
    doc = parse(raw)
    mesh, group = registration(doc)
    mode = doc["mode"]
    require(mode in ("direct", "fast") and doc["step"] == 20)
    require(not any(pair.is_relative_to(p) for p in (mesh, group, ROOT, bins)))
    require(not any(p.is_relative_to(src) for p in (req, grid) for src in (mesh, group)))
    qbytes = read(req, request.MAX_BYTES)
    q = request.parse(qbytes, req_sha)
    require(q["shape"] == doc["shape"] and q["target"] == doc["target"]
            and q["parent"]["step"] == 20 and len(q["keys"]) <= 6144)
    parent = q["parent"]
    require(12 * parent["w"] * parent["h"] <= 96 << 20)
    grid_bytes = read(grid, 64 + 24 * 79**2)
    require(sha256(grid_bytes).hexdigest() == grid_sha)
    # Entry binds knot and ray identity to its fresh plan and independent
    # regional/full-source grid comparison. Here verify the exact same grid.
    sites, _ = _grid(grid_bytes, parent["w"], parent["h"], **q["target"])
    require(sites == q["geometry"])

    phase = "software and source"
    def approved_build():
        return build.verify(KIT, HERE, bins, doc["buildSha256"], mode)

    tools = approved_build()
    # The issuer independently authenticates the complete, trusted software
    # tree. Compare stamps here for routine path replacements during transfer.
    inputs = (job, req, grid, PRODUCER, *(mesh / n for n in LEAVES),
              bins / "build.json", bins / mode, bins / "equal")
    versions = tuple(map(stamp, inputs))
    before = source_check.snapshot(group, q)

    def confirm():
        active()
        require({p.name for p in mesh.iterdir()} == set(LEAVES))
        require(tuple(map(stamp, inputs)) == versions)
        require(read(job, 65536) == raw and read(req, request.MAX_BYTES) == qbytes
                and read(grid, len(grid_bytes)) == grid_bytes)
        require(source_check.snapshot(group, q) == before)
        active()

    confirm()
    pair.mkdir(mode=0o700)
    receipt, candidate = pair / "producer.json", pair / "candidate.itd"
    pair_info = pair.lstat()
    require(not any(pair.iterdir()) and pair.resolve(strict=True) == pair)
    options = ["-I", "-B"]
    if doc["group"]["codec"] == "raw":
        options.append("-S")
    writer = [sys.executable, *options, str(PRODUCER), str(job), job_sha, str(req), req_sha,
              str(receipt)]
    renderer = [str(bins / mode), "render-pipe", *map(str, q["shape"]), str(grid),
                "-", str(candidate), "4"]

    def pair_unchanged(names):
        require(pair.resolve(strict=True) == pair and os.path.samestat(pair_info, pair.lstat())
                and set(pair.iterdir()) == names)

    def receiver(sink):
        stream = Frames(sink, q)

        def finish():
            global phase
            phase = "sender and source verification"
            evidence = {}

            def authorize(wire):
                # At this point the producer has closed, and the renderer
                # cannot proceed without the withheld final eight bytes.
                require(sink.sent + 8 == wire["wireBytes"])
                pair_unchanged({receipt})
                confirm()
                proof = source_check.verify(path=receipt, request=q, request_sha=req_sha,
                          group=group, binding=doc["group"], wire=wire, before=before,
                          approved_packet=doc["packetSha256"])
                sender = proof.pop("sender")
                require(read(receipt, 65536) == encode(sender))
                evidence.update(producer=sender, wire=wire, **proof)
                confirm()

            facts = stream.finish(authorize)
            require(encode(evidence["wire"]) == encode(facts) and sink.sent == facts["wireBytes"])
            phase = "renderer close"
            return evidence

        return stream.feed, finish

    phase = "transfer"
    evidence, report = transport.transfer(
        producer_argv=writer, renderer_argv=renderer, producer_env=ENV, renderer_env=NATIVE,
        cwd=pair, receiver=receiver, cancelled=cancelled)
    active()
    phase = "provisional readback"
    pair_unchanged({receipt, candidate})
    final_versions = stamp(receipt), stamp(candidate)
    product = deck.provisional(deck=candidate, renderer=report, request=q, wire=evidence["wire"],
                               mode=mode, grid=grid)
    phase = "closing checks"
    confirm()
    require(approved_build() == tools and read(receipt, 65536) == encode(evidence["producer"])
            and digest(receipt, 65536) == evidence["sourceSha256"])
    pair_unchanged({receipt, candidate})
    require((stamp(receipt), stamp(candidate)) == final_versions)
    active()
    return encode(dict(ok=True, renderer=report, product=product, **evidence))


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(USAGE)
        raise SystemExit(0)
    try:
        if not (sys.platform == "linux" and sys.byteorder == "little"
                and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
                and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
                and not sys.flags.optimize):
            raise ValueError("interpreter")
        # An inherited ignored SIGCHLD can discard child exit status on Linux.
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
            raise ValueError("child status disposition")
        os.umask(0o077)
        signal.signal(signal.SIGINT, cancel)
        signal.signal(signal.SIGTERM, cancel)
        sys.path[:0] = [str(HERE), str(ROOT / "workflow"), str(ROOT / "localstore")]
        answer = execute(sys.argv[1:])
        active()
        sys.stdout.buffer.write(answer)
        sys.stdout.buffer.flush()
        active()
    except Exception:
        if stopping:
            sys.exit("Consumer cancelled. Withhold the private pair.")
        sys.exit("Consumer refused during " + phase + ". Withhold the private pair.")
