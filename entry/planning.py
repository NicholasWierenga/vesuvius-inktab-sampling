# SPDX-License-Identifier: MIT
"""Generate a desktop donor request and a separately decoded full-source SK20.

The caller authenticates the installation, node, and ordinary job before use.
Keep its stationary-input checks through final acceptance. No donor source or
prior plan is passed to either child. Neither child is a completion authority.
"""
from hashlib import sha256
import subprocess


# Fixed ES module on stdin. Relative imports start at the verified inspect root.
# User paths and bounds arrive only as positional arguments. Reuse the public
# desktop serializer, including its SHA over the projected rays and valid mask.
_REGIONAL = rb"""
import {hash} from 'node:crypto'
import {endianness} from 'node:os'
import {compileFunction} from 'node:vm'
import {crc32} from 'node:zlib'
import {publish, read} from './desktop/io.mjs'
import {register} from './desktop/registration.mjs'
import {dimensions, serialize} from './desktop/request.mjs'
import {plan} from './desktop/sample.mjs'
import {openTifxyz} from './geometry/tifxyz.mjs'
import {region} from './registration/rays.mjs'
import {pack} from './native/streamfast/pack.mjs'

const need = ok => { if (!ok) throw Error('projection') }
const sha = bytes => hash('sha256', bytes, 'hex')
try {
  need(process.versions.node === '26.13.1' && process.platform === 'linux' &&
    endianness() === 'LE' && process.permission &&
    ['net','addons','child','worker'].every(k => !process.permission.has(k)))
  const [core,mesh,output,pin,...box] = process.argv.slice(2)
  need(box.length === 7 && box.every(v => /^(0|[1-9][0-9]{0,7})$/.test(v)))
  const [Z,Y,X,x,y,width,height] = box.map(Number)
  const {shape,target} = dimensions([Z,Y,X], {x,y,width,height})
  need(width <= 1536 && height <= 1536)
  const {rays,identity,confirm} = register(core,mesh,shape,target)
  const context = {shape,target,rays}
  const p = plan(context)
  need(p.keys.length <= 6144 && rays.spec.step === 20)
  const request = serialize(context,identity,p)

  // Reopen only the exact step-20 halo used by register(). Bind the candidate
  // packed grid to those same bytes before comparing with the full TIFF pack.
  const source = openTifxyz(mesh)
  let grid
  try {
    const {w,h,step} = source
    need(w === rays.spec.w && h === rays.spec.h && step === 20 && 12*w*h <= 96*1024*1024)
    const {left,top,cropW,cropH} = region({...source,sign:1},target)
    const xyz = source.readKnotRectangle(left,top,cropW,cropH)
    need(sha(xyz) === identity.knotSha256)
    const src = read(core,45632), host = Object.create(null)
    need(src.length === 45632 && sha(src) === pin && pin === identity.coreSha256)
    compileFunction(new TextDecoder('utf8',{fatal:true}).decode(src),
      ['window','fetch','navigator'])(host)
    grid = pack(host.InkCore, {w,h,step,sign:1,...target,left,top,cropW,cropH,xyz})
  } finally { source.close() }
  const report = {requestSha256:sha(request), gridSha256:sha(grid),
    validityCrc32:crc32(rays.valid), plan:{ok:true,mode:'plan',keys:p.keys.length,
      sites:p.sites,geometry:p.geometry,bytes:request.length}}
  publish(output,'request.json',request,() => { confirm() })
  process.stdout.write(JSON.stringify(report)+'\n')
} catch {
  process.stderr.write('Local geometry refused.\n')
  process.exitCode = 2
}
"""


def grid_size(w, h, x, y, width, height):
    """Bytes for the two bounding knots of every touched cell, including edges."""
    if not (all(type(v) is int for v in (w, h, x, y, width, height))
            and 2 <= w <= 1048576 and 2 <= h <= 1048576 and 12*w*h <= 96 << 20):
        raise ValueError("invalid knot dimensions")

    def count(n, start, size):
        if not (1 <= size <= 1536 and 0 <= start <= 1 + 20*(n-1) - size):
            raise ValueError("invalid parent rectangle")
        first = min(start // 20, n - 2)
        last = min((start + size - 1) // 20, n - 2)
        return last - first + 2

    return 64 + 24 * count(w, x, width) * count(h, y, height)


def _run(node, core, mesh, code, folder, *args, module=None):
    from contract import parse, require

    cmd = [node, "--max-old-space-size=2048", "--permission", "--no-addons",
           *(f"--allow-fs-read={p}" for p in (code, core, mesh, folder)),
           f"--allow-fs-write={folder}", *map(str, args)]
    child = subprocess.run(cmd, cwd=code, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
                           input=module, stdin=None if module else subprocess.DEVNULL,
                           capture_output=True, timeout=240)
    raw = child.stdout
    require(child.returncode == 0 and not child.stderr and 0 < len(raw) <= 65536
            and raw.endswith(b"\n") and raw.count(b"\n") == 1 and b"\r" not in raw)
    return parse(raw)


def _state(folder):
    from contract import require, stamp

    req = folder / "request"
    require(folder.resolve(strict=True) == folder and req.resolve(strict=True) == req
            and {p.name for p in folder.iterdir()} == {"request", "mesh-request.json", "grid.sk20"}
            and [p.name for p in req.iterdir()] == ["request.json"])
    return tuple(stamp(p) for p in
                 (req / "request.json", folder / "mesh-request.json", folder / "grid.sk20"))


def recheck(out, result):
    """Rebind the three planning artifacts on disk without repeating the plan."""
    from contract import digest, encode, read, require
    from request import MAX_BYTES, parse

    folder = out / "plan"
    require(_state(folder) == result["stamps"])
    raw = read(folder / "request" / "request.json", MAX_BYTES)
    q = parse(raw, result["requestSha256"])
    require(encode(q) == encode(result["request"])
            and digest(folder / "mesh-request.json", 16384)
            == result["meshRequestSha256"] == result["pack"]["requestSha256"]
            and digest(folder / "grid.sk20", 64 + 24*79**2)
            == result["gridSha256"] == result["pack"]["sha256"]
            and _state(folder) == result["stamps"])


def prepare(node, core, doc, out, kit):
    """Create OUT/plan once. KIT is the unchanged, authenticated inspect/ root."""
    from contract import (CORE, LEAVES, encode, path, pin, read, registration,
                          require, stamp, write_new)
    from native_check import _grid
    from request import MAX_BYTES, parse

    mesh, group = registration(doc)
    require(doc["mode"] == "direct" and all(path(str(p)) == p for p in (node, core, out, kit))
            and not any(out.is_relative_to(p) for p in (kit, mesh, group)))
    bounds = doc["target"]
    box = (*doc["shape"], *(bounds[k] for k in ("x", "y", "width", "height")))
    files = (core, *(mesh / name for name in LEAVES))
    before = tuple(map(stamp, files))
    total = sum(s[2] for s in before[1:])
    require(before[0][2] == 45632 and before[1][2] <= 65536 and total <= 96 << 20)

    folder = out / "plan"
    folder.mkdir(mode=0o700)
    request = folder / "request"
    info = _run(node, core, mesh, kit, folder, "--input-type=module", "-",
                core, mesh, request, CORE, *box, module=_REGIONAL)
    raw = read(request / "request.json", MAX_BYTES)
    q = parse(raw, info["requestSha256"])
    w, h = q["parent"]["w"], q["parent"]["h"]
    size = grid_size(w, h, **bounds)
    require(q["shape"] == doc["shape"] and q["target"] == bounds
            and q["parent"]["step"] == 20 and len(q["keys"]) <= 6144
            and pin(info["gridSha256"]))
    planned = dict(ok=True, mode="plan", keys=len(q["keys"]), sites=box[-2]*box[-1],
                   geometry=q["geometry"], bytes=len(raw))
    instruction = folder / "mesh-request.json"
    native = dict(kind="mesh", w=w, h=h, step=20, sign=1, **bounds, sha256=doc["meshSha256"])
    signature = write_new(instruction, encode(native))

    js = kit / "native" / "streamfast"
    grid = folder / "grid.sk20"
    full = _run(node, core, mesh, js, folder, js / "make.mjs", "pack", core,
                instruction, signature, mesh, grid)
    data = read(grid, size)
    active, validity = _grid(data, w, h, **bounds)
    grid_sha = sha256(data).hexdigest()
    expected = dict(plan=planned, gridSha256=grid_sha, requestSha256=sha256(raw).hexdigest(),
                    validityCrc32=validity)
    require(len(data) == size and active == q["geometry"] and encode(info) == encode(expected))
    clocks = {k: full[k] for k in ("registrationAndCoreNs", "readAndDecodeNs",
                                   "sheetAndPackNs", "hashWriteCloseNs")}
    require(all(type(v) is int and v >= 0 for v in clocks.values()) and sum(clocks.values()) < 2**53)
    packed = dict(mode="pack", format="SK20", fullSource=True, step=20, sign=1, **bounds,
                  sourceBytes=total, xyzBytes=12*w*h, bytes=size, sha256=grid_sha,
                  requestSha256=signature, **clocks, totalNs=sum(clocks.values()))
    require(encode(full) == encode(packed) and before == tuple(map(stamp, files)))
    result = dict(**expected, request=q, meshRequestSha256=signature, pack=packed,
                  stamps=_state(folder))
    recheck(out, result)
    return result
