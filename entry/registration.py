# SPDX-License-Identifier: MIT
"""Admit a fresh local-inspect-v1 job before creating any output.

The caller authenticates the installation and Node executable, imports from
the verified workflow and localstore directories, and separately checks the
build, headers, mesh and stationary input versions through job closure.
"""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Admission:
    node: Path
    core: Path
    job: Path
    job_sha: str
    out: Path
    binaries: Path
    mesh: Path
    group: Path
    doc: dict
    box: tuple
    sites: int


def native_box(doc):
    """Fixed native profile. Keep voxel ZYX separate from parent pixel XY."""
    shape, target = doc.get("shape"), doc.get("target")
    if not (doc.get("mode") == "direct"
            and all(type(doc.get(k)) is int and doc[k] == n
                    for k, n in (("step", 20), ("sign", 1), ("shift", 0)))
            and type(shape) is list and len(shape) == 3
            and all(type(n) is int and 1 <= n <= 262144 for n in shape)
            and type(target) is dict and target.keys() == {"x", "y", "width", "height"}
            and all(type(n) is int for n in target.values())):
        raise ValueError("expected a direct step-20 job")
    # SK20 allows at most 1,048,576 knots per axis. Planning checks the
    # actual parent, whose pixel extent is independent of the voxel shape.
    limit = 1 + 20 * (1048576 - 1)
    x, y, w, h = (target[k] for k in ("x", "y", "width", "height"))
    if not (1 <= w <= 1536 and 1 <= h <= 1536
            and 0 <= x <= limit - w and 0 <= y <= limit - h):
        raise ValueError("target outside native limits")
    return (*shape, x, y, w, h)


def admit(node, core, job, job_sha, out, binaries, *, root):
    """Take literal CLI arguments. Return checked paths without creating out."""
    from contract import CORE, digest, parse, path, pin, read, registration, require

    install = path(str(root))
    node, core, job, binaries = map(path, (node, core, job, binaries))
    out = path(out, new=True)
    require(install.is_dir() and binaries.is_dir())
    require(node.is_file() and os.access(node, os.X_OK))
    require(digest(core, 45632) == CORE)
    raw = read(job, 65536)
    require(pin(job_sha) and sha256(raw).hexdigest() == job_sha)
    doc = parse(raw)
    box = native_box(doc)
    # Use the existing exact-key schema, including all mesh and header pins,
    # the required build pin and the optional independent packet commitment.
    mesh, group = registration(doc)
    require(not any(out.is_relative_to(p) for p in (install, binaries, mesh, group)))
    return Admission(node, core, job, job_sha, out, binaries, mesh, group,
                     doc, box, box[-2] * box[-1])
