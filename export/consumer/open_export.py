"""Verify one exit-zero host job. Inspect it, optionally saving a portable ledger."""
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

# Only the trusted consumer installation supplies code. Never import from a job.
HERE = Path(__file__).resolve().parent
if not all((HERE / p).is_file() for p in ("review.py", "portable/portable.py")):
    print("Install alongside review.py and portable/portable.py.", file=sys.stderr)
    raise SystemExit(2)
sys.path.insert(0, str(HERE / "portable"))
import portable as port

if not hasattr(port, "check_source"):
    print("Install the matching v2 portable reader.", file=sys.stderr)
    raise SystemExit(2)
r, need = port.base, port.need
CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"


def same(a, b):
    # JSON equality with distinct boolean, integer and fractional representations.
    need(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def digest(value):
    need(re.fullmatch("[0-9a-f]{64}", value))
    return value


def members(root, n):
    r.identity(root.lstat(), directory=True)
    with os.scandir(root) as entries:
        names = set()
        for entry in entries:
            need(len(names) < n)
            names.add(entry.name)
    need(len(names) == n)
    return names


def locate(job):
    need(members(job, 5) == {"setup.json", "terminal.json", "result.json", "completed.json", "out"})
    out = job / "out"
    stage, = members(out, 3) - {"receipt.json", "pins.json"}
    need(re.fullmatch("inktab-[A-Za-z0-9]{6}", stage))
    need(members(out / stage, 1) == {"ready"})
    return out / stage / "ready"


def exchange(c, plan, terminal, graph):
    """Check the sealed counters and mode, including a valid zero-call model run."""
    a, seen = c["artifact"], c["observed"]
    result, owner = a["result"], seen["predictor"]
    mode = "standin" if graph is None else "model"
    w, h, k = (r.uint(plan[key], 65536) for key in ("W", "H", "k"))
    need(0 < w*h <= 2**27 and k in (1, 5, 7))
    total = max(1, (w-1)//128) * max(1, (h-1)//128)
    spec = dict(W=w, H=h, k=k)
    same(plan, dict(spec, version=1, jobId=c["jobId"], model="argus-v3", coreSha256=CORE,
                    inputsSha256=digest(a["inputsSha256"]), total=total, maxCalls=2*k*total))
    need(c["limits"].keys() == {"maxCalls", "timeoutSeconds"})
    cap = r.uint(c["limits"]["maxCalls"], 2**31-1)
    need(cap >= 2*k*total and cap % 2 == 0 and r.uint(c["limits"]["timeoutSeconds"], 86400))
    runtime = c["runtime"]
    need(runtime.keys() == {"python", "node", "host", "nodeSha256", "kitSha256"})
    need(runtime["python"] in ("3.12.3", "3.12.16") and runtime["node"] == "26.13.1")
    need(set(runtime["host"]) == {s + ".py" for s in
         "inktab records fixture paths wire transport predictor custody".split()})
    for pin in (runtime["kitSha256"], runtime["nodeSha256"], *runtime["host"].values()):
        digest(pin)

    prefix = terminal["prefixes"]
    need(type(prefix) is list and len(prefix) == total and all(type(n) is int and 0 <= n <= k for n in prefix))
    windows, blanks = sum(prefix), total - prefix.count(k)
    counters = dict(windows=windows, blanks=blanks, attempts=windows+blanks, total=total, done=total)
    transcript = digest(seen["transcript"])
    service = dict(calls=2*windows, windows=windows, transcript=transcript)
    ordered = dict(version=1, jobId=c["jobId"], setupSha256=c["setupSha256"], calls=2*windows,
                   **counters, prefixes=prefix, transcript=transcript)
    encoded = (json.dumps(ordered, separators=(",", ":")) + "\n").encode("ascii")
    need(sha256(encoded).hexdigest() == c["terminalSha256"])
    same(seen, dict(counters, calls=2*windows, transcript=transcript, predictor=owner,
                    originsSha256=sha256(bytes(prefix)).hexdigest()))
    same(a["service"], dict(service, acknowledged=True, replyEOF=True))
    same(result, dict(spec, **counters, hits=result["hits"], pixels=result["pixels"],
                      choice=result["choice"], score=result["score"]))
    need(bool(result["pixels"]) == bool(windows) and (windows or transcript == sha256().hexdigest()))
    if graph is None:
        same(owner, dict(mode=mode, graphSha256=None, graphBytes=0, numpy=None, onnx=None,
                         onnxruntime=None, provider=None))
        need((w, h, k, windows, result["hits"], result["pixels"]) == (49, 33, 1, 1, [0, 1617], 1617))
        need((a["capture"]["id"], a["capture"]["volume"]) == ("generated-flat-49", "generated-z-ramp"))
    else:
        size = r.uint(owner["graphBytes"], 268435456)
        need(size > 0)
        same(owner, dict(mode=mode, graphSha256=digest(graph), graphBytes=size, numpy="2.6.0",
                         onnx="1.24.0", onnxruntime="1.32.0", provider="CPUExecutionProvider"))
    return spec


def inspect(args, job, seal):
    records = {}

    def load(path, limit, pin):
        raw = r.read_small(path, limit)
        actual = sha256(raw).hexdigest()
        need(actual == pin or path == seal and not records)
        need(raw.startswith(b"{") and raw.endswith(b"}\n") and b"\r" not in raw and raw.count(b"\n") == 1)
        records[path] = (limit, actual)
        return r.json_record(raw)

    # Only the caller can attest to host exit zero. Never derive a replacement seal.
    v = load(seal, 512, None)
    mode = "standin" if args.standin else "model"
    need(re.fullmatch("[0-9a-f]{32}", v["jobId"]))
    same(v, dict(complete=True, mode=mode, jobId=v["jobId"], completedSha256=digest(v["completedSha256"])))
    ready = locate(job)
    c = load(job / "completed.json", 1 << 20, v["completedSha256"])
    need(c.keys() == set("version complete mode jobId plan setupSha256 terminalSha256 limits "
                         "runtime workerExitedBeforeAck nodeExited observed artifact".split()))
    need(c["jobId"] == v["jobId"] and c["mode"] == mode)
    same(c["version"], 1)
    need(all(c[key] is True for key in ("complete", "workerExitedBeforeAck", "nodeExited")))
    plan = load(job / "setup.json", 4096, c["setupSha256"])
    same(c["plan"], plan)
    terminal = load(job / "terminal.json", 262144, c["terminalSha256"])
    a = c["artifact"]
    node = load(job / "result.json", 262144, a["resultSha256"])
    receipt = load(job / "out" / "receipt.json", 262144, node["receiptSha256"])
    pins = load(job / "out" / "pins.json", 4096, node["pinsSha256"])
    same(a, dict(node, resultSha256=a["resultSha256"], capture=receipt["capture"], pins=pins))
    spec = exchange(c, plan, terminal, args.graph_sha256)
    files = a["files"]
    same(node, dict(version=1, complete=True, jobId=v["jobId"], setupSha256=c["setupSha256"],
                    coreSha256=CORE, inputsSha256=plan["inputsSha256"], model=plan["model"],
                    service=a["service"], files=files, result=a["result"],
                    pinsSha256=a["pinsSha256"], receiptSha256=pins["receipt"]))
    same(receipt, dict(spec=spec, files=files, result=a["result"], capture=a["capture"]))
    capture = a["capture"]
    need(capture.keys() == {"id", "model", "volume", "mean", "sign", "slot"})
    need(capture["model"] == plan["model"] and files["directory"] == str(ready))
    need(re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,255}", capture["volume"]))
    need(pins.keys() == set(r.HASHES) | {"hits", "supported"})
    expected = r.check_contract(**receipt, pins=pins)
    need(sha256(expected).hexdigest() == pins["csv"])
    n = pins["supported"]
    scores = [0 if h == 0 else 1 if h == n else h/n for h in pins["hits"]]
    same(a["result"]["score"], scores)
    same(files["score"], scores)
    size = (2*spec["W"] + 1) * spec["H"]
    need(files["pngBytesEach"] == size + 51 + 17*((size+65534)//65535))

    # Use the very same verified records for the ledger and the single pair scan.
    record = {k: pins[k] for k in port.DIGESTS}
    seen = c["observed"]
    source = {key: seen["predictor"][key] for key in ("mode", "graphSha256", "graphBytes")}
    source["calls"] = seen["calls"]
    record.update(v=2, W=files["W"], H=files["H"], pixels=pins["supported"], hits=pins["hits"],
                  names=port.name_digest([*files["pngNames"], files["csvName"]]), source=source)
    port.decision(record)  # Require the receiver's complete v2 contract before issuance.
    r.uint(args.x, files["W"]-1)
    r.uint(args.y, files["H"]-1)
    r.uint(args.radius, 32)
    report, crops = port.check_pair(ready, record, files, files["pngBytesEach"],
                                    x=args.x, y=args.y, radius=args.radius)
    for path, (limit, pin) in records.items():
        need(sha256(r.read_small(path, limit)).hexdigest() == pin)
    need(locate(job) == ready)
    return record, port.sourced(report, record, "host"), crops, ready


def main(argv=None):
    cli = port.Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--job", required=True, help="original job root")
    cli.add_argument("--seal", required=True, help="separately retained exit-zero host stdout")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--graph-sha256", help="full independently registered graph digest")
    mode.add_argument("--standin", action="store_true", help="expect the generated stand-in only")
    cli.add_argument("--x", required=True, type=int)
    cli.add_argument("--y", required=True, type=int)
    cli.add_argument("--radius", type=int, default=8)
    cli.add_argument("--html", help="new comparison outside the job")
    cli.add_argument("--ledger", help="new v2 ledger including predictor identity outside the job")
    cli.add_argument("--pin-only", action="store_true", help="with --ledger, print just the ledger digest")
    argv = sys.argv[1:] if argv is None else argv
    flags = [arg.partition("=")[0] for arg in argv if arg.startswith("--")]
    if len(flags) != len(set(flags)):
        cli.error("repeated option")
    args = cli.parse_args(argv)
    try:
        job, seal = r.local(args.job), r.local(args.seal)
        page = r.local(args.html) if args.html is not None else None
        ledger = r.local(args.ledger) if args.ledger is not None else None
        need(job not in seal.parents and seal != job)
        need(not args.pin_only or ledger)
        need(not page or page != ledger and page.suffix.lower() == ".html")
        for dest in (page, ledger):
            if dest:
                need(job not in dest.parents and not os.path.lexists(dest))
        record, report, crops, ready = inspect(args, job, seal)
        for dest in (page, ledger):
            if dest:
                need(not any(dest.parent.samefile(d) for d in (job, job / "out", ready.parent, ready)))
        # Finish all validation and serialization before creating either requested file.
        raw = port.ledger_bytes(record) if ledger else None
        html = r.render_html(report, crops) if page else None
        if ledger:
            port.write_new(job, ledger, raw)
            report["ledgerSha256"] = sha256(raw).hexdigest()
        if page:
            port.write_new(job, page, html)
        print(report["ledgerSha256"] if args.pin_only else json.dumps(report), flush=True)
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, OverflowError, csv.Error):
        print("Export not confirmed. Keep the original job and verdict.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
