// SPDX-License-Identifier: MIT
// Trusted, stationary local inputs. A declaration of fill is a caller assertion.
import {basename, dirname, join} from 'node:path'
import {hash} from 'node:crypto'
import {stamp, read} from './io.mjs'

const BYTES = 64 ** 3
const ROW = /^(0|[1-9][0-9]{0,3}) (0|[1-9][0-9]{0,3}) (0|[1-9][0-9]{0,3}) (-|[a-zA-Z0-9][a-zA-Z0-9._-]{0,119})$/
const DEVICE = /^(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)/i

function check(ok, reason) {
  if (!ok) throw new Error(reason)
}

// Do not forward filesystem error messages containing private paths.
function access(operation, ...args) {
  try { return operation(...args) }
  catch { throw new Error('cube source unavailable, invalid or changed') }
}

// X varies fastest. Only bytes beyond the physical extent must be zero.
function padding(data, nz, ny, nx) {
  if (nz === 64 && ny === 64 && nx === 64) return
  for (let z = 0; z < 64; ++z) {
    for (let y = 0; y < 64; ++y) {
      const base = (64*z + y)*64
      const first = z < nz && y < ny ? nx : 0
      for (let x = first; x < 64; ++x)
        check(data[base+x] === 0, 'nonzero cube padding')
    }
  }
}

export function openCubes(list, shape, keys) {
  check(Array.isArray(shape) && shape.length === 3, 'expected [Z,Y,X]')
  const [Z,Y,X] = shape
  check([Z,Y,X].every(n => Number.isInteger(n) && n >= 1 && n <= 262144), 'invalid volume shape')
  check(Array.isArray(keys) && keys.length <= 65536, 'invalid cube plan')
  function id(z, y, x) {
    check(Number.isInteger(z) && z >= 0 && z*64 < Z &&
          Number.isInteger(y) && y >= 0 && y*64 < Y &&
          Number.isInteger(x) && x >= 0 && x*64 < X, 'invalid cube address')
    return (z*4096 + y)*4096 + x
  }

  const entries = new Map()
  let prior = -1
  for (const key of keys) {
    check(Array.isArray(key) && key.length === 3, 'expected [bz,by,bx]')
    const k = id(key[0], key[1], key[2])
    check(k > prior, 'expected unique sorted plan')
    entries.set(k, null)
    prior = k
  }

  // At most 3 four-digit indices, 3 spaces, 120 basename bytes and CRLF.
  const cap = Math.max(2, 137*keys.length)
  const original = access(stamp, list, cap)
  const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(access(read, list, cap, original))
  if (!keys.length) check(text === '\n' || text === '\r\n', 'expected a single empty line')
  const lines = keys.length ? text.split(/\r?\n/, keys.length + 2) : []
  if (lines.at(-1) === '') lines.pop()
  check(lines.length === keys.length, 'cube list must cover the exact plan')
  const base = dirname(list)
  const names = new Set([basename(list).toLowerCase()])
  const versions = new Set([original])
  for (const line of lines) {
    const row = ROW.exec(line)
    check(row, 'invalid cube list row')
    const k = id(+row[1], +row[2], +row[3])
    check(entries.get(k) === null, 'duplicate or unplanned cube')
    const name = row[4]
    if (name === '-') {
      entries.set(k, {name:null, seen:false})
      continue
    }
    const folded = name.toLowerCase()
    check(!name.endsWith('.') && !DEVICE.test(name) && !names.has(folded), 'invalid or repeated cube name')
    names.add(folded)
    const version = access(stamp, join(base, name), BYTES, true)
    check(!versions.has(version), 'aliased cube source')
    versions.add(version)
    entries.set(k, {name, version, seen:false, digest:null})
  }

  // Only the caller caches payloads. A failed read permanently closes this source.
  let open = true
  function chunk(z, y, x) {
    check(open, 'closed cube source')
    open = false
    const entry = entries.get(id(z,y,x))
    check(entry, 'unplanned cube request')
    let data = null
    if (entry.name !== null) {
      data = access(read, join(base, entry.name), BYTES, entry.version)
      check(data.length === BYTES, 'wrong cube size')
      padding(data, Math.min(64,Z-z*64), Math.min(64,Y-y*64), Math.min(64,X-x*64))
      const digest = hash('sha256', data, 'hex')
      check(!entry.seen || digest === entry.digest, 'cube changed on reread')
      entry.digest = digest
    }
    entry.seen = true
    open = true
    return data
  }

  function confirm() {
    check(open, 'closed cube source')
    open = false
    for (const entry of entries.values()) {
      check(entry.seen, 'planned cube not consumed')
      if (entry.name !== null)
        check(access(stamp, join(base, entry.name), BYTES, true) === entry.version, 'cube changed')
    }
    check(access(stamp, list, cap) === original, 'cube list changed')
  }
  return Object.freeze({chunk, confirm})
}
