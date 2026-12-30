# SPDX-License-Identifier: MIT
"""Project registered parent XY picks from an already checked direct result.

The caller verifies the original job, capture, deck, exit and process closure.
This command reads only the receipt, request, SK20 grid and selection. A
successful projection does not establish a nonzero sample or stack support.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys


USAGE = "python3.12 -I -B -S points.py RESULT VERIFIED_SHA PICKS_JSON NEW.csv --checked"
PICK_BYTES = 1 << 18


def _need(ok):
    if not ok:
        raise ValueError("point export refused")


def _sha(data):
    return sha256(data).hexdigest()


def parse_selection(raw: bytes, verified: str):
    """Return the deck pin, job pin and ordered [parent X, parent Y, signed depth] rows."""
    def unique(pairs):
        obj = dict(pairs)
        _need(len(obj) == len(pairs))
        return obj

    def reject(_):
        raise ValueError("expected integers")

    _need(type(raw) is bytes and 0 < len(raw) <= PICK_BYTES)
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                         parse_float=reject, parse_constant=reject)
    except RecursionError:
        raise ValueError("nested selection") from None
    _need(type(doc) is dict and doc.keys() == {"verifiedSha256", "deckSha256", "jobSha256", "points"})
    deck, job, rows = doc["deckSha256"], doc["jobSha256"], doc["points"]
    _need(all(type(h) is str and re.fullmatch("[0-9a-f]{64}", h) for h in (verified, deck, job))
          and doc["verifiedSha256"] == verified)
    _need(type(rows) is list and 1 <= len(rows) <= 4096)
    for p in rows:
        _need(type(p) is list and len(p) == 3 and all(type(v) is int for v in p)
              and 0 <= p[0] < 2**31 and 0 <= p[1] < 2**31 and -8 <= p[2] <= 8)
    return deck, job, rows


def _identity(s):
    _need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_ino != 0
          and (os.name != "nt" or s.st_dev != 0))
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _version(path):
    state = _identity(path.lstat())
    _need(path.resolve(strict=True) == path)
    return state


def _read(path, cap, before):
    _need(0 < before[2] <= cap)
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = _identity(os.fstat(stream.fileno()))
        # On Windows ctime can differ by API. Compare it within each API.
        _need(opened[:4] == before[:4] and (os.name == "nt" or opened == before))
        data = stream.read(before[2] + 1)
        _need(_identity(os.fstat(stream.fileno())) == opened)
    _need(len(data) == before[2] and _version(path) == before)
    return data


def _tools():
    here = Path(__file__).resolve(strict=True).parent
    sys.path.insert(0, str(here))
    try:
        import proof
        import geometry
        import points_csv
    finally:
        sys.path.pop(0)
    for module in (proof, geometry, points_csv):
        _need(Path(module.__file__).resolve(strict=True) == here / (module.__name__ + ".py"))
    return proof, geometry, points_csv


def extract(root: Path, verified: str, selection: Path, target: Path) -> dict:
    """Require original successful verification and stationary, trusted local inputs."""
    _need(all(isinstance(p, Path) and p.is_absolute() for p in (root, selection, target)))
    _need(root.resolve(strict=True) == root and root.is_dir()
          and not selection.is_relative_to(root) and not target.is_relative_to(root)
          and target.parent.resolve(strict=True) == target.parent and target.parent.is_dir()
          and target.suffix == ".csv" and ":" not in target.name and not os.path.lexists(target))
    paths = (root / "verified.json", root / "plan/request/request.json", root / "plan/grid.sk20",
             selection)
    before = tuple(map(_version, paths))
    raw = _read(selection, PICK_BYTES, before[3])
    deck, job, picks = parse_selection(raw, verified)
    receipt = _read(paths[0], 65536, before[0])
    request = _read(paths[1], 1 << 21, before[1])
    grid = _read(paths[2], 64 + 24 * 79**2, before[2])

    proof, geometry, points_csv = _tools()
    v, q = proof.bind(receipt, request, grid, verified, deck, job)
    rows = geometry.project(q, grid, picks, grid_sha256=v["gridSha256"])
    ids = verified, deck, job, _sha(request), _sha(grid)
    _need(len(rows) == len(picks) and all(tuple(r[3:6]) == tuple(p)
                                        for r, p in zip(rows, picks, strict=True)))
    body = points_csv.encode(rows, ids)
    # At most 510 bytes per row including LF, plus the 137-byte header.
    _need(type(body) is bytes and 0 < len(body) <= 2 << 20 and body.isascii()
          and body.endswith(b"\n") and body.count(b"\n") == len(picks) + 1
          and max(map(len, body.split(b"\n"))) <= 512)
    _need(tuple(map(_version, paths)) == before)

    # Only a fresh file can be created. A partial write or failed readback is unusable.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(target, flags, 0o600), "wb") as out:
        _need(out.write(body) == len(body))
    _need(_read(target, len(body), _version(target)) == body and tuple(map(_version, paths)) == before)
    return dict(extracted=True, points=len(rows), verifiedSha256=verified, deckSha256=deck,
                jobSha256=job, requestSha256=ids[3], gridSha256=ids[4], raysSha256=q["raysSha256"],
                selectionsSha256=_sha(raw), csvSha256=_sha(body), csvBytes=len(body))


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(USAGE)
        print("Use --checked only after independent delivery verification and clean shutdown.")
        print("Supply verifiedSha256, deckSha256, jobSha256 and points [[parentX,parentY,depth],...].")
        print("Use integer offsets -8 to 8. The center is 0. Keep picks and output outside RESULT.")
        sys.exit(0)
    if not (len(sys.argv) == 6 and sys.argv[-1] == "--checked"
            and sys.implementation.name == "cpython" and sys.version_info >= (3, 12)
            and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
            and not sys.flags.optimize):
        print("Usage: " + USAGE, file=sys.stderr)
        sys.exit(2)
    try:
        _, result, trusted, picks, dest, _ = sys.argv
        answer = extract(Path(result), trusted, Path(picks), Path(dest))
        reply = (json.dumps(answer, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
        _need(sys.stdout.buffer.write(reply) == len(reply))
        sys.stdout.buffer.flush()
    except Exception:
        sys.exit("Point export refused. Check identities, selections and paths. Withhold any CSV.")
