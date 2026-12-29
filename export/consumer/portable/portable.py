"""Save or reopen an InkTab decision without carrying its original directory.

Install this file one directory below the matching review.py. Keep the
digest printed by save separately from the ledger and the three-file folder.
"""
import argparse
from contextlib import ExitStack
import csv
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys


# Load only the adjacent trusted code, never a module in the export directory.
try:
    path = Path(__file__).resolve(strict=True).parents[1] / "review.py"
    spec = importlib.util.spec_from_file_location("review", path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    need, uint = base.need, base.uint
    checked_open = base.checked_open
    export_names = base.export_names
except (OSError, ImportError, SyntaxError, AttributeError, RuntimeError, IndexError):
    print("Cannot load the matching companion review.py from the parent folder.", file=sys.stderr)
    raise SystemExit(2) from None

DIGESTS = ("png0", "png1", "csv", "gray0", "gray1", "alpha")
SUFFIXES = ("_mesh-order.png", "_flipped.png", ".csv")
LIMIT = 1024


def ordered_names(folder):
    base.identity(folder.lstat(), directory=True)
    names = {}
    with os.scandir(folder) as entries:
        for member in entries:
            name = member.name
            need(name.isascii() and len(names) < 3)
            suffix = next((s for s in SUFFIXES if name.endswith(s)), None)
            need(suffix is not None and suffix not in names)
            names[suffix] = name
    need(len(names) == 3)
    return [names[s] for s in SUFFIXES]


def name_digest(names):
    return sha256("\0".join(names).encode("ascii")).hexdigest()


def create_record(args, folder):
    """Accept only a pinned, successful original export at its recorded path."""
    source, trust = base.local(args.receipt), base.local(args.pins)
    need(folder.name == "ready" and folder not in source.parents and folder not in trust.parents)
    pins = base.json_record(base.read_small(trust, 4096))
    need(pins.keys() == set(DIGESTS) | {"receipt", "supported", "hits"})
    raw = base.read_small(source, 256 * 1024)
    need(sha256(raw).hexdigest() == pins["receipt"])
    receipt = base.json_record(raw)
    need(receipt.keys() == {"files", "result", "capture", "spec"})
    expected = base.check_contract(**receipt, pins=pins)
    files = receipt["files"]
    need(files["directory"] == str(folder) and sha256(expected).hexdigest() == pins["csv"])
    roster = [*files["pngNames"], files["csvName"]]
    record = {key: pins[key] for key in DIGESTS}
    record.update(v=1, W=files["W"], H=files["H"], pixels=pins["supported"],
                  hits=pins["hits"], names=name_digest(roster))
    return record, files["pngBytesEach"]


def check_source(record):
    """Validate the sender's four fields. CSV-dependent checks run during the same read."""
    source = record["source"]
    need(type(source) is dict and source.keys() == {"mode", "calls", "graphSha256", "graphBytes"})
    w, h, n = record["W"], record["H"], record["pixels"]
    need(w*h <= 2**27)
    calls = uint(source["calls"], 2 * 7 * origins(w, h))
    need(calls % 2 == 0 and bool(calls) == bool(n))
    need(n <= (calls // 2) * min(w, 256) * min(h, 256))
    digest = source["graphSha256"]
    size = uint(source["graphBytes"], 268435456)
    if source["mode"] == "standin":
        need(digest is None and size == 0 and calls == 2)
        need((w, h, n, record["hits"]) == (49, 33, 1617, [0, 1617]))
    else:
        need(source["mode"] == "model" and size > 0)
        need(type(digest) is str and re.fullmatch("[0-9a-f]{64}", digest))
        need(digest != base.QDQ_SHA256 or size == base.QDQ_BYTES)


def origins(w, h):
    return max(1, (w-1)//128) * max(1, (h-1)//128)


def check_source_csv(record, header, row, roster):
    need(header == base.CSV_HEADER.split(",") and row[1] == "argus-v3")
    k = {"0": 1, "-4|-2|0|2|4": 5, "-6|-4|-2|0|2|4|6": 7}[row[8]]
    names, table = export_names(row[0], row[1], range(1-k, k, 2))
    need(roster == [*names, table])
    total = origins(record["W"], record["H"])
    need(row[9:] == [str(total), str(total), str(record["pixels"]), "1", "complete", "1", "1", "0", "0", "0"])
    source = record["source"]
    need(source["calls"] <= 2*k*total)
    if source["mode"] == "standin":
        need(k == 1 and row[0] == "generated-flat-49" and row[2] == "generated-z-ramp")


def sourced(report, record, origin):
    """Only a checked host job or a checked v2 transfer supplies this attribution."""
    source = record["source"]
    return dict(report, origin=origin, source=source, mode=source["mode"], calls=source["calls"])


def ledger_bytes(record):
    data = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("ascii")
    need(len(data) <= LIMIT)
    return data


def decision(record):
    version = uint(record["v"], 2)
    need(version in (1, 2))
    fields = set(DIGESTS) | {"v", "W", "H", "pixels", "hits", "names"}
    need(record.keys() == (fields | {"source"} if version == 2 else fields))
    need(all(re.fullmatch("[0-9a-f]{64}", record[k]) for k in (*DIGESTS, "names")))
    w, h = uint(record["W"], 65536), uint(record["H"], 65536)
    need(w and h)
    n, hits = uint(record["pixels"], w * h), record["hits"]
    need(type(hits) is list and len(hits) == 2)
    score = [uint(v, n) / max(1, n) for v in hits]
    if version == 2:
        check_source(record)
    first = int(hits[1] > hits[0])
    return dict(W=w, H=h, pixels=n, hits=hits, score=score, choice=first,
                order=base.ROLES[first], status="complete" if n else "no-support")


def check_pair(folder, record, files, expected_size=None, *, x=0, y=0, radius=0):
    w, h, first = files["W"], files["H"], files["choice"]
    roster = ordered_names(folder)
    need(name_digest(roster) == record["names"])
    # These identities apply only to this read. Nothing device-specific is saved.
    home, before = base.snapshot(folder, roster)
    raw = h * (2 * w + 1)
    need(0 < before[0][2] == before[1][2] <= raw + raw // 32 + 65536 + 45)
    need(expected_size is None or before[0][2] == expected_size)
    size = before[2][2]
    need(0 < size <= 65535)
    streams = {}
    with ExitStack() as stack:
        for i in (first, 1 - first, 2):
            streams[i] = stack.enter_context(checked_open(folder / roster[i], before[i]))
        data = streams[2].read(size + 1)
        need(len(data) == size and sha256(data).hexdigest() == record["csv"])
        # The digest preserves the complete CSV checked at creation.
        header, row = csv.reader(io.StringIO(data.decode("utf-8"), newline=""), strict=True)
        need(len(header) == len(row) == 19 and row[11] == str(files["pixels"]))
        need(row[6:8] == [base.fixed(n, files["pixels"]) for n in files["hits"]])
        if record["v"] == 2:
            check_source_csv(record, header, row, roster)
        pins = dict(record, supported=files["pixels"])
        output = base.scan(streams, files, pins, x, y, radius)
    need(base.snapshot(folder, roster) == (home, before))
    return output


def write_new(folder, path, data):
    # Also exclude alternate spellings of this exact destination directory.
    need(not path.parent.samefile(folder))
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        need(out.write(data) == len(data))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See --help.\n")


def main():
    cli = Parser(description=__doc__, allow_abbrev=False)
    modes = cli.add_subparsers(dest="mode", required=True)
    save = modes.add_parser("save", help="save a pair-only v1 ledger (origin unavailable)", allow_abbrev=False)
    read = modes.add_parser("open", help="review a relocated export", allow_abbrev=False)
    for mode in (save, read):
        mode.add_argument("--ready", required=True, help="absolute three-file directory")
        mode.add_argument("--ledger", required=True, help="absolute ledger file outside the export")
    save.add_argument("--receipt", required=True)
    save.add_argument("--pins", required=True)
    read.add_argument("--pin", required=True, help="trusted 64-hex ledger digest from open_export or save")
    read.add_argument("--graph-sha256", help="require this exact v2 model graph digest")
    read.add_argument("--x", required=True, type=int, help="column from zero")
    read.add_argument("--y", required=True, type=int, help="row from zero")
    read.add_argument("--radius", type=int, default=8, help="crop radius 0 to 32 (default 8)")
    read.add_argument("--html", help="new absolute .html path outside the export")
    flags = [arg.partition("=")[0] for arg in sys.argv[1:] if arg.startswith("--")]
    if len(flags) != len(set(flags)):
        cli.error("repeated option")
    args = cli.parse_args()

    stage = "checking locations"
    try:
        folder, ledger = base.local(args.ready), base.local(args.ledger)
        need(folder not in ledger.parents)
        if args.mode == "save":
            need(not os.path.lexists(ledger))
            stage = "checking original receipt"
            record, length = create_record(args, folder)
            stage = "verifying original files"
            check_pair(folder, record, decision(record), length)
            stage = "saving ledger"
            data = ledger_bytes(record)
            write_new(folder, ledger, data)
            print(sha256(data).hexdigest(), flush=True)
        else:
            html = None
            if args.html is not None:
                html = base.local(args.html)
                need(folder not in html.parents and html.suffix.lower() == ".html")
                need(not os.path.lexists(html))
            stage = "checking saved decision"
            data = base.read_small(ledger, LIMIT)
            need(sha256(data).hexdigest() == args.pin)
            record = base.json_record(data)
            files = decision(record)
            if record["v"] == 2:
                need(data == ledger_bytes(record))
            if args.graph_sha256 is not None:
                need(record["v"] == 2 and record["source"]["mode"] == "model"
                     and record["source"]["graphSha256"] == args.graph_sha256)
            stage = "checking sample location"
            uint(args.x, files["W"] - 1)
            uint(args.y, files["H"] - 1)
            uint(args.radius, 32)
            stage = "checking moved files"
            report, crops = check_pair(folder, record, files, x=args.x, y=args.y, radius=args.radius)
            if record["v"] == 2:
                report = sourced(report, record, "sender")
            if html is not None:
                stage = "writing comparison"
                write_new(folder, html, base.render_html(report, crops))
            print(json.dumps(report, separators=(",", ":")), flush=True)
        return 0
    except (ValueError, OSError, KeyError, IndexError, TypeError, RuntimeError, OverflowError, csv.Error):
        print(f"Refused while {stage}.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
