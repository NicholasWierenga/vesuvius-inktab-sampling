"""Verify one stationary InkTab ready directory and inspect a point in both maps.

Python 3.12, standard library only. Use independent pins and absolute local
paths in a private workspace. Keep the export unchanged throughout review.
"""
import argparse
from contextlib import ExitStack, contextmanager
import csv
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import sys
import zlib


ROLES = ("mesh-order", "flipped")
HASHES = ("receipt", "csv", "png0", "png1", "gray0", "gray1", "alpha")


def need(ok):
    if not ok:
        raise ValueError("inconsistent export")


def uint(value, high):
    need(type(value) is int and 0 <= value <= high)
    return value


def json_record(data):
    def unique(pairs):
        obj = dict(pairs)
        need(len(obj) == len(pairs))
        return obj

    def integer(token):
        need(token != "-0")
        return int(token)

    def real(token):
        value = float(token)
        need(math.isfinite(value))
        return value

    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                     parse_int=integer, parse_float=real, parse_constant=real)
    need(type(obj) is dict)
    return obj


_WINDOWS = os.name == "nt"


def identity(info, directory=False):
    need(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    birth = None
    if directory:
        need(stat.S_ISDIR(info.st_mode) and info.st_ino)
    else:
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        need(info.st_dev > 0 and info.st_ino > 0)
        if _WINDOWS:
            birth = getattr(info, "st_birthtime_ns", None)
            need(type(birth) is int)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, birth, info.st_ctime_ns


@contextmanager
def checked_open(path, before):
    """Match path to handle at open, then compare the handle with itself."""
    with path.open("rb") as stream:
        opened = identity(os.fstat(stream.fileno()))
        # Windows lstat and fstat may give ctime different meanings.
        # Compare birth time across APIs and retain each API's own ctime.
        need(opened[:-1] == before[:-1] if _WINDOWS else opened == before)
        yield stream
        need(identity(os.fstat(stream.fileno())) == opened)


def local(text):
    """Validate every parent before opening files. Assumes exclusive ownership."""
    path = Path(text)
    need(path.is_absolute() and str(path) == text and ".." not in path.parts)
    need(not text.startswith(("//", "\\\\")) and path.name and "\0" not in text)
    if os.name == "nt":
        need(all(":" not in part and not part.endswith((" ", "."))
                 for part in path.parts[1:]) and not path.is_reserved())
    for parent in reversed(path.parents):
        identity(parent.lstat(), directory=True)
    need(path.parent.resolve(strict=True) == path.parent)
    return path


def snapshot(ready, roster):
    home = identity(ready.lstat(), directory=True)
    remaining = set(roster)
    need(len(remaining) == 3)
    with os.scandir(ready) as entries:
        for entry in entries:
            need(entry.name in remaining)
            remaining.remove(entry.name)
    need(not remaining)
    members = [identity((ready / name).lstat()) for name in roster]
    need(len({s[:2] for s in members}) == 3)
    return home, members


def read_small(path, limit):
    before = identity(path.lstat())
    need(0 < before[2] <= limit)
    with checked_open(path, before) as stream:
        data = stream.read(before[2] + 1)
        need(len(data) == before[2])
    need(identity(path.lstat()) == before)
    return data


def _nearest(value, scale=1):
    # Round the binary64 value times scale exactly, with ties toward +infinity.
    n, d = value.as_integer_ratio()
    return (2 * scale * n + d) // (2 * d)


def fixed(hits, pixels):
    # toFixed(5) rounds the binary64 quotient, not the exact rational score.
    units = _nearest(hits / pixels if pixels else 0, 100_000)
    whole, fraction = divmod(units, 100_000)
    return f"{whole}.{fraction:05d}"


CSV_HEADER = ("id,model,volume,x,y,z,ink_fraction,reversed_fraction,shifts,done,total,"
              "supported_pixels,sheet_index,run_state,completed_sheets,total_sheets,"
              "interrupted_sheets,failed_sheets,orientation_swapped")


def export_names(ident, model, shifts):
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", ident)[:96]
    need(not stem.startswith(".") and ".." not in stem)
    need(not re.match(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", stem.lower()))
    run = model + "_z" + "_".join(map(str, shifts))
    names = [f"{stem}_sheet1_{run}_{role}.png" for role in ROLES]
    return names, f"inktab-scores_{run}_complete_1of1.csv"


def check_contract(files, result, capture, spec, pins):
    """Reconstruct one completed export. Return its exact expected CSV bytes."""
    need(all(type(v) is dict for v in (files, result, capture, spec, pins)))
    need({"W", "H", "k"} <= spec.keys() <= {"W", "H", "k", "sign"})
    w, h = uint(spec["W"], 65536), uint(spec["H"], 65536)
    k = uint(spec["k"], 7)
    need(w and h and k in (1, 5, 7))
    required = {"id", "model", "volume", "mean"}
    need(required <= capture.keys() <= required | {"k", "sign", "slot", "shifts"})
    need(uint(capture.get("k", k), 7) == k)
    for record in (spec, capture, result):
        need(uint(record.get("sign", 1), 1) == 1)
    shifts = list(range(1 - k, k, 2))
    for record in (capture, result):
        need(uint(record.get("slot", 1), 1) == 1)
        supplied = record.get("shifts", shifts)
        need(supplied == shifts and all(type(s) is int for s in supplied))

    ident, model, volume = capture["id"], capture["model"], capture["volume"]
    need(model in ("argus-v3", "reader-v3", "reader-v4", "ink-9um"))
    # Require a nonblank ECMAScript string of at most 4096 UTF-16 code units.
    for label in (ident, volume):
        need(type(label) is str and "\0" not in label and len(label.encode("utf-16-le")) <= 8192)
        need(re.search(r"[^\t-\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]", label))
    mean = capture["mean"]
    need(type(mean) is list and len(mean) == 3)
    need(all(type(v) in (int, float) and abs(v) < 2**53 for v in mean))
    names, csv_name = export_names(ident, model, shifts)

    pixels = uint(pins["supported"], w * h)
    hits = pins["hits"]
    need(type(hits) is list and len(hits) == 2)
    for n in hits:
        uint(n, pixels)
    # The denominator is shared. A true tie, including zero support, selects mesh.
    choice = int(hits[1] > hits[0])
    status = "complete" if pixels else "no-support"
    total = max(1, (w - 1) // 128) * max(1, (h - 1) // 128)
    windows = uint(result["windows"], k * total)
    blanks = uint(result["blanks"], total)
    attempts = windows + blanks
    need(k * (total - blanks) <= windows and total <= attempts <= k * total)
    need(pixels <= windows * min(w, 256) * min(h, 256))
    need(pixels or not windows or min(w, h) < 256)
    counts = dict(W=w, H=h, k=k, total=total, done=total, choice=choice,
                  pixels=pixels, windows=windows, blanks=blanks, attempts=attempts)
    for record in (files, result):
        for key, value in counts.items():
            need(uint(record[key], value) == value)
        need(record["hits"] == hits and all(type(n) is int for n in record["hits"]))
        scores = record["score"]
        need(type(scores) is list and len(scores) == 2)
        for n, score in zip(hits, scores):
            need(type(score) in (int, float) and score == n / max(1, pixels)
                 and math.copysign(1, score) > 0)

    flags = ("failed", "stopped", "aborted", "interrupted", "cancelled",
             "canceled", "partial", "swap", "orientation_swapped")
    need(all(result.get(key) in (None, False, "") for key in flags))
    need(result.get("complete") is not False and result.get("ok") is not False)
    need(result.get("run_state", "complete") == "complete")
    labels = dict(pngNames=names, primaryName=names[choice], order=ROLES[choice],
                  csvName=csv_name, status=status)
    need(files.keys() == counts.keys() | labels.keys() |
         {"directory", "score", "hits", "pngBytesEach", "csvBytes"})
    need(type(files["directory"]) is str and files["directory"])
    for key, value in labels.items():
        need(files[key] == value and result.get(key, value) == value)
    raw = h * (1 + 2 * w)
    need(uint(files["pngBytesEach"], raw + max(65536, raw // 8) + 64 * h + 4096) > 0)

    row = [ident, model, volume, *map(_nearest, mean), *(fixed(n, pixels) for n in hits),
           "|".join(map(str, shifts)), total, total, pixels, 1, "complete", 1, 1, 0, 0, 0]
    text = io.StringIO(newline="")
    text.write(CSV_HEADER + "\r\n")
    csv.writer(text, lineterminator="\r\n").writerow(row)
    expected = text.getvalue().removesuffix("\r\n").encode("utf-8")
    need(uint(files["csvBytes"], 65535) == len(expected))
    return expected


def png_rows(stream, w, h, wire):
    """Yield gray and alpha planes per row. Exhaust to verify the trailer."""
    need(1 <= w <= 65536 and 1 <= h <= 65536)
    stride = 1 + 2 * w
    raw = stride * h

    def take(size):
        data = stream.read(size)
        need(len(data) == size)
        wire.update(data)
        return data

    def chunks():
        need(take(8) == b"\x89PNG\r\n\x1a\n")
        header = struct.pack(">4sIIBBBBB", b"IHDR", w, h, 8, 4, 0, 0, 0)
        need(take(21) == struct.pack(">I", 13) + header)
        need(take(4) == struct.pack(">I", zlib.crc32(header)))

        # Bound framing as well as payload. The caller pins the exact file size.
        budget = raw + (raw >> 5) + 65536
        for index in range(65 + h + (raw >> 13)):
            size, tag = struct.unpack(">I4s", take(8))
            if tag == b"IEND":
                need(index > 0 and size == 0)
                need(take(4) == struct.pack(">I", zlib.crc32(tag)))
                need(stream.read(1) == b"")
                yield b""  # Drain pending output under the same hard limit.
                return
            budget -= 12 + size
            need(tag == b"IDAT" and size < 2**31 and budget >= 0)
            crc = zlib.crc32(tag)
            while size:
                part = take(min(size, 65536))
                crc = zlib.crc32(part, crc)
                size -= len(part)
                yield part
            need(take(4) == struct.pack(">I", crc))
        need(False)

    decoder = zlib.decompressobj()
    left = raw
    carry = b""
    try:
        for block in chunks():
            final = not block
            while block or (final and not decoder.eof):
                need(not decoder.eof)
                plain = decoder.decompress(block, min(65536, left + 1))
                need(not decoder.unused_data and len(plain) <= left)
                tail = decoder.unconsumed_tail
                need(plain or decoder.eof or len(tail) < len(block))
                left -= len(plain)
                block = tail
                buf = carry + plain
                end = len(buf) - len(buf) % stride
                for start in range(0, end, stride):
                    need(buf[start] == 0)
                    stop = start + stride
                    yield buf[start + 1:stop:2], buf[start + 2:stop:2]
                carry = buf[end:]
    except zlib.error:
        raise ValueError("Invalid compressed PNG") from None
    need(decoder.eof and left == 0 and not carry)


# Rendered gray 42 straddles the strict 0.7 threshold. More than one exact
# decision can fit the very same raster, so only test feasibility here.
# Classify in a single byte pass: 1 definite, 2 ambiguous, 3 out of range.
_TONES = bytes(1 if g < 42 else 2 if g == 42 else 3 if g > 235 else 0
               for g in range(256))


def scan(images, files, pins, x, y, radius):
    w, h, first = files["W"], files["H"], files["choice"]
    order = (first, 1 - first)
    left, top = max(0, x - radius), max(0, y - radius)
    right, bottom = min(w, x + radius + 1), min(h, y + radius + 1)
    crops = [[], []]
    hashes = {key: sha256() for key in ("png0", "png1", "gray0", "gray1", "alpha")}
    sources = {j: png_rows(images[j], w, h, hashes[f"png{j}"]) for j in order}
    supported = 0
    definite, uncertain = [0, 0], [0, 0]

    # Strict zip consumes both generators past their final rows. This checks
    # the zlib trailers, chunk CRCs, IEND and EOF even for a top-left sample.
    for row, pair in enumerate(zip(*sources.values(), strict=True)):
        alpha = pair[0][1]
        count = alpha.count(255)
        need(pair[1][1] == alpha and count + alpha.count(0) == w)
        hashes["alpha"].update(alpha)
        supported += count
        # A transparent site must have every gray bit clear.
        holes = ~int.from_bytes(alpha, "big") if count < w else 0
        for j, (gray, _) in zip(order, pair):
            classes = gray.translate(_TONES)
            need(3 not in classes)
            need(not holes or (int.from_bytes(gray, "big") & holes) == 0)
            hashes[f"gray{j}"].update(gray)
            definite[j] += classes.count(1) - (w - count)
            uncertain[j] += classes.count(2)
            if top <= row < bottom:
                pixels = bytearray(2 * (right - left))
                pixels[::2], pixels[1::2] = gray[left:right], alpha[left:right]
                crops[j].append(bytes(pixels))

    need(supported == pins["supported"])
    for j, hits in enumerate(pins["hits"]):
        need(definite[j] <= hits <= definite[j] + uncertain[j])
    need(all(hash_.hexdigest() == pins[key] for key, hash_ in hashes.items()))
    offset = 2 * (x - left)
    samples = []
    for j in order:
        g, a = crops[j][y - top][offset:offset+2]
        samples.append(dict(order=ROLES[j], gray=g, alpha=a))
    report = {key: files[key] for key in
              ("W", "H", "pixels", "hits", "score", "choice", "order", "status")}
    report.update(origin="unavailable", source=None)
    report.update(x=x, y=y, crop=[left, top, right-left, bottom-top], samples=samples,
                  scoreText=[fixed(n, supported) for n in pins["hits"]])
    return report, crops


# Only this documented digest and length identify the static export.
QDQ_SHA256 = "59d6d8bd1aded67fc8240d298c69b4e924c2d07c65292b4482138ad7b786c684"
QDQ_BYTES = 38_105_476


def source_line(report):
    """The checking route supplies origin. No display text comes from a ledger."""
    origin = report.get("origin", "unavailable")
    source = report.get("source")
    if source is None:
        need(origin == "unavailable")
        return "Origin unavailable · Model use and graph identity unavailable."
    prefix = {"host": "Checked host record", "sender": "Sender reports"}[origin]
    calls = source["calls"]
    if source["mode"] == "standin":
        return f"{prefix} · Generated stand-in · {calls:d} fixed replies · No model used."
    digest = source["graphSha256"]
    need(source["mode"] == "model" and re.fullmatch("[0-9a-f]{64}", digest))
    need(digest != QDQ_SHA256 or source["graphBytes"] == QDQ_BYTES)
    label = "Argus V3 static INT8 QDQ" if digest == QDQ_SHA256 else "Other graph"
    activity = f"CPU inference · {calls:d} calls" if calls else "No inference · 0 calls · Graph configured"
    return f"{prefix} · {activity} · {label} · Graph SHA-256 {digest}"


def render_html(report, crops):
    """Display the checked crop and source without host paths or raw metadata."""
    from html import escape
    from itertools import groupby

    left, top, w, h = report["crop"]
    x, y = report["x"], report["y"]
    u, v = x - left, y - top
    hits, pixels, choice = report["hits"], report["pixels"], report["choice"]
    csv_scores = [escape(s) for s in report["scoreText"]]
    gap = abs(hits[0] - hits[1])
    if not pixels:
        decision = "No supported pixels. Mesh order appears first by convention."
    elif not gap:
        decision = "Exact tie. Mesh order appears first by convention."
    else:
        first = ("Mesh order", "Flipped")[choice]
        decision = f"{first} leads by {gap:d} {'hit' if gap == 1 else 'hits'} across the sheet."
        if csv_scores[0] == csv_scores[1]:
            decision += f" Both CSV scores round to {csv_scores[0]}."

    notice = ""
    if pixels and not report["samples"][0]["alpha"]:  # Both maps share the verified mask.
        notice = ("<p><strong>This pixel is transparent in both maps.</strong> "
                  "Neither direction has local support.</p>")

    def picture(rows, label):
        # One SVG path per gray value. Binary alpha leaves unsupported sites clear.
        paths = {}
        for j, row in enumerate(rows):
            start = 0
            for (gray, alpha), run in groupby(zip(row[::2], row[1::2])):
                length = sum(1 for _ in run)
                if alpha:
                    paths.setdefault(gray, []).append(f"M{start} {j}h{length}")
                start += length
        strokes = "".join(f'<path stroke="#{g * 0x010101:06x}" d="{"".join(parts)}"/>'
                          for g, parts in paths.items())
        scale = min(32, 408 // max(w + 2, h + 2))
        return f"""<svg role="img" aria-label="{label} crop with pixel ({x:d}, {y:d}) marked"
 width="{scale*(w+2):d}" height="{scale*(h+2):d}" viewBox="-1 -1 {w+2:d} {h+2:d}">
<rect width="{w:d}" height="{h:d}" fill="#b7e4fb"/>
<g transform="translate(0 .5)" shape-rendering="crispEdges" fill="none">{strokes}</g>
<g fill="none" stroke="#c63809">
<path d="M{u+.5} -1v1M-1 {v+.5}h1" stroke-width=".75"/>
<g transform="translate({u:d} {v:d})">
<rect x="-.25" y="-.25" width="1.5" height="1.5" stroke="white" stroke-width=".48"/>
<rect x="-.25" y="-.25" width="1.5" height="1.5" stroke-width=".24"/>
</g></g></svg>"""

    cards = []
    for n, sample in enumerate(report["samples"], start=1):
        i = ROLES.index(sample["order"])
        state = "supported" if sample["alpha"] else "unsupported"
        cards.append(f"""<article>
<h2><span>0{n}</span> {ROLES[i]}</h2>
<p>{hits[i]:d} hits / {pixels:d} supported pixels · CSV <b>{csv_scores[i]}</b></p>
{picture(crops[i], ROLES[i])}
<p>Sample · <b>gray {sample['gray']:d}</b> · alpha {sample['alpha']:d} · {state}</p>
</article>""")

    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>InkTab · Pixel ({x:d}, {y:d})</title>
<style>
body{{margin:3vw auto;padding:0 1rem;max-width:62rem;background:#f3f6f5;color:#183538;
font:1rem/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}}
h1,h2,p{{margin:.5rem 0}}h1{{line-height:1.2}}span{{color:#086b65;margin-right:.5rem}}
.source{{padding:.7rem 1rem;border-left:4px solid #086b65;background:#e1f1ed;overflow-wrap:anywhere}}
section{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem;margin:1rem 0}}
article{{background:white;border:1px solid #cedddb;border-radius:.75rem;padding:.8rem 1rem}}
article:first-child{{border-color:#086b65}}svg{{display:block;max-width:100%;height:auto;margin:1rem auto}}
@media(max-width:40rem){{section{{grid-template-columns:1fr}}}}
</style>
<main><b>InkTab · {report['W']:d} × {report['H']:d} sheet</b>
<p class="source">{escape(source_line(report))}</p>
<h1>Pixel ({x:d}, {y:d})</h1>
{notice}<p><strong>{decision}</strong></p>
<p>Both crops cover {w:d} × {h:d} pixels from ({left:d}, {top:d}), counting from (0, 0)
at the top left. The orange frame marks the sample. Pale blue means transparent.</p>
<section aria-label="Directions in review order">{''.join(cards)}</section>
<p>Scores compare whole-sheet hit counts. Sample gray values alone cannot determine the exact score.</p>
</main></html>""".encode("utf-8")


def review(args):
    stage = "input paths"
    try:
        ready, receipt, trust = map(local, (args.ready, args.receipt, args.pins))
        need(ready.name == "ready" and receipt != trust)
        need(ready not in receipt.parents and ready not in trust.parents)
        html = None
        if args.html is not None:
            html = local(args.html)
            need(ready not in html.parents and html.suffix.lower() == ".html")
            need(not os.path.lexists(html))

        stage = "receipt and reference"
        pins = json_record(read_small(trust, 4096))
        need(pins.keys() == set(HASHES) | {"supported", "hits"})
        need(all(re.fullmatch("[0-9a-f]{64}", pins[k]) for k in HASHES))
        data = read_small(receipt, 256 * 1024)
        need(sha256(data).hexdigest() == pins["receipt"])
        record = json_record(data)
        need(record.keys() == {"files", "result", "capture", "spec"})
        expected = check_contract(**record, pins=pins)
        files = record["files"]
        need(files["directory"] == str(ready))
        stage = "sample location"
        uint(args.x, files["W"] - 1)
        uint(args.y, files["H"] - 1)
        uint(args.radius, 32)

        stage = "ready directory"
        roster = [*files["pngNames"], files["csvName"]]
        home, before = snapshot(ready, roster)
        need(before[0][2] == before[1][2] == files["pngBytesEach"])
        need(before[2][2] == len(expected))
        choice = files["choice"]
        with ExitStack() as stack:
            sources = {}
            for j in (choice, 1 - choice, 2):
                sources[j] = stack.enter_context(checked_open(ready / roster[j], before[j]))
            stage = "score CSV"
            actual = sources[2].read(len(expected) + 1)
            need(actual == expected and sha256(actual).hexdigest() == pins["csv"])
            stage = "paired image check"
            report, crops = scan(sources, files, pins, args.x, args.y, args.radius)
            stage = "final file identity"
        need(snapshot(ready, roster) == (home, before))

        if html is not None:
            stage = "writing comparison"
            content = render_html(report, crops)
            with open(html, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
                output.write(content)
        print(json.dumps(report, separators=(",", ":"), allow_nan=False), flush=True)
        return 0
    except (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError, OverflowError):
        print(f"Review refused during {stage}.", file=sys.stderr)
        return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--ready", required=True, help="original absolute ready directory")
    parser.add_argument("--receipt", required=True, help="exact producer JSON file")
    parser.add_argument("--pins", required=True, help="separately trusted JSON file")
    parser.add_argument("--x", type=int, required=True, help="column from zero")
    parser.add_argument("--y", type=int, required=True, help="row from zero")
    parser.add_argument("--radius", type=int, default=8, help="crop radius 0 to 32 (default 8)")
    parser.add_argument("--html", help="new absolute .html path outside ready")
    return review(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
