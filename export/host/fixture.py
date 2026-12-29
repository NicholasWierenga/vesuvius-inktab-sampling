"""The tiny planar packet used by the stand-in. No external inputs."""
import json
import os
from pathlib import Path
import stat
import struct
import sys


def _plane(axis):
    tags = {
        256: (4, 4), 257: (4, 3), 258: (3, 32), 259: (3, 1), 262: (3, 1),
        273: (4, 136), 277: (3, 1), 278: (4, 3), 279: (4, 48), 339: (3, 3),
    }
    header = struct.pack("<2sHIH", b"II", 42, 8, len(tags))
    directory = b"".join(struct.pack("<HHII", tag, kind, 1, value)
                         for tag, (kind, value) in sorted(tags.items()))
    grid = [(6 + 16 * i, 14 + 16 * j, 32)[axis] for j in range(3) for i in range(4)]
    return header + directory + bytes(6) + struct.pack("<12f", *grid)


def _json(record):
    return (json.dumps(record, separators=(",", ":")) + "\n").encode("ascii")


def packet():
    return {
        "mesh/x.tif": _plane(0), "mesh/y.tif": _plane(1), "mesh/z.tif": _plane(2),
        "mesh/meta.json": _json({"name": "generated-flat-49", "scale": 1 / 16}),
        "blocks/0.0.0.raw": b"".join(bytes([z + 1]) * 4096 for z in range(64)),
        "volume.json": _json({"name": "generated-z-ramp", "shape": [64] * 3, "emptyRuns": []}),
    }


def require_packet(mesh, blocks, volume):
    """Prevent accidental use of the stand-in on the caller's own sheet."""
    if (mesh.name != "mesh" or blocks != mesh.parent / "blocks"
            or volume != mesh.parent / "volume.json"
            or {f.name for f in mesh.iterdir()} != {"x.tif", "y.tif", "z.tif", "meta.json"}
            or {f.name for f in blocks.iterdir()} != {"0.0.0.raw"}):
        raise ValueError("standin needs the supplied generated packet")
    for name, expected in packet().items():
        path = mesh.parent / name
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400
                or info.st_size != len(expected)):
            raise ValueError("unexpected generated input")
        with path.open("rb") as source:
            if source.read(len(expected) + 1) != expected:
                raise ValueError("generated packet mismatch")


def generate(target):
    root = Path(target)
    if (not root.is_absolute() or not root.name or root.anchor.startswith(("//", "\\\\"))
            or str(root) != target or ".." in root.parts
            or str(root.parent.resolve(strict=True)) != str(root.parent)
            or any(p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & 0x400
                   for p in root.parents)
            or any(c in target for c in "*?,\r\n")
            or (os.name == "nt" and (":" in target[2:] or root.name.endswith((" ", "."))))):
        raise ValueError("expected direct absent packet directory")
    root.mkdir(mode=0o700)
    for component in ("mesh", "blocks"):
        (root / component).mkdir(mode=0o700)
    for name, data in packet().items():
        with (root / name).open("xb") as stream:
            if stream.write(data) != len(data):
                raise OSError("short fixture write")
    require_packet(root / "mesh", root / "blocks", root / "volume.json")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.flags.isolated or not sys.flags.dont_write_bytecode:
        raise SystemExit("usage: python -I -B /absolute/fixture.py ABSENT_PACKET_PATH")
    try:
        generate(sys.argv[1])
    except Exception:
        raise SystemExit("Fixture incomplete. Preserve any partial directory.") from None
