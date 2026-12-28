"""Prepare a separate ordinary InkTab source tree with opt-in depth reuse.

Local source transformation only. Supported five- and seven-shift presets only.
Use stable, readable byte volumes and stationary sheet geometry. This does not
add a data source, change inference, or certify a modified operator receipt.
"""
from hashlib import sha256
import re

_ORDINARY = "1dc7000b7d2e3f4f4fa9e07c076e11ded88b3b582a23c4ac4d59cba611caf868"


def _source(src):
    if type(src) is not bytes or sha256(src).hexdigest() != _ORDINARY:
        raise ValueError("Requires the supported LF-normalized ordinary operator core.")
    return [b""] + src.split(b"\n")  # use one-based physical lines


def _interior(lines):
    """Specialize only the corner addresses, leaving the expression unchanged."""
    raw = b"\n".join(lines[348:350])
    offsets = iter((0, 1, 64, 65, 4096, 4097, 4160, 4161))
    def local(_match):
        return ("lc[start+" + str(next(offsets)) + "]").encode("ascii")
    expr, count = re.subn(rb"\bat\([^()]*\)", local, raw)
    if count != 8:
        raise ValueError("Expected eight trilinear neighbors.")
    return b"""        if (X>=0 && Y>=0 && Z>=0 && X+1<width && Y+1<height && Z+1<depth &&
            (X&63)!==63 && (Y&63)!==63 && (Z&63)!==63) {
          const id = key(Z>>6,Y>>6,X>>6);
          if (id !== lk) { lc=need.get(id); lk=id; }
          if (lc) {
            const start=((Z&63)<<12)|((Y&63)<<6)|(X&63);
""" + expr + b"""
          }
          continue;
        }"""



_GUARD = b"""
// Eligible calls use a per-tile cursor. Raw and custom calls retain their methods.
const originalTile = Sheet.prototype.tile;
function openTail(sheet,V,x0,y0,S,D,shifts,model) {
  if (S!==256 || D!==17 || !(sheet instanceof Sheet) || sheet.tile!==originalTile ||
      !(sheet.step>0 && Number.isFinite(sheet.step)) || sheet.w<2 || sheet.h<2 ||
      (sheet.sign!==1 && sheet.sign!==-1) || (shifts.length!==5 && shifts.length!==7) ||
      !['argus-v3','reader-v3','reader-v4','ink-9um'].includes(model)) return null;
  for (let i=0; i<shifts.length; ++i)
    if (shifts[i]!==2*i+1-shifts.length) return null;
  return createTail(sheet,V,x0,y0,shifts,fastTile);
}
"""


def transform(src: bytes) -> bytes:
    lines = _source(src)
    # The private accelerated reader uses the local method's signature and
    # body with one exact specialization. The public method stays byte intact.
    header = b"async function fastTile" + lines[309][lines[309].index(b"("):]
    reader = b"\n".join([header, *lines[310:348], _interior(lines), *lines[348:356]])
    lines[579] += b"\n" + reader + b"\n" + _CURSOR + _GUARD
    lines[609] += b"\n      const nextTail=openTail(sheet,V,x0,y0,TILE,DEPTH,shifts,model);"
    prefix, rest = lines[612].split(b"await ", 1)
    method, suffix = rest.split(b";", 1)
    lines[612] = prefix + b"await (nextTail ? nextTail(shift) : " + method + b");" + suffix
    return b"\n".join(lines[1:])

def app_bytes(src: bytes) -> bytes:
    if sha256(src).hexdigest() != "3704e20b906217cc647c2efd46571832266fe837095b9606ffbf2896308d39d0":
        raise ValueError("Expected ordinary application")
    lines = src.split(b"\n")
    at = lines[34].index(b".map(")
    supported = b".filter(([key])=>['argus-v3','reader-v3','reader-v4','ink-9um'].includes(key))"
    lines[34] = lines[34][:at] + supported + lines[34][at:]
    return b"\n".join(lines)


def index_bytes(src: bytes) -> bytes:
    if sha256(src).hexdigest() != "2867c86b5a80e56edba69200e1a6c13565b3b538bf6408e9787af316df61f62b":
        raise ValueError("Expected ordinary entry point")
    lines = src.split(b"\n")
    # Omit the unsupported optional script without opening it.
    del lines[6]
    return b"\n".join(lines)


_CURSOR=b"""
function createTail(sheet, V, x0, y0, shifts, fastTile) {
  const SIDE = 256, AREA = SIDE * SIDE, D = 17;
  if (!Number.isSafeInteger(x0) || !Number.isSafeInteger(y0))
    throw new RangeError('Expected integer tile origin');
  if (!Array.isArray(shifts) && !ArrayBuffer.isView(shifts))
    throw new TypeError('Expected a depth preset');
  const order = Array.from(shifts), count = order.length;
  if (![5, 7].includes(count) || order.some((s, j) => s !== 2 * j - (count - 1)))
    throw new RangeError('Expected a centered five or seven window preset');
  const extra = 2 * (count - 1);
  let block, last, position = 0, busy = false, failed = false;

  function bytes(value, size) {
    return ArrayBuffer.isView(value) && value.length === size &&
      Object.prototype.toString.call(value) === '[object Uint8Array]';
  }

  async function read(depth, center) {
    const t = await fastTile.call(sheet, V, x0, y0, SIDE, depth, center);
    if (!bytes(t.mask, AREA) || !Number.isInteger(t.n) || t.n < 0 || t.n > AREA ||
        (t.vol === null ? t.n !== 0 : !bytes(t.vol, depth * AREA)))
      throw new TypeError('Malformed exact-sampler response');
    return t;
  }

  async function first(shift) {
    const t = await read(D, shift);
    if (t.vol === null) {
      block = t.vol;
      return {shift, n: t.n, mask: t.mask, vol: t.vol};
    }
    block = new Uint8Array((D + extra) * AREA);
    block.set(t.vol);
    // Store one plus the last supported plane. Planes 0 and 1 expire now.
    last = new Uint8Array(AREA);
    if (t.n) {
      for (let p = 0; p < AREA; ++p) {
        if (!t.mask[p]) continue;
        for (let z = D - 1; z >= 2; --z) {
          if (block[z * AREA + p]) { last[p] = z + 1; break; }
        }
      }
    }
    return {shift, n: t.n, mask: t.mask, vol: block.subarray(0, D * AREA)};
  }

  async function more(j, shift) {
    const start = 2 * j, end = start + D;
    const t = await read(2, shift + 7.5);
    if ((t.vol === null) !== (block === null))
      throw new Error('Geometric support changed within a tile');
    if (block !== null) block.set(t.vol, (end - 2) * AREA);
    const mask = new Uint8Array(AREA);
    if (block === null) return {shift, n: 0, mask, vol: null};

    // The new pair can be empty while the preceding 15 planes retain support.
    const high = (end - 1) * AREA, low = high - AREA;
    let n = 0;
    for (let p = 0; p < AREA; ++p) {
      if (block[high + p]) last[p] = end;
      else if (block[low + p]) last[p] = end - 1;
      if (last[p] > start) { mask[p] = 1; ++n; }
    }
    return {shift, n, mask, vol: block.subarray(start * AREA, end * AREA)};
  }

  return async function next(shift) {
    if (failed || busy || position === count || shift !== order[position])
      throw new Error('Failed, concurrent, exhausted or out-of-order tile cursor');
    busy = true;
    try {
      const j = position;
      const result = await (j === 0 ? first(shift) : more(j, shift));
      ++position;
      return result;
    } catch (error) {
      failed = true;
      throw error;
    } finally {
      busy = false;
    }
  };
}
"""

# The three transformations above operate only on pinned LF source bytes.
import argparse
from hashlib import sha256 as _tail_hash
import json
import os
from pathlib import Path
import stat


_TAIL_PINS = {
    "LICENSE": "091eb8d159383089109339863ba0e6870bfd29c83de13b9d4d9dd36d8dd2f54d",
    "PLANNER-LICENSE.txt": "ec5bbe939a0454806bd99b0a7a7fba3aa749f93baf69d268060741c52c92a03c",
    "index.html": "2867c86b5a80e56edba69200e1a6c13565b3b538bf6408e9787af316df61f62b",
    "js/app.js": "3704e20b906217cc647c2efd46571832266fe837095b9606ffbf2896308d39d0",
    "js/core.js": "1dc7000b7d2e3f4f4fa9e07c076e11ded88b3b582a23c4ac4d59cba611caf868",
}
_TAIL_MARK = "fast-tail.json"
_TAIL_LIMIT = 1 << 20


class _TailRefusal(ValueError):
    pass


def _tail_need(ok, message):
    if not ok:
        raise _TailRefusal(message)


def _tail_path(values):
    _tail_need(len(values) == 1, "Specify each path once.")
    raw = values[0]
    path = Path(raw)
    why = "Choose absolute, direct local directories without aliases."
    _tail_need(path.is_absolute() and path.name and ".." not in path.parts
               and str(path) == raw.replace("/", os.sep) and all(ord(c) >= 32 for c in raw), why)
    if os.name == "nt":
        _tail_need(len(path.drive) == 2 and path.drive[1] == ":", why)
        for part in path.parts[1:]:
            reserved = os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved()
            _tail_need(not reserved and ":" not in part and not part.endswith((" ", ".")), why)
    else:
        _tail_need(path.anchor == "/", why)
    return path


def _tail_stat(path, directory):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    _tail_need(kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
               "Expected direct files and folders without links or reparse points.")
    if not directory:
        _tail_need(info.st_nlink == 1 and 0 < info.st_size <= _TAIL_LIMIT, "Unexpected file size or link.")
    return info


def _tail_folder(path):
    for folder in (*reversed(path.parents), path):
        info = _tail_stat(folder, True)
    _tail_need(path.resolve(strict=True) == path, "Indirect directory.")
    return info


def _tail_read(path):
    _tail_folder(path.parent)
    before = _tail_stat(path, False)
    with path.open("rb") as stream:
        _tail_need(os.path.samestat(before, os.fstat(stream.fileno())), "File identity changed.")
        body = stream.read(_TAIL_LIMIT + 1)
    after = _tail_stat(path, False)
    _tail_need(os.path.samestat(before, after) and before.st_size == len(body) == after.st_size
               and before.st_mtime_ns == after.st_mtime_ns, "File changed while reading.")
    return body


def _tail_inputs(source):
    # No directory scan, external receipt, application imports or optional assets.
    return {name: _tail_read(source / name) for name in _TAIL_PINS}


def _tail_payload(raw):
    normalized = {name: body.replace(b"\r\n", b"\n") for name, body in raw.items()}
    for name, pin in _TAIL_PINS.items():
        _tail_need(_tail_hash(normalized[name]).hexdigest() == pin, f"Unsupported ordinary input {name}.")
    output = {name: raw[name] for name in ("LICENSE", "PLANNER-LICENSE.txt")}
    for name, operation in (("js/core.js", transform), ("js/app.js", app_bytes), ("index.html", index_bytes)):
        data = operation(normalized[name])
        _tail_need(type(data) is bytes and 0 < len(data) <= _TAIL_LIMIT
                   and data != normalized[name] and b"\r" not in data, f"Invalid transformation of {name}.")
        output[name] = data
    record = {
        "format": "fast-tail-derivative-1",
        "scope": "five selected ordinary inputs, five- and seven-depth option",
        "source_lf_sha256": _TAIL_PINS,
        "created_sha256": {name: _tail_hash(data).hexdigest() for name, data in output.items()},
    }
    output[_TAIL_MARK] = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return output


def _tail_verify(dest, payload):
    # Check the derivative marker before listing any proposed destination.
    _tail_need(_tail_read(dest / _TAIL_MARK) == payload[_TAIL_MARK], "Wrong derivative receipt.")
    for base in (dest, dest / "js"):
        _tail_folder(base)
        expected = {Path(n).name for n in payload if (dest / n).parent == base}
        if base == dest:
            expected.add("js")
        _tail_need(set(os.listdir(base)) == expected, "Missing or unexpected derivative entries.")
    for name, body in payload.items():
        _tail_need(_tail_read(dest / name) == body, f"Derivative {name} differs.")


def _tail_build(source, dest, raw, payload):
    _tail_folder(dest.parent)
    source_id = _tail_folder(source)
    _tail_need(not any(os.path.samestat(source_id, p.lstat()) for p in dest.parents),
               "Destination lies inside the source tree.")
    _tail_need(not os.path.lexists(dest), "Choose an unused destination.")
    dest.mkdir(mode=0o700)
    root_id = _tail_folder(dest)
    scripts = dest / "js"
    scripts.mkdir(mode=0o700)
    scripts_id = _tail_folder(scripts)

    def write(name):
        _tail_need(os.path.samestat(root_id, _tail_folder(dest))
                   and os.path.samestat(scripts_id, _tail_folder(scripts)), "Destination changed.")
        path, data = dest / name, payload[name]
        with path.open("xb") as stream:
            _tail_need(stream.write(data) == len(data), "Incomplete file.")
            stream.flush()
            os.fsync(stream.fileno())
            _tail_need(os.path.samestat(os.fstat(stream.fileno()), _tail_stat(path, False)),
                       "Output identity changed.")
        _tail_need(_tail_read(path) == data, "Readback failed.")

    support = {name: data for name, data in payload.items() if name != "index.html"}
    for name in support:
        write(name)
    _tail_verify(dest, support)
    _tail_need(_tail_inputs(source) == raw, "Source changed during preparation.")
    write("index.html")
    _tail_verify(dest, payload)


def _tail_main(argv=None):
    cli = argparse.ArgumentParser(allow_abbrev=False, description="Check or prepare a private fast-tail derivative.")
    cli.add_argument("--five-seven", action="store_true", required=True, help="opt in to depth reuse")
    cli.add_argument("--source", required=True, action="append", metavar="ORDINARY")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="derive in memory only")
    mode.add_argument("--output", action="append", metavar="NEW_DIR")
    mode.add_argument("--verify", action="append", metavar="DERIVATIVE")
    args = cli.parse_args(argv)
    try:
        source = _tail_path(args.source)
        if not args.check:
            dest = _tail_path(args.output or args.verify)
            _tail_need(not dest.is_relative_to(source) and not source.is_relative_to(dest),
                       "Source and destination must be separate directory trees.")
        raw = _tail_inputs(source)
        payload = _tail_payload(raw)
        if args.output:
            _tail_build(source, dest, raw, payload)
            action = "Created and verified"
        elif args.verify:
            _tail_verify(dest, payload)
            action = "Verified"
        else:
            action = "Checked in memory"
        _tail_need(_tail_inputs(source) == raw, "Source changed.")
    except _TailRefusal as exc:
        cli.error(str(exc))
    except (OSError, ValueError, TypeError, RuntimeError):
        cli.error("Cannot verify or prepare the selected files. Leave any partial copy unused.")
    print(action, "fast-tail derivative. Receipt SHA-256", _tail_hash(payload[_TAIL_MARK]).hexdigest())


if __name__ == "__main__":
    _tail_main()
