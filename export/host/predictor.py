"""Trusted InkTab worker bindings. The caller selects one mode before opening pipes.

Only open_model imports the numeric stack. File custody, model provenance,
the isolated CPython version and the worker's hard lifetime belong to the
supervisor. No request can reconfigure this binding or supply another graph.
"""

from array import array
from hashlib import sha256
import importlib
from importlib import metadata
from math import isfinite
import os
from pathlib import Path
import re
import stat
import sys
from threading import Lock


_PLANE = 256 * 256 * 4
_SLAB = 17 * _PLANE
_LIMIT = 256 * 1024 * 1024
_CPU = "CPUExecutionProvider"
_FEED = ("ct_slab", (1, 1, 17, 256, 256))
_FETCH = ("ink_logits", (1, 1, 256, 256))


class _Owner:
    """Serial use only. A failed or overlapping call invalidates retirement."""

    def __init__(self, run, pins):
        self._run = run
        self._pins = dict(pins)
        self._completed = 0
        self._gate = Lock()
        self._busy = False
        self._failed = False

    @property
    def pins(self):
        return self._pins.copy()

    @property
    def calls(self):
        with self._gate:
            return self._completed

    def predict(self, request: bytes) -> bytes:
        with self._gate:
            if self._busy or self._failed or self._run is None:
                self._failed = True
                raise RuntimeError("predictor unavailable")
            self._busy = True
        try:
            if type(request) is not bytes or len(request) != _SLAB:
                raise ValueError("expected one immutable depth slab")
            result = self._run(request)
            if type(result) is not bytes or len(result) != _PLANE:
                raise ValueError("expected one immutable logit plane")
        except BaseException:
            with self._gate:
                self._failed = True
                self._busy = False
            raise
        with self._gate:
            self._busy = False
            if self._failed:
                raise RuntimeError("concurrent predictor operation")
            self._completed += 1
        return result

    def close(self) -> bool:
        """Release the only owned callable/session reference before a successful ACK.

        The supervisor additionally requires a clean worker exit. A poisoned
        owner can release its binding but cannot attest successful completion.
        """
        with self._gate:
            if self._busy or self._run is None:
                self._failed = True
                return False
            self._run = None
            return not self._failed


def _generated(request):
    # The little-endian worker rounds once, on packing the signed logit.
    with memoryview(request).cast("f") as values:
        if not all(map(isfinite, values)):
            raise ValueError("nonfinite generated input")
        plane = array("f", ((v - 32.0) / 2.0 for v in values[:_PLANE // 4]))
    return plane.tobytes()


def open_standin():
    """A fixed generated-input transport check. Never select this on model error."""
    if sys.byteorder != "little" or array("f").itemsize != 4:
        raise RuntimeError("little-endian float32 worker required")
    return _Owner(_generated, {
        "mode": "standin", "graphSha256": None, "graphBytes": 0,
        "numpy": None, "onnx": None, "onnxruntime": None, "provider": None,
    })


def _identity(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino
            or not 1 <= info.st_size <= _LIMIT):
        raise ValueError("expected bounded singly linked graph file")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _graph_id(path):
    if (not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts
            or str(path).startswith(("//", "\\\\"))):
        raise ValueError("absolute local graph path required")
    if os.name == "nt" and (
            not re.fullmatch("[A-Za-z]:", path.drive)
            or any(":" in s or s.endswith((" ", ".")) for s in path.parts[1:])):
        raise ValueError("ordinary drive path required")
    for component in (*reversed(path.parents), path):
        entry = component.lstat()
        if (stat.S_ISLNK(entry.st_mode) or
                getattr(entry, "st_file_attributes", 0) & 0x400):
            raise ValueError("indirect graph path")
    return _identity(entry)


def _read_verified(path, digest):
    if type(digest) is not str or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("expected lowercase graph SHA-256")
    identity = _graph_id(path)
    size = identity[2]
    with path.open("rb") as source:
        if _identity(os.fstat(source.fileno())) != identity:
            raise ValueError("graph changed during open")
        raw = source.read(size)
        if (len(raw) != size or source.read(1)
                or _identity(os.fstat(source.fileno())) != identity):
            raise ValueError("graph changed during read")
    if _graph_id(path) != identity or sha256(raw).hexdigest() != digest:
        raise ValueError("graph identity mismatch")
    return raw


def _require_fresh_worker():
    # The launcher sets this flag in the child environment before Python starts.
    if os.environ.get("ORT_DISABLE_TELEMETRY") != "1" or "onnxruntime" in sys.modules:
        raise RuntimeError("use a fresh CPU worker with ORT_DISABLE_TELEMETRY=1")


def _stack():
    _require_fresh_worker()
    # Check the CPU distribution and imported release strings independently.
    # The local interpreter and its installed packages must already be trusted.
    releases = {"numpy": "2.6.0", "onnx": "1.24.0", "onnxruntime": "1.32.0"}
    versions = {name: metadata.version(name) for name in releases}
    if versions != releases:
        raise RuntimeError("unsupported model distribution")
    modules = {name: importlib.import_module(name) for name in releases}
    if any(getattr(module, "__version__", None) != versions[name]
           for name, module in modules.items()):
        raise RuntimeError("model library version mismatch")
    return modules["numpy"], modules["onnx"], modules["onnxruntime"], versions


def _check_tensors(message, tensor_type):
    # Walk only protobuf message fields. This includes subgraphs, tensors
    # inside attributes and functions, and sparse values and indices.
    if isinstance(message, tensor_type):
        if message.external_data or message.data_location != tensor_type.DEFAULT:
            raise ValueError("external model data")
        return
    for field, child in message.ListFields():
        if field.message_type is None:
            continue
        repeated = getattr(field, "is_repeated", None)
        if repeated is None:
            repeated = field.label == field.LABEL_REPEATED
        if repeated:
            for item in child:
                _check_tensors(item, tensor_type)
        else:
            _check_tensors(child, tensor_type)


def _embedded(raw, onnx):
    # No path is available to the parser. Discard this inspection copy before
    # handing the same original bytes to the CPU session.
    model = onnx.ModelProto()
    if model.ParseFromString(raw) != len(raw) or not model.HasField("graph"):
        raise ValueError("incomplete ONNX graph")
    known_size = model.ByteSize()
    model.DiscardUnknownFields()
    if model.ByteSize() != known_size:
        raise ValueError("unrecognized ONNX fields")
    _check_tensors(model, onnx.TensorProto)
    for ports, (name, shape) in ((model.graph.input, _FEED), (model.graph.output, _FETCH)):
        if len(ports) != 1 or ports[0].name != name:
            raise ValueError("unexpected graph ports")
        tensor = ports[0].type.tensor_type
        if (tensor.elem_type != onnx.TensorProto.FLOAT
                or tuple(d.dim_value for d in tensor.shape.dim) != shape):
            raise ValueError("expected fixed float graph shape")


def _port(actual, expected):
    name, shape = expected
    if len(actual) != 1:
        raise ValueError("ambiguous CPU session ports")
    item = actual[0]
    if (item.name != name or item.type != "tensor(float)" or item.shape is None
            or not all(type(d) is int for d in item.shape) or tuple(item.shape) != shape):
        raise ValueError("wrong CPU session tensor metadata")


def _cpu(raw, np, ort):
    config = ort.SessionOptions()
    config.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    config.use_deterministic_compute = True
    config.intra_op_num_threads = config.inter_op_num_threads = 1
    session = ort.InferenceSession(
        raw, providers=[_CPU], sess_options=config, enable_fallback=False
    )
    session.disable_fallback()
    effective = session.get_session_options()
    if (session.get_providers() != [_CPU] or effective.intra_op_num_threads != 1
            or effective.inter_op_num_threads != 1
            or effective.execution_mode != ort.ExecutionMode.ORT_SEQUENTIAL
            or effective.use_deterministic_compute is not True):
        raise RuntimeError("unexpected CPU session policy")
    if session.get_overridable_initializers():
        raise ValueError("graph has overridable parameters")
    _port(session.get_inputs(), _FEED)
    _port(session.get_outputs(), _FETCH)
    float32 = np.dtype("<f4")

    def infer(request):
        slab = np.frombuffer(request, dtype=float32).reshape(_FEED[1])
        if not slab.flags.c_contiguous or not np.isfinite(slab).all():
            raise ValueError("invalid CPU input")
        replies = session.run([_FETCH[0]], {_FEED[0]: slab})
        if type(replies) is not list or len(replies) != 1:
            raise ValueError("unexpected CPU response count")
        plane = replies[0]
        if (type(plane) is not np.ndarray or plane.shape != _FETCH[1]
                or plane.dtype != float32 or not plane.flags.c_contiguous
                or not np.isfinite(plane).all()):
            raise ValueError("invalid CPU output")
        return plane.tobytes(order="C")

    return infer


def open_model(path: Path, sha256_hex: str):
    """Require one independently authenticated, self-contained local CPU graph."""
    _require_fresh_worker()
    if sys.byteorder != "little":
        raise RuntimeError("little-endian worker required")
    raw = _read_verified(path, sha256_hex)
    np, onnx, ort, versions = _stack()
    _embedded(raw, onnx)
    infer = _cpu(raw, np, ort)
    return _Owner(infer, {
        "mode": "model", "graphSha256": sha256_hex, "graphBytes": len(raw),
        "provider": _CPU, **versions,
    })
