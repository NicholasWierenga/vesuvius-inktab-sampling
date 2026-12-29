"""Host-owned records. Files belong to a trusted, stable private job."""
from hashlib import sha256
import json
import os
import re
import stat


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _fields(items):
    out = dict(items)
    require(len(out) == len(items), "duplicate field")
    return out


def _invalid(_):
    raise ValueError("non-integer field")


def _identity(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & 0x400, "indirect sidecar")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_bytes(path, limit):
    info = path.lstat()
    first = _identity(info)
    require(0 < info.st_size <= limit and str(path.resolve(strict=True)) == str(path),
            "invalid file length or name")
    with path.open("rb") as stream:
        require(first == _identity(os.fstat(stream.fileno())), "changed file")
        raw = stream.read(info.st_size + 1)
        require(len(raw) == info.st_size and first == _identity(os.fstat(stream.fileno())),
                "unstable input")
    require(first == _identity(path.lstat()), "changed file")
    return raw


def _numbers_record(path, limit):
    raw = read_bytes(path, limit)
    require(raw.endswith(b"\n") and raw.count(b"\n") == 1 and b"\r" not in raw,
            "expected one LF-terminated sidecar")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_fields,
                      parse_constant=_invalid, parse_float=_invalid)
    require(type(data) is dict, "expected object")
    return data, sha256(raw).hexdigest()


def _integers(record, keys):
    require(all(type(record[key]) is int for key in keys), "invalid integer")


def setup(paths, cap):
    plan, digest = _numbers_record(paths.job / "setup.json", 4096)
    require(set(plan) == {"version", "model", "W", "H", "k", "total", "maxCalls",
                          "jobId", "coreSha256", "inputsSha256"}, "wrong setup fields")
    _integers(plan, ("version", "W", "H", "k", "total", "maxCalls"))
    width, height, k = plan["W"], plan["H"], plan["k"]
    require(plan["version"] == 1 and plan["model"] == "argus-v3"
            and type(plan["jobId"]) is str and re.fullmatch("[0-9a-f]{32}", plan["jobId"])
            and plan["coreSha256"] == paths.core_sha256
            and plan["inputsSha256"] == paths.inputs_sha256, "unbound setup")
    require(1 <= width <= 65536 and 1 <= height <= 65536 and width * height <= 134217728
            and k == paths.k and k in (1, 5, 7), "invalid geometry")
    total = 1
    for length in (width, height):
        total *= 1 + (max(0, length - 256) + 127) // 128
    require(plan["total"] == total and plan["maxCalls"] == 2 * k * total
            and type(cap) is int and cap % 2 == 0 and plan["maxCalls"] <= cap,
            "invalid origin count or insufficient call allowance")
    return plan, digest


class Terminal:
    """Match one observation from the binary wire to reducer events."""

    def __init__(self, job, plan, setup_sha256):
        self.job, self.plan, self.setup_sha256 = job, plan, setup_sha256
        self.digest = None
        self.calls = None

    def __call__(self, observed):
        require(self.digest is None, "repeated terminal")
        plan = self.plan
        prefixes = observed["prefixes"]
        require(type(prefixes) is list and len(prefixes) == plan["total"]
                and all(type(x) is int and 0 <= x <= plan["k"] for x in prefixes),
                "invalid origin prefixes")
        n = sum(prefixes)
        blank = sum(x < plan["k"] for x in prefixes)
        expected = dict(version=1, jobId=plan["jobId"], setupSha256=self.setup_sha256,
                        calls=2*n, windows=n, blanks=blank, attempts=n+blank,
                        total=len(prefixes), done=len(prefixes), prefixes=prefixes,
                        transcript=observed["transcript"])
        require(re.fullmatch("[0-9a-f]{64}", expected["transcript"])
                and 2*n <= plan["maxCalls"]
                and all(observed[k] == expected[k] for k in
                        ("calls", "windows", "blanks", "attempts", "total", "done")),
                "inconsistent wire accounting")
        # Compact JSON and fixed field order reject boolean/float counts and duplicates.
        raw = read_bytes(self.job / "terminal.json", 262144)
        require(raw == encode(expected), "origin record does not match the wire")
        self.digest = sha256(raw).hexdigest()
        self.calls = 2*n
        return True

    def recheck(self):
        for name, size, pin in (("setup.json", 4096, self.setup_sha256),
                                ("terminal.json", 262144, self.digest)):
            require(sha256(read_bytes(self.job / name, size)).hexdigest() == pin,
                    "changed plan or terminal")


def encode(record):
    return (json.dumps(record, ensure_ascii=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("ascii")


class CheckedOwner:
    """Give wire.serve an owner whose successful close also proves custody."""

    def __init__(self, proxy, terminal, mode, paths):
        self.proxy, self.terminal, self.paths = proxy, terminal, paths
        self.mode = mode
        self.pins = None

    def predict(self, slab):
        return self.proxy.predict(slab)

    def close(self):
        require(self.proxy.close() is True, "CPU exit unconfirmed")
        require(self.terminal.calls == self.proxy.calls, "CPU count mismatch")
        if self.mode == "standin":
            require(self.proxy.calls == 2, "generated directional calls missing")
            expected = dict(mode="standin", graphSha256=None, graphBytes=0, numpy=None,
                            onnx=None, onnxruntime=None, provider=None)
        else:
            require(self.mode == "model", "unrecognized owner")
            expected = dict(mode="model", graphSha256=self.paths.graph_sha256,
                            graphBytes=self.paths.graph.stat().st_size, numpy="2.6.0",
                            onnx="1.24.0", onnxruntime="1.32.0", provider="CPUExecutionProvider")
        pins = self.proxy.pins
        require(type(pins) is dict and pins == expected and type(pins["graphBytes"]) is int,
                "CPU identity mismatch")
        self.terminal.recheck()
        self.pins = dict(pins)
        return True


def publish(job, receipt):
    """Last exclusive write. Caller requires a matching stdout seal and exit 0."""
    path = job / "completed.json"
    data = encode(receipt)
    require(len(data) <= 1 << 20, "unbounded completion")
    with path.open("xb") as out:
        require(out.write(data) == len(data), "short completion")
        out.flush()
        os.fsync(out.fileno())
    require(read_bytes(path, 1 << 20) == data, "completion readback failed")
    return sha256(data).hexdigest()
