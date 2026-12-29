# SPDX-License-Identifier: MIT
"""One foreground Linux command. No acquisition, automatic build or fallback."""

from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KIT, BRIDGE = ROOT / "inspect", ROOT / "localstore"
SOURCE_SHA = "a40773b444df8a9d016f8c424e4a982d695a725f9b653eb601bf2d435a6d47b6"
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "OMP_NUM_THREADS": "1",
       "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "CUDA_VISIBLE_DEVICES": "-1"}
USAGE = """flow.py demo NODE CORE NEW_DIR [direct|fast BIN BUILD_JSON_SHA256]
flow.py local NODE CORE JOB_JSON JOB_SHA256 NEW_DIR [BIN]"""
phase = "arguments"


def sources():
    # The supervisor authenticates this entry and isolates its read-only stage.
    raw = (HERE / "sources.json").read_bytes()
    if HERE.name != "workflow" or sha256(raw).hexdigest() != SOURCE_SHA:
        raise ValueError("source inventory")
    for name, pin in json.loads(raw).items():
        p = ROOT / name
        if (p.resolve(strict=True) != p or not p.is_file() or p.stat().st_nlink != 1
                or p.stat().st_size > 1 << 20
                or sha256(p.read_bytes()).hexdigest() != pin):
            raise ValueError("source mismatch")


def module(file, name):
    # Only two sealed, generated-only helpers are loaded through this interface.
    spec = spec_from_file_location(name, file)
    item = module_from_spec(spec)
    spec.loader.exec_module(item)
    return item


def call(*args):
    # Sole foreground command. The supervisor controls the whole process group.
    child = subprocess.run([str(x) for x in args], stdin=subprocess.DEVNULL,
                           capture_output=True, env=ENV, cwd=HERE)
    data = child.stdout
    require(child.returncode == 0 and child.stderr == b"" and 0 < len(data) <= 65536
            and data.endswith(b"\n") and data.count(b"\n") == 1 and b"\r" not in data)
    return parse(data)


def desktop(node, mode, core, mesh, out, *args):
    flags = ["--permission", "--no-addons", f"--allow-fs-read={KIT}",
             f"--allow-fs-read={core}", f"--allow-fs-read={mesh}",
             f"--allow-fs-read={out.parent}", f"--allow-fs-write={out.parent}"]
    if mode == "render":
        flags += [f"--allow-fs-read={p.parent}" for p in args]
    return call(node, *flags, KIT / "desktop/cli.mjs", mode, core, mesh, *args, out)


def select(args):
    global phase
    require(len(args) > 0)
    demo = args[0] == "demo"
    require((demo and len(args) in (4, 7)) or
            (args[0] == "local" and len(args) in (6, 7)))
    require(path(str(ROOT)) == ROOT)
    node, core = path(args[1]), path(args[2])
    require(node.is_file() and os.access(node, os.X_OK) and digest(core, 45632) == CORE)
    out = path(args[3] if demo else args[5], new=True)
    binaries = None
    if len(args) == 7:
        binaries = path(args[5] if demo else args[6])
    # Never create a destination beneath the source tree or build directory.
    require(not out.is_relative_to(ROOT) and
            (binaries is None or not out.is_relative_to(binaries)))
    expected = None
    if demo:
        phase = "generated inputs"
        mode = args[4] if binaries else "desktop"
        require(mode in ("desktop", "direct", "fast"))
        out.mkdir(mode=0o700)
        source = out / "generated"
        source.mkdir(mode=0o700)
        from phantom import create
        design = create(source, module(KIT / "native/example.py", "artificial_plane"),
                        module(BRIDGE / "generated.py", "artificial_store"))
        expected = design.pop("expected")
        doc = dict(format="local-inspect-v1", mode=mode, sign=1, shift=0,
                   meshPath=str(source / "mesh"), groupPath=str(source / "volume"),
                   buildSha256=args[6] if binaries else None,
                   packetSha256=expected["packetSha256"], **design)
        job = out / "generated-job.json"
        job_sha = write_new(job, encode(doc))
    else:
        phase = "registered job"
        job, job_sha = path(args[3]), args[4]
        raw = read(job, 65536)
        require(pin(job_sha) and sha256(raw).hexdigest() == job_sha)
        doc = parse(raw)
    mesh, group = registration(doc)
    require((binaries is not None) == (doc["mode"] != "desktop"))
    require(not any(out.is_relative_to(v) for v in (mesh, group)))
    if not demo:
        out.mkdir(mode=0o700)
    return node, core, binaries, out, doc, mesh, group, job, job_sha, expected


def execute(args):
    global phase
    import request as desktop_request
    from index_check import locations, snapshot, verify_indexes
    from packet_check import verify_packet
    from product import check_deck

    node, core, binaries, out, doc, mesh, group, job, job_sha, expected = select(args)
    phase = "input identity"
    mode, bounds, shape, g = doc["mode"], doc["target"], doc["shape"], doc["group"]
    box = [*shape, *(bounds[k] for k in ("x", "y", "width", "height"))]
    sites = bounds["width"] * bounds["height"]
    build = check_build(binaries, doc["buildSha256"], KIT, mode)
    initial = inputs(doc, mesh, group, core)

    phase = "planning"
    plan = out / "plan" / "request"
    plan.parent.mkdir(mode=0o700)
    planned = desktop(node, "plan", core, mesh, plan, *box)
    req = plan / "request.json"
    require([p.name for p in plan.iterdir()] == ["request.json"])
    data = read(req, desktop_request.MAX_BYTES)
    request_sha = sha256(data).hexdigest()
    q = desktop_request.parse(data, request_sha)
    keys = q["keys"]
    require(q["target"] == bounds and q["shape"] == shape and q["parent"]["step"] == doc["step"]
            and len(keys) <= 6144 and
            encode(planned) == encode(dict(ok=True, mode="plan", keys=len(keys),
                geometry=q["geometry"], sites=sites, bytes=len(data))))
    require(inputs(doc, mesh, group, core) == initial)
    shards = locations(group, keys)
    versions = snapshot(shards)

    phase = "local preparation"
    donors = out / "donors"
    # Only this child needs the optional installed vc-delta3d package.
    flags = ["-I", "-B"] + (["-S"] if g["codec"] == "raw" else [])
    prepared = call(sys.executable, *flags, BRIDGE / "prepare.py", req, request_sha,
                    group, g["name"], g["groupSha256"], g["arraySha256"], donors)
    phase = "packet verification"
    require(read(req, len(data)) == data)
    packet = verify_packet(donors, q, request_sha, g, prepared)
    if doc["packetSha256"] is not None:
        require(doc["packetSha256"] == packet["packetSha256"])
    index_sha = verify_indexes(shards, versions, keys, prepared, g["codec"] == "raw")
    require(snapshot(shards) == versions and inputs(doc, mesh, group, core) == initial)
    listing = donors / "list.txt"
    if expected:
        require(len(keys) == expected["keys"] and packet["stored"] == 3 and packet["fills"] == 1
                and prepared["bodyReads"] == 1 and prepared["shards"] == 1)
    phase = "render"
    dest = out / "result" / "inspection"
    dest.parent.mkdir(mode=0o700)
    native = None
    if mode == "desktop":
        report = desktop(node, "render", core, mesh, dest, req, listing)
        require([p.name for p in dest.iterdir()] == ["deck.itd"])
        loads = report["loads"]
        require(type(loads) is int and len(keys) <= loads <= 17*8*sites)
        expect = dict(ok=True, mode="render", geometry=q["geometry"], sites=sites,
                      keys=len(keys), loads=loads, supported=report["supported"], bytes=32+18*sites)
        require(encode(report) == encode(expect))
    else:
        from native_check import verify_native
        report = call(sys.executable, "-I", "-B", "-S", KIT / "native/run.py", mode,
                      node, binaries, core, mesh, listing, *box, dest)
        phase = "native receipt"
        verify_native(dest, mode, q, doc["meshSha256"], packet, report, build)
        native = parse(read(dest / "COMPLETE.json", 65536))
        require(native["inputs"]["sourceBytes"] ==
                sum((mesh / n).stat().st_size for n in LEAVES))

    phase = "independent reopen"
    product = check_deck(dest / "deck.itd", bounds, report["supported"], native=native)
    require(product["bytes"] == report["bytes"] and product["supported"] <= q["geometry"])
    if native is not None:
        require(report["sha256"] == product["sha256"])
    if expected:
        require(product["sha256"] == expected["deckSha256"]
                and product["supported"] == expected["supported"])
    phase = "final custody"
    require(verify_packet(donors, q, request_sha, g, prepared) == packet)
    require(snapshot(shards) == versions and read(req, len(data)) == data
            and digest(job, 65536) == job_sha and inputs(doc, mesh, group, core) == initial)
    require(check_build(binaries, doc["buildSha256"], KIT, mode) == build)
    sources()
    phase = "receipt"
    record = dict(format="local-inspect-result-v1", complete=True, generated=expected is not None,
                  mode=mode, jobSha256=job_sha, sourcesSha256=SOURCE_SHA, coreSha256=CORE,
                  buildSha256=doc["buildSha256"], requestSha256=request_sha,
                  preboundPacket=doc["packetSha256"] is not None,
                  indexSha256=index_sha, indexReadbackBytes=65540*len(shards),
                  parent=q["parent"], knotSha256=q["knotSha256"],
                  raysSha256=q["raysSha256"], plan=planned, prepare=prepared,
                  packet=packet, renderer=report, product=product)
    if native is not None:
        record["nativeReceiptSha256"] = digest(dest / "COMPLETE.json", 65536)
    receipt = write_new(out / "verified.json", encode(record))
    return dict(complete=True, generated=record["generated"], mode=mode,
                verifiedSha256=receipt, deckSha256=product["sha256"],
                bytes=product["bytes"], supported=product["supported"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(USAGE)
        raise SystemExit(0)
    try:
        if not (sys.platform == "linux" and sys.byteorder == "little" and
                sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
                and sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site
                and not sys.flags.optimize):
            raise ValueError("expected CPython 3.12 -I -B -S")
        os.umask(0o077)
        phase = "software"
        sources()
        sys.path[:0] = [str(HERE), str(BRIDGE)]
        from contract import (CORE, LEAVES, check_build, digest, encode, inputs, parse,
                              path, pin, read, registration, require, write_new)
        phase = "arguments"
        result = execute(sys.argv[1:])
        sys.stdout.buffer.write(encode(result))
        sys.stdout.buffer.flush()
    except Exception:
        sys.exit("Local inspection refused during " + phase + ". Withhold all products.")
