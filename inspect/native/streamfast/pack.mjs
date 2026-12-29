// SPDX-License-Identifier: MIT
// SK20 stores processed knots for one parent-pixel rectangle. The caller
// authenticates the reader, registration, source bytes, pitch and orientation.
import {Buffer} from 'node:buffer'

function axis(n, origin, size, start, count) {
  if (![n, origin, size, start, count].every(Number.isSafeInteger) ||
      n < 2 || n > 1048576 || 1 + 20 * (n - 1) > 2147483647 || size < 1 || size > 1536 ||
      origin < 0 || origin > 1 + 20 * (n - 1) - size ||
      start < 0 || count < 2 || start > n - count)
    throw RangeError('parent, target or knot rectangle')

  // At the final parent pixel the lower cell index is n-2, fraction 1.
  // All four corners participate even where a coefficient is exactly zero.
  const first = Math.min(n - 2, Math.floor(origin / 20))
  const end = Math.min(n, Math.floor((origin + size - 1) / 20) + 2)
  const lo = Math.max(0, first - 4)
  const hi = Math.min(n, end + 4)
  if (start > lo || start + count < hi) throw RangeError('incomplete normal halo')
  return {first, length: end - first, lo, hi, span: hi - lo}
}

// xyz is a stationary little-endian byte view of row-major float32 triples.
// w,h and the source rectangle are knots. The target uses absolute pixels.
export function pack(C, {w, h, left, top, cropW, cropH, x, y, width, height,
                         xyz, step = 20, sign = 1}) {
  if (typeof C?.Sheet !== 'function' || step !== 20 || sign !== 1)
    throw TypeError('expected prepared Sheet, step 20 and sign +1')
  const u = axis(w, x, width, left, cropW)
  const v = axis(h, y, height, top, cropH)
  if (cropW * cropH > 8388608 || !(xyz instanceof Uint8Array) ||
      !(xyz.buffer instanceof ArrayBuffer) || xyz.buffer.resizable ||
      xyz.byteLength !== 12 * cropW * cropH)
    throw TypeError('expected stationary interleaved XYZ bytes within 96 MiB')

  const source = new DataView(xyz.buffer, xyz.byteOffset, xyz.byteLength)
  const cells = u.span * v.span
  const X = new Float32Array(cells), Y = new Float32Array(cells), Z = new Float32Array(cells)
  const active = new Uint8Array(cells)
  // Inspect the entire supplied rectangle. Limit Sheet allocation to the
  // clipped smoothing and derivative neighborhood, at most 87 x 87 knots.
  let offset = 0
  for (let r = top; r < top + cropH; ++r) {
    for (let c = left; c < left + cropW; ++c, offset += 12) {
      const a = source.getFloat32(offset, true)
      const b = source.getFloat32(offset + 4, true)
      const d = source.getFloat32(offset + 8, true)
      const live = a > 0 && b > 0 && d > 0
      const sentinel = a <= 0 && b <= 0 && d <= 0 && (a < 0 || b < 0 || d < 0)
      const missing = Number.isNaN(a) && Number.isNaN(b) && Number.isNaN(d)
      if (!missing && (!(live || sentinel) ||
          Math.max(Math.abs(a), Math.abs(b), Math.abs(d)) > 262144))
        throw RangeError('ambiguous or out-of-range XYZ knot')
      if (r < v.lo || r >= v.hi || c < u.lo || c >= u.hi) continue
      const k = (r - v.lo) * u.span + c - u.lo
      X[k] = a
      Y[k] = b
      Z[k] = d
      active[k] = +live
    }
  }

  const sheet = new C.Sheet('SK20', X, Y, Z, u.span, v.span, 20)
  sheet.sign = 1
  if (sheet.w !== u.span || sheet.h !== v.span || sheet.step !== 20 ||
      sheet.sign !== 1 || !Array.isArray(sheet.P) || !Array.isArray(sheet.N) ||
      sheet.P.length !== 3 || sheet.N.length !== 3)
    throw TypeError('unexpected Sheet layout')
  const planes = [...sheet.P, ...sheet.N]
  const words = planes.map(p => {
    if (!(p instanceof Float32Array) || p.length !== cells)
      throw TypeError('unexpected Sheet plane')
    return new Uint32Array(p.buffer, p.byteOffset, cells)
  })

  const bytes = 24 * u.length * v.length
  const packed = Buffer.alloc(64 + bytes)
  packed.write('SK20', 0, 'ascii')
  const fields = [1, 20, 1, w, h, x, y, width, height,
                  u.first, v.first, u.length, v.length, bytes, 0]
  fields.forEach((value, i) => packed.writeUInt32LE(value, 4 + 4 * i))
  let dst = 64
  for (let j = 0; j < v.length; ++j) {
    const row = (v.first - v.lo + j) * u.span
    for (let i = 0; i < u.length; ++i) {
      const k = row + u.first - u.lo + i
      const pos = 12 * ((v.first + j - top) * cropW + u.first + i - left)
      for (let f = 0; f < 6; ++f) {
        const value = planes[f][k]
        if (f < 3) {
          if (active[k] ? value !== source.getFloat32(pos + 4 * f, true) : !Number.isNaN(value))
            throw Error('Sheet position or hole disagrees with source')
        } else if (!(Math.abs(value) <= 1 || (!active[k] && Number.isNaN(value)))) {
          throw Error('invalid Sheet normal')
        }
        // Transfer the processed word directly, including signed zeros.
        packed.writeUInt32LE(words[f][k], dst)
        dst += 4
      }
    }
  }
  return packed
}
