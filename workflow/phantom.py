# SPDX-License-Identifier: MIT
"""Make a generated flat sheet and its raw level-zero store, without a cube list."""

from hashlib import sha256
import json
from pathlib import Path
from types import ModuleType


def create(parent: Path, native_example: ModuleType, generated: ModuleType) -> dict:
    """Use the staged example.py and generated.py in a private, empty directory."""
    if (not parent.is_absolute() or parent.resolve(strict=True) != parent
            or not parent.is_dir() or any(parent.iterdir())):
        raise ValueError("Expected an empty direct absolute directory")

    mesh, volume = parent / "mesh", parent / "volume"
    mesh.mkdir(mode=0o700)
    pins = {"meta.json": generated.put(mesh / "meta.json", b'{"scale":[0.05,0.05]}\n')}
    for axis, name in enumerate(("x.tif", "y.tif", "z.tif")):
        pins[name] = generated.put(mesh / name, native_example.plane(axis))

    # Replace only this array's shape. Never change the generator's globals.
    shape = [64, 128, 128]
    group, template = generated.headers(False)
    array = json.loads(template)
    array["shape"] = shape
    volume.mkdir(mode=0o700)
    level = volume / "0"
    shard_dir = level / "c/0/0"
    shard_dir.mkdir(parents=True)
    gp = generated.put(volume / "zarr.json", group)
    ap = generated.put(level / "zarr.json", generated.document(array))

    # The reference packet commits to the whole canonical list, then the
    # binary digest of each present cube in key order. Fill has no body.
    packet = sha256(b"0 0 0 0.0.0.raw\n0 0 1 0.0.1.raw\n"
                    b"0 1 0 0.1.0.raw\n0 1 1 -\n")
    frames = []
    for by, bx in ((0, 0), (0, 1), (1, 0)):
        raw = bytes(8 + z + x + y // 5
                    for z in range(64)
                    for y in range(64 * by, 64 * by + 64)
                    for x in range(64 * bx, 64 * bx + 64))
        packet.update(sha256(raw).digest())
        frames.append((16 * by + bx, raw))
    # The 16x16x16 shard uses X-fast slots 0, 1, 16. Slot 17 stays fill.
    generated.put(shard_dir / "0", generated.shard(frames))

    # The separate analytic reference knows the plane and +Z normal. Of
    # 73*53 rays, the lower-right 28*10 intersect only the indexed fill.
    return {
        "meshSha256": pins,
        "group": {"name": "volume", "groupSha256": gp, "arraySha256": ap, "codec": "raw"},
        "shape": shape,
        "target": {"x": 11, "y": 13, "width": 73, "height": 53},
        "step": 20,
        "expected": {"deckSha256": sha256(native_example.expected()).hexdigest(),
                     "packetSha256": packet.hexdigest(), "supported": 3589, "keys": 4},
    }
