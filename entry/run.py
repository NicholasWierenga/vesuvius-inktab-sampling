# SPDX-License-Identifier: MIT
"""First-use direct inspection in an authenticated read-only Linux stage."""
from hashlib import sha256
import os
from pathlib import Path
import signal
import subprocess
import sys


HERE = Path(__file__).absolute().parent
ROOT = HERE.parent
ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", OMP_NUM_THREADS="1",
           OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="-1")
USAGE = "run.py local NODE CORE JOB_JSON JOB_SHA256 NEW_DIR BIN_DIR"
phase = "invocation"


def _ready():
    if not (sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
            and sys.platform == "linux" and sys.byteorder == "little"
            and sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site
            and not sys.flags.optimize and Path(sys.executable).is_absolute()
            and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL
            and HERE.name == "entry" and HERE.resolve(strict=True) == HERE):
        raise ValueError("expected trusted isolated CPython 3.12")


def pair(admission, plan):
    """Only the consumer starts the producer and receiver."""
    from contract import parse, require
    a = admission
    folder = a.out / "plan"
    args = [sys.executable, "-I", "-B", "-S", ROOT / "consumer/run.py",
            a.job, a.job_sha, folder / "request/request.json", plan["requestSha256"],
            folder / "grid.sk20", plan["gridSha256"], a.binaries, a.out / "pair"]
    child = subprocess.Popen(args, cwd=ROOT / "consumer", env=ENV, umask=0o077,
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        line, err = child.communicate(timeout=600)
    except BaseException:
        # Only this invocation's private session. Require outer limits
        # covering hard termination and blocked filesystem operations.
        if child.returncode is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
        raise
    finally:
        child.stdout.close()
        child.stderr.close()
    require(child.returncode == 0 and not err and 0 < len(line) <= 65536
            and line.endswith(b"\n") and line.count(b"\n") == 1 and b"\r" not in line)
    return parse(line)


def _members(folder, names):
    from contract import require
    require(folder.resolve(strict=True) == folder and folder.is_dir()
            and {p.name for p in folder.iterdir()} == set(names))


def run(argv):
    global phase
    _ready()
    if len(argv) != 7 or argv[0] != "local":
        raise ValueError(USAGE)
    phase = "software"
    sys.path.insert(0, str(HERE))
    import roster
    sources = roster.snapshot(ROOT)
    sys.path[1:1] = [str(ROOT / "workflow"), str(ROOT / "localstore")]
    import contract as c
    import build
    import planning
    import receipt
    import registration
    import station
    import validation

    ids = {path.relative_to(ROOT).as_posix(): pin for path, pin in sources.items()}
    source_sha = sha256(c.encode(ids)).hexdigest()
    phase = "registration"
    a = registration.admit(*argv[1:], root=ROOT)
    doc, out = a.doc, a.out
    guard = station.Station(a, sources=sources)
    phase = "build"
    binaries = build.bind(a.binaries, doc["buildSha256"])
    guard.bind(a.binaries / "build.json", doc["buildSha256"], 16384)
    for name, pin in binaries["binaries"].items():
        guard.bind(a.binaries / name, pin, 64 << 20)

    phase = "geometry"
    out.mkdir(mode=0o700)
    plan = planning.prepare(a.node, a.core, doc, out, ROOT / "inspect")
    q = plan["request"]
    request = out / "plan/request/request.json"
    grid = out / "plan/grid.sk20"
    guard.bind(request, plan["requestSha256"], 1 << 21)
    guard.bind(grid, plan["gridSha256"], 64 + 24 * 79**2)
    guard.bind(out / "plan/mesh-request.json", plan["meshRequestSha256"], 65536)
    guard.select(q["keys"])
    guard.check()

    phase = "stream"
    paired = pair(a, plan)
    folder = out / "pair"
    _members(folder, {"producer.json", "candidate.itd"})
    sidecar = folder / "producer.json"
    sender = receipt.validate_pair(a, plan, paired, c.read(sidecar, 65536))
    guard.bind(sidecar, paired["sourceSha256"], 65536)
    guard.check()
    planning.recheck(out, plan)

    phase = "independent reopen"
    candidate = folder / "candidate.itd"
    identity = c.stamp(candidate)
    c.require(identity[2] == paired["product"]["bytes"])
    # Fresh, private single-writer tree. Do not copy the deck or publish
    # a completion record until both independent checks have succeeded.
    result = out / "result"
    result.mkdir(mode=0o700)
    target = result / "inspection"
    target.mkdir(mode=0o700)
    deck = target / "deck.itd"
    candidate.rename(deck)
    version = c.stamp(deck)
    c.require(version[:4] == identity[:4])
    verified = validation.verify(request=request, grid=grid, deck=deck,
                                 equal=a.binaries / "equal",
                                 equal_sha256=binaries["binaries"]["equal"],
                                 paired=paired, env=ENV)
    product = verified["product"]
    c.require(verified["gridSha256"] == plan["gridSha256"]
              and verified["requestSha256"] == plan["requestSha256"]
              and paired["renderer"]["validityCrc32"] == plan["validityCrc32"]
              and c.encode(product) == c.encode(paired["product"]))

    phase = "final custody"
    planning.recheck(out, plan)
    c.require(build.bind(a.binaries, doc["buildSha256"]) == binaries)
    c.require(roster.snapshot(ROOT) == sources)
    evidence = guard.finish(sender)
    c.require(evidence["shards"] == sender["shards"]
              and evidence["indexSha256"] == paired["indexSha256"]
              and evidence["indexReadbackBytes"] == paired["indexReadbackBytes"])
    _members(out, {"plan", "pair", "result"})
    _members(folder, {"producer.json"})
    _members(result, {"inspection"})
    _members(target, {"deck.itd"})
    c.require(c.stamp(deck) == version)

    phase = "receipt"
    record = dict(format="local-inspect-stream-v1", complete=True, mode=doc["mode"],
                  jobSha256=a.job_sha, sourcesSha256=source_sha, coreSha256=c.CORE,
                  buildSha256=doc["buildSha256"], requestSha256=plan["requestSha256"],
                  gridSha256=plan["gridSha256"], meshRequestSha256=plan["meshRequestSha256"],
                  preboundPacket=doc["packetSha256"] is not None,
                  parent=q["parent"], knotSha256=q["knotSha256"], raysSha256=q["raysSha256"],
                  plan=plan["plan"], pack=plan["pack"], producer=sender,
                  renderer=paired["renderer"], wire=paired["wire"], pair=paired,
                  readback=verified["readback"], product=product, **evidence)
    receipt_sha = c.write_new(out / "verified.json", c.encode(record))
    c.require(c.stamp(deck) == version)
    return dict(complete=True, mode=doc["mode"], verifiedSha256=receipt_sha,
                deckSha256=product["sha256"], bytes=product["bytes"], supported=product["supported"])


def _stop(*_):
    raise InterruptedError("interrupted")


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(USAGE)
        raise SystemExit(0)
    try:
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGALRM, _stop)
        signal.alarm(1320)
        result = run(sys.argv[1:])
        from contract import encode
        sys.stdout.buffer.write(encode(result))
        sys.stdout.buffer.flush()
        signal.alarm(0)
    except (Exception, KeyboardInterrupt):
        sys.exit(f"Streaming inspection refused during {phase}. Withhold this directory.")
