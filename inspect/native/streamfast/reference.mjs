// SPDX-License-Identifier: MIT
// Diagnostic only. The caller authenticates InkCore and the stationary source.
import { createHash } from 'node:crypto'

const pitch = 20

function extent(knots, start, span, pixel, count) {
  if (![knots, start, span, pixel, count].every(Number.isSafeInteger) ||
      knots < 2 || knots > 1048576 || span < 2 || start < 0 || start + span > knots ||
      pixel < 0 || count < 1 || count > 1536 || pixel + count > 1 + pitch * (knots - 1))
    throw new RangeError('invalid parent, supplied knots or target')

  // Every active cell needs BOTH endpoints, then three smoothing neighbors
  // and one derivative neighbor on each side, clipped at real parent edges.
  const first = Math.min(knots - 2, Math.floor(pixel / pitch))
  const last = Math.min(knots - 2, Math.floor((pixel + count - 1) / pitch))
  if (start > Math.max(first - 4, 0) || start + span < Math.min(last + 6, knots))
    throw new RangeError('incomplete four-knot halo')
}

function original(C, xyz, cols, rows) {
  if (typeof C?.Sheet !== 'function') throw new TypeError('expected trusted InkCore')
  const n = cols * rows
  if (!Buffer.isBuffer(xyz) || !(xyz.buffer instanceof ArrayBuffer) || xyz.buffer.resizable ||
      xyz.length > 96 * 1024 * 1024 || xyz.length !== 12 * n)
    throw new RangeError('expected original XYZ buffer of at most 96 MiB')
  const a = new Float32Array(n), b = new Float32Array(n), c = new Float32Array(n)
  for (let i = 0; i < n; ++i) {
    const x = xyz.readFloatLE(i * 12)
    const y = xyz.readFloatLE(i * 12 + 4)
    const z = xyz.readFloatLE(i * 12 + 8)
    const lo = Math.min(x, y, z), hi = Math.max(x, y, z)
    if (!(lo >= -262144 && hi <= 262144 && (lo > 0 || (lo < 0 && hi <= 0))) &&
        !(Number.isNaN(x) && Number.isNaN(y) && Number.isNaN(z)))
      throw new RangeError('unexpected XYZ triplet at supplied knot ' + i)
    a[i] = x
    b[i] = y
    c[i] = z
  }
  // Exercise the supplied extent directly, even when it is the entire parent.
  const sheet = new C.Sheet('reference', a, b, c, cols, rows, pitch)
  sheet.sign = 1
  const planes = [...sheet.P, ...sheet.N]
  if (sheet.w !== cols || sheet.h !== rows || sheet.step !== pitch || sheet.sign !== 1 ||
      sheet.P.length !== 3 || sheet.N.length !== 3 ||
      !planes.every(p => p instanceof Float32Array && p.length === n))
    throw new TypeError('bad Sheet geometry planes')
  return planes
}

/** Hash [height,width,6] LE binary32 and [height,width] 0/1 geometric validity.
 *  geometry counts valid rays, including rays that may never intersect CT.
 */
export function reference(C, {w, h, left, top, cropW, cropH, x, y, width, height, xyz,
                              step = 20, sign = 1}) {
  if (step !== pitch || sign !== 1) throw new RangeError('expected step 20 and sign +1')
  extent(w, left, cropW, x, width)
  extent(h, top, cropH, y, height)
  const components = original(C, xyz, cropW, cropH)
  const rays = createHash('sha256'), validity = createHash('sha256')
  const strip = Buffer.alloc(24 * width), flags = Buffer.alloc(width)
  let geometry = 0
  for (let row = y; row < y + height; ++row) {
    strip.fill(0)
    flags.fill(0)
    const v = row / pitch
    const r = Math.min(h - 2, Math.floor(v))
    const dy = v - r
    for (let pixel = x; pixel < x + width; ++pixel) {
      // Divide the absolute parent pixel first. Rebasing before division can
      // change rounding, even with an exactly integral knot offset.
      const u = pixel / pitch
      const c = Math.min(w - 2, Math.floor(u))
      const dx = u - c
      const northwest = (r - top) * cropW + (c - left)
      const southwest = northwest + cropW
      const site = pixel - x
      for (let k = 0; k < 6; ++k) {
        const f = components[k]
        // Four products summed in raster order. A NaN at zero weight still
        // invalidates X. Starting the sum at +0 could erase a signed zero.
        const value = f[northwest] * ((1 - dx) * (1 - dy)) +
                      f[northwest + 1] * (dx * (1 - dy)) +
                      f[southwest] * ((1 - dx) * dy) +
                      f[southwest + 1] * (dx * dy)
        if (k === 0 && Number.isNaN(value)) break
        if (!Number.isFinite(value) || Math.abs(value) > 2 ** 30)
          throw new RangeError('invalid active ray')
        strip.writeFloatLE(value, 24 * site + 4 * k)
        if (k === 5) {
          flags[site] = 1
          ++geometry
        }
      }
    }
    rays.update(strip)
    validity.update(flags)
  }
  return {raysSha256: rays.digest('hex'), validSha256: validity.digest('hex'), geometry}
}
