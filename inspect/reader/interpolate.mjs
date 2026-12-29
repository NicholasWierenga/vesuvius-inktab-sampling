// Independent CT-only control. All six ray components have already passed
// through Float32 storage, including the chosen sign of the three normals.

// Endpoints bound the complete ray. Equality at the final voxel center is
// safe because a zero interpolation fraction never reads its upper neighbor.
function fits(center, radius, extent) {
  const lo = center - radius, hi = center + radius
  return lo >= 0 && hi <= extent - 1 && hi <= (lo | 63)
}

function row(bytes, p, fx) {
  return fx ? (1 - fx) * bytes[p] + fx * bytes[p + 1] : bytes[p]
}

function plane(bytes, p, fx, fy) {
  const first = row(bytes, p, fx)
  return fy ? (1 - fy) * first + fy * row(bytes, p + 64, fx) : first
}

// Called only when all positive-weight neighbors belong to this one block.
function local(bytes, x, y, z) {
  const i = x | 0, j = y | 0, k = z | 0
  const p = (i & 63) + ((j & 63) << 6) + ((k & 63) << 12)
  const fx = x - i, fy = y - j, fz = z - k
  const first = plane(bytes, p, fx, fy)
  return Math.round(fz ? (1 - fz) * first + fz * plane(bytes, p + 4096, fx, fy) : first)
}

/**
 * One rectangle, depth offsets -8 through +8. The caller supplies verified
 * stationary CT blocks and the signed global rays for just this rectangle.
 * Known fill is null. Never normalize, reorient or threshold the samples.
 */
export function interpolate({pt, valid, count}, shape, cells) {
  const size = valid.length
  if (!(valid instanceof Uint8Array) || !(pt instanceof Float32Array) ||
      size < 1 || size > 65536 || pt.length !== 6 * size || !(cells instanceof Map))
    throw new TypeError('Expected one 256x256 or smaller ray grid and a CT block map')
  if (shape.length !== 3) throw new RangeError('Expected ZYX volume dimensions')
  for (const dim of shape)
    if (!Number.isInteger(dim) || dim < 1 || dim > 262144)
      throw new RangeError('Invalid CT extent')
  const [depth, height, width] = shape
  const vol = new Uint8Array(17 * size), mask = new Uint8Array(size)
  let previous = -1, bytes

  function block(i, j, k) {
    const bx = i >>> 6, by = j >>> 6, bz = k >>> 6
    const id = (bz * 4096 + by) * 4096 + bx
    if (id !== previous) {
      bytes = cells.get(id)
      if (bytes !== null && (!(bytes instanceof Uint8Array) || bytes.length !== 262144))
        throw new Error('Unknown or malformed CT block at ZYX ' + [bz, by, bx].join(','))
      previous = id
    }
    return bytes
  }

  // Only the boundary case calls these per-voxel lookups. Out-of-volume
  // neighbors contribute zero without renormalizing the remaining weights.
  function voxel(i, j, k) {
    if (i < 0 || i >= width || j < 0 || j >= height || k < 0 || k >= depth) return 0
    const b = block(i, j, k)
    return b === null ? 0 : b[(k & 63) * 4096 + (j & 63) * 64 + (i & 63)]
  }

  function edgeRow(i, j, k, fx) {
    const first = voxel(i, j, k)
    return fx ? (1 - fx) * first + fx * voxel(i + 1, j, k) : first
  }

  function edgePlane(i, j, k, fx, fy) {
    const first = edgeRow(i, j, k, fx)
    return fy ? (1 - fy) * first + fy * edgeRow(i, j + 1, k, fx) : first
  }

  function sample(x, y, z) {
    if (x <= -1 || x >= width || y <= -1 || y >= height || z <= -1 || z >= depth) return 0
    if (fits(x, 0, width) && fits(y, 0, height) && fits(z, 0, depth)) {
      const b = block(x, y, z)
      return b === null ? 0 : local(b, x, y, z)
    }
    const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z)
    const fx = x - i, fy = y - j, fz = z - k
    const first = edgePlane(i, j, k, fx, fy)
    return Math.round(fz ? (1 - fz) * first + fz * edgePlane(i, j, k + 1, fx, fy) : first)
  }

  let seen = 0, n = 0
  for (let p = 0; p < size; ++p) {
    if (!valid[p]) continue
    ++seen
    const q = 6 * p
    const x = pt[q], y = pt[q + 1], z = pt[q + 2]
    const a = pt[q + 3], b = pt[q + 4], c = pt[q + 5]
    // Any sum of six finite Float32 inputs fits a Number.
    if (!Number.isFinite(x + y + z + a + b + c)) throw new Error('Nonfinite selected ray')
    const single = fits(x, 8 * Math.abs(a), width) && fits(y, 8 * Math.abs(b), height) &&
                   fits(z, 8 * Math.abs(c), depth)
    const shared = single ? block(x, y, z) : undefined
    if (shared === null) continue
    let bits = 0
    for (let d = -8, dest = p; d <= 8; ++d, dest += size) {
      const u = x + d * a, v = y + d * b, w = z + d * c
      const value = single ? local(shared, u, v, w) : sample(u, v, w)
      vol[dest] = value
      bits |= value
    }
    if (bits) { mask[p] = 1; ++n }
  }
  if (seen !== count) throw new Error('Geometry count disagrees with valid rays')
  return {vol, mask, n}
}
