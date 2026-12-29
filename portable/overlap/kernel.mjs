// SPDX-License-Identifier: MIT
// Input geometry and block bodies have already passed admission.
// Each quadrant starts with zero raw planes and support words. Append
// [0,17), then fresh pairs through plane 24, without revisiting a prefix.
const area = 128 * 128

function fits(a, b, limit) {
  // The affine sample coordinates are monotone even with rounded
  // multiply and add. Require BOTH neighbors of each endpoint in one
  // physical block. Large coordinates are rejected before integer use.
  const lo = Math.min(a, b), hi = Math.max(a, b)
  return lo >= 0 && hi < limit - 1 && hi < (lo & -64) + 63
}

// Valid only for a full interpolation neighborhood in this one cube.
function inside(data, x, y, z) {
  const i = x | 0, j = y | 0, k = z | 0
  const base = (i & 63) + ((j & 63) << 6) + ((k & 63) << 12)
  const a = x - i, b = y - j, c = z - k
  const left = 1 - a, top = 1 - b
  const r0 = left * data[base] + a * data[base + 1]
  const r1 = left * data[base + 64] + a * data[base + 65]
  const r2 = left * data[base + 4096] + a * data[base + 4097]
  const r3 = left * data[base + 4160] + a * data[base + 4161]
  const near = top * r0 + b * r1
  const far = top * r2 + b * r3
  return Math.round((1 - c) * near + c * far)
}

export function extend(pt, valid, shape, cells, raw, bits, begin, end) {
  const depth = shape[0], height = shape[1], width = shape[2]
  const first = begin - 12, last = end - 13
  // Scope even the one-entry cache to this attempt. Only null is known
  // empty. The complete block address needs 36 bits, so use Number math.
  let previous = -1, body = null
  function block(x, y, z) {
    const key = (z >>> 6) * 16777216 + (y >>> 6) * 4096 + (x >>> 6)
    if (key !== previous) {
      body = cells.get(key)
      if (body === undefined) throw Error('missing current-window donor')
      previous = key
    }
    return body
  }

  function voxel(i, j, k) {
    if (i < 0 || j < 0 || k < 0 || i >= width || j >= height || k >= depth) return 0
    const data = block(i, j, k)
    return data === null ? 0 : data[(i & 63) + 64 * (j & 63) + 4096 * (k & 63)]
  }

  // On an integer face, skip the zero-weight upper donor entirely.
  function line(i, j, k, a) {
    const v = voxel(i, j, k)
    return a === 0 ? v : (1 - a) * v + a * voxel(i + 1, j, k)
  }

  function layer(i, j, k, a, b) {
    const v = line(i, j, k, a)
    return b === 0 ? v : (1 - b) * v + b * line(i, j + 1, k, a)
  }

  function point(x, y, z) {
    if (x <= -1 || x >= width || y <= -1 || y >= height || z <= -1 || z >= depth) return 0
    const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z)
    // A ray can cross a seam while most of its samples stay interior.
    // Incrementing a voxel toggles bit 6 precisely on a block transition.
    const flips = (i ^ (i + 1)) | (j ^ (j + 1)) | (k ^ (k + 1))
    if (!(flips & 64) && i >= 0 && j >= 0 && k >= 0 &&
        i + 1 < width && j + 1 < height && k + 1 < depth) {
      const data = block(i, j, k)
      return data === null ? 0 : inside(data, x, y, z)
    }
    const a = x - i, b = y - j, c = z - k
    const v = layer(i, j, k, a, b)
    return Math.round(c === 0 ? v : (1 - c) * v + c * layer(i, j, k + 1, a, b))
  }

  for (let p = 0, r = 0; p < area; ++p, r += 6) {
    if (!valid[p]) continue
    const x = pt[r], y = pt[r + 1], z = pt[r + 2]
    const a = pt[r + 3], b = pt[r + 4], c = pt[r + 5]
    const x0 = x + first * a, y0 = y + first * b, z0 = z + first * c
    const x1 = x + last * a, y1 = y + last * b, z1 = z + last * c
    let word = bits[p]
    if (fits(x0, x1, width) && fits(y0, y1, height) && fits(z0, z1, depth)) {
      const data = block(x0, y0, z0)
      if (data === null) continue
      // Reuse both endpoints. For a two-plane suffix this is the whole run.
      const low = inside(data, x0, y0, z0)
      const high = inside(data, x1, y1, z1)
      raw[begin * area + p] = low
      raw[(end - 1) * area + p] = high
      word |= ((low !== 0) << begin) | ((high !== 0) << (end - 1))
      for (let d = begin + 1; d < end - 1; ++d) {
        const t = d - 12
        const v = inside(data, x + t * a, y + t * b, z + t * c)
        raw[d * area + p] = v
        word |= (v !== 0) << d
      }
    } else {
      for (let d = begin; d < end; ++d) {
        const t = d - 12
        const v = point(x + t * a, y + t * b, z + t * c)
        raw[d * area + p] = v
        word |= (v !== 0) << d
      }
    }
    bits[p] = word
  }
}
