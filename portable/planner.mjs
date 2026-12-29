// SPDX-License-Identifier: MIT
// Chunk requests for trilinear sampling along translated, oriented rays.
// No renderer, I/O, cache, coordinate conversion, or mask mutation.
const LIMIT = 1073741824
const WIDTH = 4096
const PLANE = WIDTH * WIDTH
const FULL = [262144, 262144, 262144]

/**
 * @param {object} input
 * @param {Float32Array} input.pt Row-major [x,y,z,nx,ny,nz] records.
 * @param {Uint8Array} input.mask A nonzero byte selects that ray.
 * @param {number} [input.S=256] Square tile side.
 * @param {number} [input.D=17] Samples along each selected normal.
 * @param {number} [input.shift=0] Translation in depth steps.
 * @param {number[]} [input.shape] Voxel counts [Z,Y,X], 1..262144.
 * @returns {{keys: Map<number, number[]>, invalid: number}}
 *   Exact positive-support chunks [z,y,x]. Active nonfinite rays are
 *   skipped and counted. Treat invalid > 0 as an explicit review event.
 */
export function planChunks({ pt, mask, S = 256, D = 17, shift = 0, shape = FULL }) {
  if (!Number.isSafeInteger(S) || S < 1 || !Number.isSafeInteger(S * S * 6) ||
      !Number.isInteger(D) || D < 1 || D > 4096 ||
      !Number.isFinite(shift) || Math.abs(shift) > LIMIT)
    throw new RangeError('Invalid dimensions or depth translation')
  if (!(pt instanceof Float32Array) || !(mask instanceof Uint8Array) ||
      mask.length !== S * S || pt.length !== mask.length * 6)
    throw new TypeError('Expected six float32 values and one mask byte per ray')
  if (!shape || shape.length !== 3) throw new TypeError('Expected a ZYX shape')
  for (let k = 0; k < 3; ++k)
    if (!Number.isInteger(shape[k]) || shape[k] < 1 || shape[k] > 262144)
      throw new RangeError('Out-of-range voxel count')
  const sx = shape[2], sy = shape[1], sz = shape[0]
  const half = (D - 1) * 0.5, first = -half + shift, last = half + shift
  let invalid = 0
  const keys = new Map()

  function add(x, y, z) {
    const id = x + WIDTH * y + PLANE * z
    if (!keys.has(id)) keys.set(id, [z, y, x])
  }

  // Check a bounded candidate box without inserting any approximations.
  function known(x0, y0, z0, x1, y1, z1) {
    for (let z = z0; z <= z1; ++z)
      for (let y = y0; y <= y1; ++y) {
        const base = z * PLANE + y * WIDTH
        for (let x = x0; x <= x1; ++x)
          if (!keys.has(base + x)) return false
      }
    return true
  }

  // Clipped rays and unproved boxes. Evaluate exact sample positions,
  // collapsing within-chunk neighbors and skipping already covered runs.
  function resolve(x, y, z, a, b, c) {
    let lx = 1, hx = 0, ly = 1, hy = 0, lz = 1, hz = 0
    for (let d = 0; d < D; ++d) {
      const t = (d - half) + shift
      const u = x + t * a, v = y + t * b, w = z + t * c
      if (u >= lx && u <= hx && v >= ly && v <= hy && w >= lz && w <= hz) continue
      if (u <= -1 || u >= sx || v <= -1 || v >= sy || w <= -1 || w >= sz) continue
      // With -1 < u < sx, truncation clips the partial lower voxel to 0.
      const i = u >>> 6, j = v >>> 6, k = w >>> 6
      const I = Math.min(sx - 1, Math.ceil(u)) >>> 6
      const J = Math.min(sy - 1, Math.ceil(v)) >>> 6
      const K = Math.min(sz - 1, Math.ceil(w)) >>> 6
      for (let r = k; r <= K; ++r)
        for (let q = j; q <= J; ++q)
          for (let p = i; p <= I; ++p) add(p, q, r)
      lx = i * 64; hx = I * 64 + 63
      ly = j * 64; hy = J * 64 + 63
      lz = k * 64; hz = K * 64 + 63
    }
  }

  // Only memoize rectangles whose EVERY chunk has an actual witness.
  let left = 1, right = 0, top = 1, bottom = 0, low = 1, high = 0
  for (let pixel = 0; pixel < mask.length; ++pixel) {
    if (!mask[pixel]) continue
    const p = 6 * pixel
    const x = pt[p], y = pt[p + 1], z = pt[p + 2]
    const a = pt[p + 3], b = pt[p + 4], c = pt[p + 5]
    const bound = Math.max(Math.abs(x), Math.abs(y), Math.abs(z),
                           Math.abs(a), Math.abs(b), Math.abs(c))
    if (!(bound <= LIMIT)) {
      if (!Number.isFinite(bound)) { ++invalid; continue }
      throw new RangeError('Ray outside numerical contract')
    }
    // Each coordinate is monotone in d, even for reversed normals and ties.
    const ax = x + first * a, bx = x + last * a
    const ay = y + first * b, by = y + last * b
    const az = z + first * c, bz = z + last * c
    const x0 = Math.min(ax, bx), x1 = Math.max(ax, bx)
    const y0 = Math.min(ay, by), y1 = Math.max(ay, by)
    const z0 = Math.min(az, bz), z1 = Math.max(az, bz)
    if (x0 >= left && x1 <= right && y0 >= top && y1 <= bottom &&
        z0 >= low && z1 <= high) continue

    if (x0 <= -1 || x1 >= sx || y0 <= -1 || y1 >= sy || z0 <= -1 || z1 >= sz) {
      if (x1 > -1 && x0 < sx && y1 > -1 && y0 < sy && z1 > -1 && z0 < sz)
        resolve(x, y, z, a, b, c)
      continue
    }
    const i = x0 >>> 6, j = y0 >>> 6, k = z0 >>> 6
    const I = Math.min(sx - 1, Math.ceil(x1)) >>> 6
    const J = Math.min(sy - 1, Math.ceil(y1)) >>> 6
    const K = Math.min(sz - 1, Math.ceil(z1)) >>> 6
    const span = (I - i) + (J - j) + (K - k)
    if (span <= 1) {
      // At most one adjacent-axis transition. Both extremes have support.
      add(i, j, k)
      if (span) add(I, J, K)
    } else if (span > 3 || !known(i, j, k, I, J, K)) {
      resolve(x, y, z, a, b, c)
      continue
    }
    left = i * 64; right = I * 64 + 63
    top = j * 64; bottom = J * 64 + 63
    low = k * 64; high = K * 64 + 63
  }
  return { keys, invalid }
}
