// SPDX-License-Identifier: MIT
// Trusted stationary local inputs. No reader or mesh is bundled here.
import {createHash} from 'node:crypto'
import {lstatSync, opendirSync, realpathSync} from 'node:fs'
import {join} from 'node:path'
import {compileFunction} from 'node:vm'
import {openTifxyz} from '../geometry/tifxyz.mjs'
import {region, project} from '../registration/rays.mjs'
import {stamp, read} from './io.mjs'

const coreSha256 = 'b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af'
const coreLimit = 4 * 1024 * 1024
const hash = bytes => createHash('sha256').update(bytes).digest('hex')

function loadCore(file, expected) {
  const source = read(file, coreLimit, expected)
  if (hash(source) !== coreSha256) throw Error('Expected the prepared exact reader')
  const host = Object.create(null)
  // Bind the pinned reader in this realm. The shadow parameters are not a sandbox.
  compileFunction(new TextDecoder('utf-8', {fatal:true}).decode(source),
    ['window', 'fetch', 'navigator'])(host)
  return host.InkCore
}

// Recheck membership even on a filesystem with coarse directory timestamps.
function snapshot(root) {
  const d = lstatSync(root, {bigint:true})
  if (!d.isDirectory() || realpathSync.native(root) !== root)
    throw Error('Expected a stationary mesh directory')
  const files = ['meta.json', 'x.tif', 'y.tif', 'z.tif']
  const missing = new Set(files)
  const dir = opendirSync(root, {bufferSize:5})
  try {
    for (let entry; (entry = dir.readSync()) !== null;)
      if (!entry.isFile() || !missing.delete(entry.name)) throw Error('Unexpected mesh member')
    if (missing.size) throw Error('Incomplete mesh directory')
  } finally {
    dir.closeSync()
  }
  return [d.dev, d.ino, d.mtimeNs, d.ctimeNs,
    ...files.map(name => stamp(join(root, name), Number.MAX_SAFE_INTEGER))]
}

function projectMesh(C, source, {x, y, width, height}) {
  const {w, h, W, H, step} = source
  if (![x, y].every(Number.isSafeInteger) || x < 0 || y < 0 || x > W-width || y > H-height)
    throw RangeError('Target outside parent')
  const target = Object.freeze({x, y, width, height})
  const spec = Object.freeze({w, h, W, H, step, sign:1})
  // Bound each halo-inclusive rectangle to 1,048,576 knots. The final
  // arrays hold each target site once, even where adjacent halos overlap.
  const rows = step === 1 ? 384 : step === 2 ? 1536 : 2048
  const sites = width * height
  let pt, valid, count = 0, offset = 0
  if (height > rows) {
    pt = new Float32Array(6 * sites)
    valid = new Uint8Array(sites)
  }
  const digest = createHash('sha256')
  for (let dy = 0; dy < height; dy += rows) {
    const size = Math.min(rows, height-dy)
    const box = region(spec, {x, y:y+dy, width, height:size})
    const xyz = source.readKnotRectangle(box.left, box.top, box.cropW, box.cropH)
    digest.update(xyz) // Include repeated halo bytes in top-to-bottom strip order.
    const part = project(C, {spec:box, xyz})
    const n = width * size
    if (part.pt.length !== 6*n || part.valid.length !== n ||
        !Number.isSafeInteger(part.count) || part.count < 0 || part.count > n)
      throw Error('Inconsistent projection strip')
    if (height > rows) {
      pt.set(part.pt, 6*offset)
      valid.set(part.valid, offset)
    } else {
      pt = part.pt
      valid = part.valid
    }
    count += part.count
    offset += n
  }
  if (offset !== sites || count > sites) throw Error('Inconsistent projection extent')
  return {rays:{pt, valid, count, target, spec}, knotSha256:digest.digest('hex')}
}

/** Call confirm() again after sampling and before committing the result. */
export function register(coreFile, mesh, shape, target) {
  const bounded = limit => n => Number.isSafeInteger(n) && n >= 1 && n <= limit
  if (!Array.isArray(shape) || shape.length !== 3 || !Array.from(shape).every(bounded(262144)) ||
      ![target.width, target.height].every(bounded(2048))) throw RangeError('Invalid deck extent')
  const coreStamp = stamp(coreFile, coreLimit)
  const C = loadCore(coreFile, coreStamp)
  const source = openTifxyz(mesh)
  let initial, result
  try {
    initial = snapshot(mesh)
    result = projectMesh(C, source, target)
  } finally {
    source.close()
  }
  function confirm() {
    const current = snapshot(mesh)
    if (stamp(coreFile, coreLimit) !== coreStamp || initial.some((v, i) => current[i] !== v))
      throw Error('Registration source changed')
    return true
  }
  const {rays, knotSha256} = result
  const identity = Object.freeze({coreSha256, knotSha256})
  confirm()
  return {rays, confirm, identity}
}
