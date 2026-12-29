# SPDX-License-Identifier: MIT
"""Source inventory before project imports and at job closure.

The deployment owner authenticates the read-only stage and interpreter.
The public workflow manifest has a fixed pin. Hashes of the new streaming
sources record this installation's identity and detect subsequent changes.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat


_MANIFEST = "workflow/sources.json"
_APPROVED = "a40773b444df8a9d016f8c424e4a982d695a725f9b653eb601bf2d435a6d47b6"
_PUBLIC = ("workflow", "localstore", "inspect")
_MODULES = {
    "entry": ("build.py registration.py planning.py station.py roster.py receipt.py "
              "validation.py run.py"),
    "consumer": ("run.py transport.py frames.py source_check.py deck.py build.py "
                 "pipe.hpp stridefast.patch"),
    "producer": ("__init__.py run.py framing.py registration.py schedule.py sender.py bridge.py "
                 "continuousD/__init__.py continuousD/binding.py continuousD/delivery.py "
                 "continuousD/physical.py"),
}
_EXTENSIONS = {".py", ".mjs", ".hpp", ".h", ".cpp", ".patch", ".json"}
_CAP = 1 << 20


def _need(ok):
    if not ok:
        raise ValueError("missing, aliased or changed streaming software")


def _state(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _read(path):
    before = path.lstat()
    _need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_ino
          and 0 < before.st_size <= _CAP and path.resolve(strict=True) == path)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as f:
        _need(_state(os.fstat(f.fileno())) == _state(before))
        data = f.read(before.st_size + 1)
        _need(len(data) == before.st_size and _state(os.fstat(f.fileno())) == _state(before))
    _need(_state(path.lstat()) == _state(before))
    return data


def _approved(root):
    raw = _read(root / _MANIFEST)
    _need(sha256(raw).hexdigest() == _APPROVED)
    pins = json.loads(raw)
    for name, digest in pins.items():
        path = Path(name)
        _need(path.as_posix() == name and path.parts[0] in _PUBLIC
              and ".." not in path.parts and re.fullmatch("[0-9a-f]{64}", digest))
    pins[_MANIFEST] = _APPROVED
    # The baseline entry is outside its own dependency manifest and unused here.
    if os.path.lexists(root / "workflow/flow.py"):
        pins["workflow/flow.py"] = "88b209f98d37454bb2deeea18bb5e7a2dc314cf9934620ec85fee6cb81e608a0"
    return pins


def snapshot(root: Path) -> dict[Path, str]:
    """Return absolute paths and lowercase SHA-256 pins. Repeat before accepting."""
    _need(isinstance(root, Path) and root.anchor == "/" and len(root.parts) > 1
          and root.resolve(strict=True) == root and root.is_dir())
    pending = [root / name for name in (*_PUBLIC, *_MODULES)]
    _need(all(p.is_dir() and p.resolve(strict=True) == p for p in pending))
    pins = _approved(root)
    required = set(pins)
    for folder, names in _MODULES.items():
        required.update(f"{folder}/{name}" for name in names.split())

    seen, result = set(), {}
    while pending:
        p = pending.pop()
        s = p.lstat()
        identity = (s.st_dev, s.st_ino)
        _need(s.st_ino and identity not in seen and not stat.S_ISLNK(s.st_mode))
        seen.add(identity)
        if stat.S_ISDIR(s.st_mode):
            _need(p.name != "__pycache__")
            pending.extend(p.iterdir())
            continue
        _need(stat.S_ISREG(s.st_mode) and p.suffix not in {".pyc", ".so", ".pyd"})
        relative = p.relative_to(root)
        name = relative.as_posix()
        if name not in pins:
            if p.suffix not in _EXTENSIONS:
                continue
            if relative.parts[0] in _PUBLIC:
                # Public optional demonstration scripts are never imported.
                _need(relative.parent.as_posix() == "inspect/example" and p.suffix == ".mjs")
                continue
        digest = sha256(_read(p)).hexdigest()
        if name in pins:
            _need(pins[name] == digest)
        result[p] = digest
        required.discard(name)
    _need(not required)
    return dict(sorted(result.items()))
