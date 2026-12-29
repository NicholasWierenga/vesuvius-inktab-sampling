"""Private one-shot admission and Node argv. Trusted, stationary local mounts only.

The caller establishes local storage, code provenance and a private output parent
(including its inherited Windows ACL). Rechecking snapshots is useful for drift.
Neither a path nor a digest of the volume description authenticates CT blocks.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat


CORE_SHA256 = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
_CORE_LENGTH = 45632
_GRAPH_LIMIT = 268435456
_NODE = "node.exe" if os.name == "nt" else "node"
_MESH = ("x.tif", "y.tif", "z.tif", "meta.json")
_KIT = (
    "output/disk.cjs", "output/output.cjs", "output/png.cjs",
    "output/readback.cjs", "output/score.cjs",
    "run/entry.cjs", "run/predict.cjs",
    "stream/command/band.cjs", "stream/command/blocks.cjs",
    "stream/command/bridge/bridge.cjs", "stream/command/evidence.cjs",
    "stream/command/mesh.cjs",
)
_PathArg = str | os.PathLike[str]


class PathError(ValueError):
    """Local precondition failed. Diagnostics omit private paths."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise PathError(message)


@contextmanager
def _local_errors():
    try:
        yield
    except (OSError, UnicodeError, RuntimeError):
        raise PathError("Local path unavailable or noncanonical") from None


def _hex(value: object) -> bool:
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _absolute(value: _PathArg) -> Path:
    _require(isinstance(value, (str, os.PathLike)), "Expected a path")
    raw = os.fspath(value)
    _require(isinstance(raw, str) and not re.search(r"[\x00-\x1f*,?]", raw)
             and not re.match(r"^[/\\]{2}", raw)
             and len(raw.encode("utf-16-le")) <= 8192, "Invalid local path")
    p = Path(raw)
    _require(p.is_absolute() and p != p.parent and str(p) == raw and ".." not in p.parts,
             "Use canonical, absolute local paths with native separators")
    if os.name == "nt":
        _require(re.fullmatch("[A-Za-z]:", p.drive) is not None
                 and not re.search(r'[<>:"|]', raw[2:])
                 and all(not s.endswith((" ", ".")) and not Path(s).is_reserved()
                         for s in p.parts[1:]), "Invalid local drive path")
    return p


def _direct(path: Path, directory: bool) -> os.stat_result:
    # Check every component before descending. Do not silently resolve an alias.
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if os.name == "nt":
            _require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                     "Indirect path")
        if directory or part != path:
            _require(stat.S_ISDIR(info.st_mode), "Expected a direct directory")
        else:
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                     "Expected a direct, singly linked regular file")
    _require(str(path.resolve(strict=True)) == str(path) and info.st_ino != 0,
             "Expected an identifiable canonical path")
    return info


def _stamp(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_nlink)


def _file(path: Path, cap: int, *, node: bool = False) -> tuple[str, tuple[int, ...]]:
    before = _direct(path, False)
    _require(0 < before.st_size <= cap, "Invalid input size")
    stamp = _stamp(before)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    digest = sha256()
    with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as f:
        _require(_stamp(os.fstat(f.fileno())) == stamp, "Changed file at open")
        left = before.st_size
        while left:
            chunk = f.read(min(left, 1 << 20))
            _require(bool(chunk), "Short read")
            if node and left == before.st_size:
                _require(not chunk.startswith(b"#!") and os.access(path, os.X_OK),
                         "Expected a native Node executable")
            digest.update(chunk)
            left -= len(chunk)
        _require(not f.read(1) and _stamp(os.fstat(f.fileno())) == stamp
                 and _stamp(path.lstat()) == stamp, "File changed during read")
    return digest.hexdigest(), stamp


def _members(directory: Path, expected: set[str]) -> None:
    missing = set(expected)
    with os.scandir(directory) as entries:
        for entry in entries:
            _require(entry.name in missing, "Unexpected kit or job member")
            missing.remove(entry.name)
    _require(not missing, "Missing kit or job member")


def _kit_digest(root: Path, read) -> str:
    tree: dict[Path, set[str]] = {}
    for rel in _KIT:
        item = root / rel
        while item != root:
            tree.setdefault(item.parent, set()).add(item.name)
            item = item.parent
    for directory, names in tree.items():
        _direct(directory, True)
        _members(directory, names)
    # Conventional ASCII SHA256 manifest, sorted by relative POSIX name.
    ident = sha256()
    for rel in sorted(_KIT):
        file_hash = read(root / rel, 1 << 20)
        ident.update(f"{file_hash}  {rel}\n".encode("ascii"))
    return ident.hexdigest()


@dataclass(frozen=True, slots=True)
class _Inputs:
    node: Path
    kit: Path
    core: Path
    mesh: Path
    blocks: Path
    volume: Path
    k: int
    job: Path
    graph: Path | None
    graph_sha256: str | None


@dataclass(frozen=True, slots=True)
class _Binding:
    node_sha256: str
    kit_sha256: str
    core_sha256: str
    inputs_sha256: str
    stamps: tuple[tuple[int, ...], ...]


def _bind(p: _Inputs) -> _Binding:
    directories = (p.kit, p.mesh, p.blocks)
    files = (p.node, p.core, p.volume) + ((p.graph,) if p.graph else ())
    # Include physical identities in addition to spelling, e.g. case aliases.
    roots = directories + files
    infos = [_direct(path, path in directories) for path in roots]
    ids = {(s.st_dev, s.st_ino) for s in infos}
    _require(len(ids) == len(roots), "Aliased inputs")
    _direct(p.job.parent, True)
    for path in (*roots, p.job):
        for parent in path.parents:
            s = parent.lstat()
            _require((s.st_dev, s.st_ino) not in ids, "Overlapping locations")
    stamps = [_stamp(s) for s in infos]

    def read(path: Path, limit: int, *, node: bool = False) -> str:
        digest, stamp = _file(path, limit, node=node)
        stamps.append(stamp)
        return digest

    core = read(p.core, _CORE_LENGTH)
    _require(p.core.lstat().st_size == _CORE_LENGTH and core == CORE_SHA256,
             "Unrecognized integrated core")
    if p.graph is not None:
        _require(read(p.graph, _GRAPH_LIMIT) == p.graph_sha256, "Graph digest mismatch")
    node = read(p.node, 512 << 20, node=True)
    kit = _kit_digest(p.kit, read)
    volume = read(p.volume, 2 << 20)
    parts = [read(p.mesh / n, 65536 if n == "meta.json" else 4259840) for n in _MESH]
    # Node encodes the ordered list as JSON.stringify(array) + LF, UTF-8.
    binding = [1, "argus-v3", p.k, str(p.job), str(p.core), core, str(p.mesh),
               str(p.blocks), str(p.volume), volume, parts]
    encoded = json.dumps(binding, ensure_ascii=False, separators=(",", ":")) + "\n"
    return _Binding(node, kit, core, sha256(encoded.encode("utf-8")).hexdigest(),
                    tuple(stamps))


def _job_key(job: Path) -> tuple[int, int]:
    s = _direct(job, True)
    if os.name != "nt":
        _require(stat.S_IMODE(s.st_mode) == 0o700, "Private job directory required")
    return s.st_dev, s.st_ino


@dataclass(frozen=True, slots=True)
class Paths(_Inputs):
    """One private attempt. Only the process owner may schedule either phase."""
    _binding: _Binding
    _job_id: tuple[int, int]

    @property
    def node_sha256(self) -> str:
        return self._binding.node_sha256

    @property
    def kit_sha256(self) -> str:
        return self._binding.kit_sha256

    @property
    def core_sha256(self) -> str:
        return self._binding.core_sha256

    @property
    def inputs_sha256(self) -> str:
        return self._binding.inputs_sha256

    def recheck(self) -> None:
        with _local_errors():
            _require(_job_key(self.job) == self._job_id, "Replaced job")
            _require(_bind(self) == self._binding, "Changed input or program")

    def argv(self, mode: str, setup_sha256: str | None = None) -> list[str]:
        """Direct argv only. The owner must use clean env, isolated pipes and no shell."""
        _require(type(mode) is str and ((mode == "plan" and setup_sha256 is None)
                 or (mode == "run" and _hex(setup_sha256))), "Invalid phase or setup pin")
        self.recheck()
        with _local_errors():
            _members(self.job, set() if mode == "plan" else {"setup.json"})
            if mode == "run":
                _require(_file(self.job / "setup.json", 4096)[0] == setup_sha256,
                         "Setup digest mismatch")
        reads = (self.kit, self.core, self.mesh, self.blocks, self.volume, self.job)
        args = [str(self.node), "--permission", "--no-addons",
                *(f"--allow-fs-read={path}" for path in reads),
                f"--allow-fs-write={self.job}", str(self.kit / "run" / "entry.cjs"),
                mode, str(self.core), str(self.mesh), str(self.blocks),
                str(self.volume), str(self.k), str(self.job)]
        if setup_sha256 is not None:
            args.append(setup_sha256)
        return args


def preflight(*, node: _PathArg, kit: _PathArg, core: _PathArg, mesh: _PathArg,
              blocks: _PathArg, volume: _PathArg, k: int, job: _PathArg,
              graph: _PathArg | None = None, graph_sha256: str | None = None) -> Paths:
    """Validate before exclusive creation. Never remove, repair or reuse a job."""
    _require(type(k) is int and k in (1, 5, 7), "Invalid preset")
    _require((graph is None and graph_sha256 is None)
             or (graph is not None and _hex(graph_sha256)), "Graph and digest must match")
    with _local_errors():
        args = dict(node=_absolute(node), kit=_absolute(kit), core=_absolute(core),
                    mesh=_absolute(mesh), blocks=_absolute(blocks), volume=_absolute(volume),
                    k=k, job=_absolute(job), graph=None if graph is None else _absolute(graph),
                    graph_sha256=graph_sha256)
        p = _Inputs(**args)
        _require(p.node.name == _NODE, "Use the platform Node binary name")
        binding = _bind(p)
        p.job.mkdir(mode=0o700, parents=False, exist_ok=False)
        identity = _job_key(p.job)
        _members(p.job, set())
        return Paths(**args, _binding=binding, _job_id=identity)
