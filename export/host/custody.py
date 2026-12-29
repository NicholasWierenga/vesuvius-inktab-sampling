"""Read-only acceptance of a finished, private InkTab job.

Input is the parent-owned checked plan and the counters observed at the pipe.
Never trust a path from JSON. Require the fixed single-sheet writer layout,
including stored-block grayscale/alpha PNGs and exactly one CSV record.
Assumes a stationary local tree with exclusive ownership throughout.
"""

from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import zlib


class CustodyError(ValueError):
    """The completed handoff cannot be established."""


def _need(ok, message):
    if not ok:
        raise CustodyError(message)


def _keys(value, fields):
    _need(type(value) is dict and value.keys() == set(fields.split()),
          "invalid record fields")


def _hex(value, length=64):
    _need(type(value) is str and len(value) == length
          and re.fullmatch("[0-9a-f]+", value), "invalid lowercase digest or id")
    return value


def _int(value, low, high):
    _need(type(value) is int and low <= value <= high, "invalid integer")
    return value


def _same(actual, expected):
    # Do not let true, 1 and 1.0 interchange in counts or flags.
    _need(type(actual) is type(expected), "wrong value type")
    if type(expected) is dict:
        _need(actual.keys() == expected.keys(), "inconsistent record fields")
        for key, value in expected.items():
            _same(actual[key], value)
    elif type(expected) is list:
        _need(len(actual) == len(expected), "wrong vector length")
        for x, y in zip(actual, expected):
            _same(x, y)
    else:
        _need(actual == expected, "inconsistent record value")


def _direct(st):
    return not (getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _members(directory, count):
    st = directory.lstat()
    _need(stat.S_ISDIR(st.st_mode) and _direct(st), "expected a direct directory")
    names = set()
    with os.scandir(directory) as entries:
        for entry in entries:
            _need(len(names) < count, "unexpected directory entry")
            names.add(entry.name)
    _need(len(names) == count, "missing directory entry")
    return names


def _identity(st):
    _need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and _direct(st),
          "expected a single-link regular file")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@contextmanager
def _reader(path, low, high):
    before = path.lstat()
    expected = _identity(before)
    _need(low <= before.st_size <= high, "unexpected file length")
    with path.open("rb") as source:
        _need(_identity(os.fstat(source.fileno())) == expected, "file replaced")
        yield source, before.st_size
        _need(source.read(1) == b"" and _identity(os.fstat(source.fileno())) == expected
              and _identity(path.lstat()) == expected, "changed or trailing file contents")


def _small(path, limit):
    with _reader(path, 1, limit) as (source, size):
        data = source.read(size)
        _need(len(data) == size, "short file")
        return data


def _unique(pairs):
    obj = dict(pairs)
    _need(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def _bad_number(_):
    raise CustodyError("non-finite JSON number")


def _integer(text):
    _need(text != "-0", "invalid negative zero")
    return int(text)


def _record(path, limit):
    wire = _small(path, limit)
    _need(wire.startswith(b"{") and wire.endswith(b"}\n") and b"\r" not in wire
          and wire.count(b"\n") == 1, "invalid JSON framing")
    obj = json.loads(wire.decode("utf-8"), object_pairs_hook=_unique,
                     parse_int=_integer, parse_constant=_bad_number)
    return obj, sha256(wire).hexdigest()


def _png_size(width, height):
    raw = (2 * width + 1) * height
    return 51 + raw + 17 * ((raw + 65534) // 65535)


# Tone 42 spans both sides of the strict probability > 0.7 test. Bounds
# are independently checkable, but the display cannot recover exact hits.
_TONES = bytes(1 if g < 42 else 2 if g == 42 else 0 if g <= 235 else 3
               for g in range(256))


def _planes(path, width, height, supported, hits, png_pin, gray_pin, alpha_pin):
    stride = 2 * width + 1
    length = _png_size(width, height)
    wire, tones, mask = sha256(), sha256(), sha256()
    with _reader(path, length, length) as (source, _):
        def take(size):
            data = source.read(size)
            _need(len(data) == size, "short PNG")
            wire.update(data)
            return data

        def chunk(tag, size):
            # The size comes only from the checked raster and writer layout.
            packet = take(12 + size)
            _need(packet[:8] == struct.pack(">I4s", size, tag)
                  and packet[-4:] == struct.pack(">I", zlib.crc32(packet[4:-4])),
                  "unexpected PNG chunk or CRC")
            return packet[8:-4]

        _need(take(8) == b"\x89PNG\r\n\x1a\n"
              and chunk(b"IHDR", 13) == struct.pack(">IIBBBBB", width, height, 8, 4, 0, 0, 0),
              "wrong PNG dimensions or format")
        decoder = zlib.decompressobj()
        carry = b""
        pixels = certain = ambiguous = 0
        raw = stride * height
        for offset in range(0, raw, 65535):
            size = min(65535, raw - offset)
            last = offset + size == raw
            prefix = b"\x78\x01" if offset == 0 else b""
            data = chunk(b"IDAT", len(prefix) + 5 + size + (4 if last else 0))
            header = prefix + struct.pack("<BHH", int(last), size, 65535 - size)
            _need(data.startswith(header), "unexpected PNG block")
            block = decoder.decompress(data, size + 1)
            _need(len(block) == size and not decoder.unconsumed_tail
                  and not decoder.unused_data and decoder.eof == last,
                  "invalid PNG stream")
            # A block may split a pixel or any part of a scanline.
            rows = carry + block
            end = len(rows) - len(rows) % stride
            for start in range(0, end, stride):
                _need(rows[start] == 0, "wrong PNG filter")
                gray = rows[start + 1:start + stride:2]
                alpha = rows[start + 2:start + stride:2]
                opaque = alpha.count(255)
                off = width - opaque
                _need(alpha.count(0) == off, "nonbinary alpha")
                if off:
                    # Binary alpha is also a bit mask for transparent black.
                    _need(not (int.from_bytes(gray) & ~int.from_bytes(alpha)),
                          "nonblack transparent pixel")
                classes = gray.translate(_TONES)
                _need(3 not in classes, "invalid display tone")
                certain += classes.count(1) - off
                ambiguous += classes.count(2)
                pixels += opaque
                tones.update(gray)
                mask.update(alpha)
            carry = rows[end:]
        _need(not carry and chunk(b"IEND", 0) == b"", "incomplete PNG")
    _need((wire.hexdigest(), tones.hexdigest(), mask.hexdigest())
          == (png_pin, gray_pin, alpha_pin), "PNG or plane pin mismatch")
    _need(pixels == supported and certain <= hits <= certain + ambiguous,
          "PNG contradicts supported or hit counts")


_CORE = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"
_MODEL = "argus-v3"
_COLUMNS = (
    "id,model,volume,x,y,z,ink_fraction,reversed_fraction,shifts,done,total,"
    "supported_pixels,sheet_index,run_state,completed_sheets,total_sheets,"
    "interrupted_sheets,failed_sheets,orientation_swapped"
)


def _rounded(number, scale=1):
    # Math.round ties toward +infinity. For nonnegative scores this also
    # implements toFixed using the exact binary64 value, including ties.
    numerator, denominator = number.as_integer_ratio()
    return (2 * scale * numerator + denominator) // (2 * denominator)


def _fraction(score):
    units = _rounded(score, 100000)
    return f"{units // 100000}.{units % 100000:05d}"


def _cell(value):
    text = str(value)
    if any(c in text for c in '\r\n",'):
        return '"' + text.replace('"', '""') + '"'
    return text


# ECMAScript trim does not use exactly the Python str.strip character set.
_JS_SPACE = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
             "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")


def _summary(capture, result, ready):
    _keys(capture, "id model volume mean sign slot")
    _same(capture["model"], _MODEL)
    _same(capture["sign"], 1)
    _same(capture["slot"], 1)
    name, volume, center = capture["id"], capture["volume"], capture["mean"]
    _need(type(name) is str and 0 < len(name.encode("utf-16-le")) <= 8192
          and "\0" not in name and name.strip(_JS_SPACE),
          "invalid sheet identity")
    _need(type(volume) is str and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,255}", volume),
          "invalid volume name")
    _need(type(center) is list and len(center) == 3 and
          all(type(v) in (int, float) and abs(v) < 2**53 and math.isfinite(v) for v in center),
          "invalid sheet mean")
    stem = re.sub("[^a-zA-Z0-9_.-]+", "_", name)[:96]
    _need(not stem.startswith(".") and ".." not in stem
          and not re.match(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", stem, re.I),
          "unsafe image stem")
    k = result["k"]
    shifts = [str(i) for i in range(1 - k, k, 2)]
    tag = _MODEL + "_z" + "_".join(shifts)
    orders = ["mesh-order", "flipped"]
    names = [f"{stem}_sheet1_{tag}_{order}.png" for order in orders]
    selected = result["choice"]
    row = [name, _MODEL, volume, *map(_rounded, center), *map(_fraction, result["score"]),
           "|".join(shifts), result["done"], result["total"], result["pixels"],
           1, "complete", 1, 1, 0, 0, 0]
    csv = (_COLUMNS + "\r\n" + ",".join(map(_cell, row))).encode("utf-8")
    files = dict(result, directory=str(ready), pngNames=names, primaryName=names[selected],
                 csvName=f"inktab-scores_{tag}_complete_1of1.csv", order=orders[selected],
                 status="complete" if result["pixels"] else "no-support",
                 pngBytesEach=_png_size(result["W"], result["H"]), csvBytes=len(csv))
    return files, csv


def _geometry(plan):
    _keys(plan, "version model W H k total maxCalls jobId coreSha256 inputsSha256")
    _same(plan["version"], 1)
    _same(plan["model"], _MODEL)
    _need(_hex(plan["coreSha256"]) == _CORE, "wrong core profile")
    _hex(plan["jobId"], 32)
    _hex(plan["inputsSha256"])
    width = _int(plan["W"], 1, 65536)
    height = _int(plan["H"], 1, 65536)
    k = _int(plan["k"], 1, 7)
    _need(k in (1, 5, 7) and width * height <= 134217728, "invalid raster or preset")
    total = max(1, (width - 1) // 128) * max(1, (height - 1) // 128)
    _same(plan["total"], total)
    _same(plan["maxCalls"], 2 * total * k)
    return {"W": width, "H": height, "k": k}


def _counts(result, spec, total, calls, windows, attempts, blanks):
    _keys(result, "W H k total done windows attempts blanks pixels hits score choice")
    width, height, k = spec["W"], spec["H"], spec["k"]
    _int(blanks, 0, total)
    _int(windows, k * (total - blanks), k * total - blanks)
    _same(attempts, windows + blanks)
    _same(calls, 2 * windows)
    # The command bridge rejects any nonblank sample outside the sheet.
    maximum = min(width * height, windows * min(256, width) * min(256, height))
    pixels = _int(result["pixels"], int(windows > 0), maximum)
    hits = result["hits"]
    _need(type(hits) is list and len(hits) == 2, "expected two hit counts")
    for count in hits:
        _int(count, 0, pixels)
    # JSON.stringify represents each integral binary64 score as an integer.
    scores = [0 if h == 0 else 1 if h == pixels else h / pixels for h in hits]
    _same(result, dict(spec, total=total, done=total, windows=windows, attempts=attempts,
                       blanks=blanks, pixels=pixels, hits=hits, score=scores,
                       choice=int(hits[1] > hits[0])))


def _tree(job):
    _need(job.is_absolute() and str(job.resolve(strict=True)) == str(job),
          "expected canonical absolute job")
    _need(_members(job, 4) == {"setup.json", "terminal.json", "out", "result.json"},
          "unexpected job layout")
    out = job / "out"
    fixed = {"receipt.json", "pins.json"}
    members = _members(out, 3)
    _need(fixed <= members, "missing output records")
    stage = (members - fixed).pop()
    _need(re.fullmatch("inktab-[A-Za-z0-9]{6}", stage), "invalid output stage")
    _need(_members(out / stage, 1) == {"ready"}, "output not committed")
    return out / stage / "ready"


def _verify(job, plan, setup_sha256, calls, transcript, windows, attempts, blanks):
    spec = _geometry(plan)
    ready = _tree(job)
    out = job / "out"
    setup, setup_pin = _record(job / "setup.json", 4096)
    _same(setup_pin, _hex(setup_sha256))
    _same(setup, plan)
    record, result_pin = _record(job / "result.json", 262144)
    _keys(record, "version complete jobId setupSha256 coreSha256 inputsSha256 model "
                  "service files result pinsSha256 receiptSha256")
    receipt, receipt_pin = _record(out / "receipt.json", 262144)
    pins, pins_pin = _record(out / "pins.json", 4096)
    _keys(receipt, "files result capture spec")
    _keys(pins, "receipt supported hits gray0 gray1 alpha png0 png1 csv")
    for key in ("gray0", "gray1", "alpha", "png0", "png1", "csv"):
        _hex(pins[key])
    _same(pins["receipt"], receipt_pin)
    _same(receipt["spec"], spec)
    result = record["result"]
    _counts(result, spec, plan["total"], calls, windows, attempts, blanks)
    _same(receipt["result"], result)
    _same(pins["supported"], result["pixels"])
    _same(pins["hits"], result["hits"])
    files, expected_csv = _summary(receipt["capture"], result, ready)
    _same(receipt["files"], files)
    if calls == 0:
        _same(transcript, sha256().hexdigest())
    service = dict(calls=calls, windows=windows, transcript=_hex(transcript),
                   acknowledged=True, replyEOF=True)
    _same(record, dict(version=1, complete=True, jobId=plan["jobId"],
                       setupSha256=setup_pin, coreSha256=_CORE, inputsSha256=plan["inputsSha256"],
                       model=_MODEL, service=service, files=files, result=result,
                       pinsSha256=pins_pin, receiptSha256=receipt_pin))
    _need(_members(ready, 3) == {*files["pngNames"], files["csvName"]},
          "unexpected ready members")
    csv = _small(ready / files["csvName"], 65535)
    _need(csv == expected_csv and sha256(csv).hexdigest() == pins["csv"],
          "CSV contents or pin mismatch")
    for i, name in enumerate(files["pngNames"]):
        _planes(ready / name, spec["W"], spec["H"], result["pixels"], result["hits"][i],
                pins[f"png{i}"], pins[f"gray{i}"], pins["alpha"])
    return dict(record, resultSha256=result_pin, pins=pins, capture=receipt["capture"])


def verify_result(job: Path, *, plan: dict, setup_sha256: str, calls: int,
                  transcript: str, windows: int, attempts: int, blanks: int) -> dict:
    """Cross-check Node handoff against the original plan and observed service.

    Call only after clean request EOF and child exit, before writing completion.
    Parent owns pre-ACK validation and the immutable terminal.json hash recheck.
    Returns the verified Node record, resultSha256, pins and receipt capture.
    Parent compares capture id and volume to its independently bound inputs.
    No files are created or repaired. Refusals use path-free diagnostics.
    """
    try:
        return _verify(Path(job), plan, setup_sha256, calls, transcript, windows, attempts, blanks)
    except CustodyError:
        raise
    except (OSError, ValueError, TypeError, OverflowError, RuntimeError, zlib.error, struct.error):
        raise CustodyError("unreadable or malformed custody evidence") from None
