"""One trusted local InkTab export. Invoke the absolute entry with python -I -B."""

import argparse
from hashlib import sha256
from importlib.machinery import SourceFileLoader
import importlib.util
import json
import os
from pathlib import Path
import sys
from time import monotonic


_ENTRY = Path(__file__).resolve()
_HOST = _ENTRY.parent
_MODULES = ("records", "fixture", "paths", "wire", "transport", "predictor", "custody")


class _SourceOnly(SourceFileLoader):
    """Do not consume a sibling's cached bytecode, even if its timestamp matches."""

    def get_code(self, fullname):
        filename = self.get_filename(fullname)
        with open(filename, "rb") as src:
            raw = src.read((1 << 20) + 1)
        if not 0 < len(raw) <= 1 << 20:
            raise ImportError("unexpected host module size")
        return self.source_to_code(raw, filename)


def _module(name):
    # Isolation removes the script directory from sys.path. Resolve only our
    # fixed siblings. Never install a directory on the worker's search path.
    if name not in _MODULES:
        raise ImportError("unknown host component")
    file = _HOST / (name + ".py")
    if file.is_symlink() or file.resolve(strict=True) != file:
        raise ImportError("indirect host component")
    qualified = "_inktab_" + name
    loader = _SourceOnly(qualified, str(file))
    spec = importlib.util.spec_from_file_location(qualified, file, loader=loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _runtime():
    flags = sys.flags
    if (sys.implementation.name != "cpython" or sys.version_info[:3] not in
            ((3, 12, 3), (3, 12, 16)) or sys.version_info.releaselevel != "final"
            or not flags.isolated or not flags.dont_write_bytecode or flags.optimize
            or sys.byteorder != "little" or str(_ENTRY) != sys.argv[0]
            or not Path(sys.executable).is_absolute()
            or (os.name == "nt" and sys.prefix != sys.base_prefix)):
        raise RuntimeError("use isolated supported native CPython")


def _parser():
    parser = argparse.ArgumentParser(prog="inktab.py", allow_abbrev=False,
                                     description="Trusted local CPU export into a new private job")
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode in ("standin", "model"):
        cmd = sub.add_parser(mode, allow_abbrev=False)
        for key in ("node", "kit", "core", "mesh", "blocks", "volume", "job"):
            cmd.add_argument("--" + key, required=True)
        cmd.add_argument("--k", choices=(1, 5, 7), type=int, required=True)
        cmd.add_argument("--max-calls", default=2, type=int, help="positive even worst-case cap")
        cmd.add_argument("--timeout", default=180, type=int, help="overall seconds")
        if mode == "model":
            cmd.add_argument("--graph", required=True)
            cmd.add_argument("--graph-sha256", required=True)
        else:
            cmd.set_defaults(graph=None, graph_sha256=None)
    return parser


def _arguments(args):
    parser = _parser()
    options = [arg.split("=", 1)[0] for arg in args if arg.startswith("--")]
    if len(set(options)) != len(options):
        parser.error("supply each option once")
    opts = parser.parse_args(args)
    if not (0 < opts.max_calls < 2**31 and opts.max_calls % 2 == 0
            and 1 <= opts.timeout <= 86400):
        parser.error("expected a positive even 31-bit cap and 1 to 86400 seconds")
    if opts.mode == "standin" and opts.k != 1:
        parser.error("standin requires --k 1")
    return opts


def _worker(args):
    if len(args) not in (2, 4) or sys.stdin.isatty() or sys.stdout.isatty():
        raise ValueError("dedicated worker pipes required")
    limit = int(args[0])
    if limit <= 0 or limit >= 2**31 or limit % 2 or args[0] != str(limit):
        raise ValueError("invalid worker cap")
    transport = _module("transport")
    predictor = _module("predictor")
    if args[1:] == ["standin"] and limit == 2:
        owner = predictor.open_standin()
    elif len(args) == 4 and args[1] == "model":
        owner = predictor.open_model(Path(args[2]), args[3])
    else:
        raise ValueError("invalid worker invocation")
    transport.worker(owner, max_calls=limit)


def _worker_argv(p, mode, cap):
    argv = [sys.executable, "-I", "-B", str(_ENTRY), "_worker", str(cap), mode]
    if mode == "model":
        argv.extend((str(p.graph), p.graph_sha256))
    return argv


def _host_pins(records):
    return {name + ".py": sha256(records.read_bytes(_HOST / (name + ".py"), 1 << 20)).hexdigest()
            for name in ("inktab", *_MODULES)}


def _names(records, p):
    raw = records.read_bytes(p.mesh / "meta.json", 65536)
    meta = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=records._fields)
    raw = records.read_bytes(p.volume, 2 << 20)
    volume = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=records._fields)
    return meta.get("name") or meta["uuid"], volume["name"]


def _run(opts, stage):
    deadline = monotonic() + opts.timeout
    records = _module("records")
    require = records.require
    code = _host_pins(records)
    paths, fixture = _module("paths"), _module("fixture")
    wire, transport, custody = _module("wire"), _module("transport"), _module("custody")
    stage[0] = "admission"
    p = paths.preflight(node=opts.node, kit=opts.kit, core=opts.core, mesh=opts.mesh,
                        blocks=opts.blocks, volume=opts.volume, k=opts.k, job=opts.job,
                        graph=opts.graph, graph_sha256=opts.graph_sha256)
    generated = opts.mode == "standin"
    if generated:
        fixture.require_packet(p.mesh, p.blocks, p.volume)
    names = _names(records, p)
    stage[0] = "plan"
    transport.plan(p.argv("plan"), deadline=deadline)
    plan, setup_pin = records.setup(p, opts.max_calls)
    if generated:
        require((plan["W"], plan["H"], plan["k"]) == (49, 33, 1), "unexpected generated plan")
    terminal = records.Terminal(p.job, plan, setup_pin)
    worker_argv = _worker_argv(p, opts.mode, plan["maxCalls"])

    def serve(requests, replies, proxy):
        checked = records.CheckedOwner(proxy, terminal, opts.mode, p)
        observed = wire.serve(requests, replies, checked, W=plan["W"], H=plan["H"], k=p.k,
                              max_calls=plan["maxCalls"], check_terminal=terminal)
        return dict(observed, predictor=checked.pins)

    stage[0] = "service"
    observed = transport.run(p.argv("run", setup_pin), worker_argv, serve, deadline=deadline)
    stage[0] = "custody"
    terminal.recheck()
    p.recheck()
    require(monotonic() < deadline, "insufficient verification time")
    artifact = custody.verify_result(
        p.job, plan=plan, setup_sha256=setup_pin, calls=observed["calls"],
        transcript=observed["transcript"], windows=observed["windows"],
        attempts=observed["attempts"], blanks=observed["blanks"])
    capture = artifact["capture"]
    require(names == (capture["id"], capture["volume"]), "capture mismatch")
    if generated:
        fixture.require_packet(p.mesh, p.blocks, p.volume)
        result = artifact["result"]
        require(result["pixels"] == 1617 and result["hits"] == [0, 1617]
                and result["choice"] == 1, "wrong generated output")
    terminal.recheck()
    require(_host_pins(records) == code, "host changed")
    stage[0] = "completion"
    receipt = dict(version=1, complete=True, mode=opts.mode, jobId=plan["jobId"],
                   plan=plan, setupSha256=setup_pin, terminalSha256=terminal.digest,
                   limits=dict(maxCalls=opts.max_calls, timeoutSeconds=opts.timeout),
                   runtime=dict(python=".".join(map(str, sys.version_info[:3])), node="26.13.1",
                                nodeSha256=p.node_sha256, kitSha256=p.kit_sha256, host=code),
                   workerExitedBeforeAck=True, nodeExited=True, observed=observed,
                   artifact=artifact)
    require(monotonic() < deadline, "deadline expired")
    seal = records.publish(p.job, receipt)
    require(monotonic() < deadline, "unconfirmed completion")
    return records.encode(dict(complete=True, mode=opts.mode, jobId=plan["jobId"],
                               completedSha256=seal))


def main(args):
    _runtime()
    if args[:1] == ["_worker"]:
        _worker(args[1:])
        return 0
    opts = _arguments(args)
    stage = ["host"]
    try:
        seal = _run(opts, stage)
        if sys.stdout.buffer.write(seal) != len(seal):
            raise OSError("short seal")
        sys.stdout.buffer.flush()
        return 0
    except (Exception, KeyboardInterrupt):
        sys.stderr.write("InkTab incomplete during " + stage[0] + ". Preserve partial job.\n")
        return 1


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except (Exception, KeyboardInterrupt):
        sys.stderr.write("InkTab requires isolated supported CPython or a valid worker.\n")
        status = 1
    raise SystemExit(status)
