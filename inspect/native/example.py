# SPDX-License-Identifier: MIT
"""Generate a flat sheet, check both local builds and remove nothing."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import zlib


def need(condition, why):
    if not condition:
        raise SystemExit(why)


def plane(axis):
    # 6 by 5 knots. One grayscale Float32 strip starts at offset 160.
    values = [(8+20*i, 8+20*j, 32)[axis] for j in range(5) for i in range(6)]
    fields = [(256,4,6), (257,4,5), (258,3,32), (259,3,1), (262,3,1), (273,4,160),
              (274,3,1), (277,3,1), (278,4,5), (279,4,120), (284,3,1), (339,3,3)]
    head = struct.pack("<2sHIH", b"II", 42, 8, len(fields))
    table = b"".join(struct.pack("<HHII", tag, typ, 1, n) for tag, typ, n in fields)
    return (head + table).ljust(160, b"\0") + struct.pack("<30f", *values)


def expected():
    # Parent (u,v) hits (8+u,8+v,32) with a +Z normal.
    points = [(x, y) for y in range(21, 74) for x in range(19, 92)]
    support = bytes(x < 64 or y < 64 for x, y in points)
    layers = bytes(8+z+x+y//5 if x < 64 or y < 64 else 0
                   for z in range(24, 41) for x, y in points)
    header = struct.pack("<4s4I4BI", b"ITD1", 73, 53, 11, 13, 1, 0, 17, 0, sum(support))
    return header + struct.pack("<I", zlib.crc32(header+support+layers)) + support + layers


def main(node, build, core, root):
    folder = Path(root)
    need(folder.is_absolute() and folder.resolve() == folder, "Use an absolute fresh directory")
    folder.mkdir(mode=0o700)
    mesh, cubes = folder/"mesh", folder/"cubes"
    mesh.mkdir()
    cubes.mkdir()
    (mesh/"meta.json").write_bytes(b'{"scale":[0.05,0.05]}\n')
    for axis, label in enumerate("xyz"):
        (mesh/(label+".tif")).write_bytes(plane(axis))
    entries = []
    for i, j in [(0,0), (0,1), (1,0)]:
        name = f"c{i}{j}.raw"
        content = bytes(8+z+64*j+x+(64*i+y)//5
                        for z in range(64) for y in range(64) for x in range(64))
        (cubes/name).write_bytes(content)
        entries.append(f"0 {i} {j} {name}\n")
    blocks = "".join(entries)
    (cubes/"cubes.txt").write_text(blocks+"0 1 1 -\n", encoding="ascii")
    (cubes/"missing.txt").write_text(blocks, encoding="ascii")
    want = expected()
    sha = hashlib.sha256(want).hexdigest()
    for tag in ("fast", "direct", "missing"):
        refused = tag == "missing"
        result = folder/tag
        args = [sys.executable, "-I", "-B", "-S", Path(__file__).with_name("run.py"),
                "fast" if refused else tag, node, build, core, mesh,
                cubes/("missing.txt" if refused else "cubes.txt"),
                "64", "128", "128", "11", "13", "73", "53", result]
        r = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL)
        if refused:
            need(r.returncode == 1 and not r.stdout and b"sampling or writing" in r.stderr and
                 b"missing required block" in r.stderr and
                 (result/"grid.sk20").is_file() and not (result/"deck.itd").exists() and
                 not (result/"COMPLETE.json").exists(), "Missing donor refusal failed")
        else:
            need(r.returncode == 0 and not r.stderr, tag+" failed: "+r.stderr[:200].decode(errors="replace"))
            report = json.loads(r.stdout)
            need(report["complete"] is True and report["sha256"] == sha and
                 json.loads((result/"COMPLETE.json").read_bytes())["product"] == report and
                 (result/"deck.itd").read_bytes() == want, tag+" packet mismatch")
    print(json.dumps(dict(both=True, supported=3589, bytes=len(want), missingRefused=True)))


if __name__ == "__main__":
    need(len(sys.argv) == 5, "example.py NODE BIN CORE NEW_EXAMPLE")
    main(*sys.argv[1:])
