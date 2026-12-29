// Predict the target's positive-weight trilinear dependencies at t = -8..8.
// Inputs are the six stored Float32 components of each already projected ray.
// No tile schedule, cell projection, CT lookup, fill inference or normalization.
const ALL = (1 << 17) - 1
const LIMIT = 262144
const integer = Number.isSafeInteger

function requirePlan(ok, why) {
  if (!ok) throw new RangeError(why)
}

function fixed(a, Type) {
  // Constructing a zero-length view also rejects detached buffers that
  // would otherwise look like a valid zero-length strip.
  if (!(a instanceof Type) || !(a.buffer instanceof ArrayBuffer) || a.buffer.resizable)
    return false
  new Uint8Array(a.buffer, 0, 0)
  return true
}

// Find the first depth where q has passed an integer threshold. Use direct
// binary64 products and additions. Inverse division can move a depth at a tie.
function crossing(p, speed, threshold, strict) {
  let lo = 0, hi = 17
  while (lo < hi) {
    const d = (lo + hi) >>> 1
    const q = p + (d - 8) * speed
    if (strict ? q > threshold : q >= threshold) hi = d
    else lo = d + 1
  }
  return lo
}

// One or two [block,mask] pairs in increasing block order. The endpoints
// merely select candidates. Each bit denotes membership at an actual depth.
function axis(p, n, length, out) {
  const speed = Math.abs(n)
  const lo = p - 8*speed, hi = p + 8*speed
  if (hi <= -1 || lo >= length) return 0
  const first = Math.max(0, Math.floor(lo)) >>> 6
  const last = Math.min(length-1, Math.ceil(hi)) >>> 6
  if (first === last && lo > -1 && hi < length) {
    out[0] = first
    out[1] = ALL
    return 2
  }

  let k = 0
  for (let b = first; b <= last; ++b) {
    const lower = b*64-1, upper = Math.min(length, (b+1)*64)
    const enter = lo > lower ? 0 : crossing(p, speed, lower, true)
    const leave = hi < upper ? 17 : crossing(p, speed, upper, false)
    if (enter >= leave) continue
    // Negative directions reverse the set of eligible depth indices.
    const begin = n < 0 ? 17-leave : enter
    const end   = n < 0 ? 17-enter : leave
    out[k++] = b
    out[k++] = (1 << end) - (1 << begin)
  }
  return k
}

export function createPlan17({shape, knownFill = [], maxKeys = 65536, expectedSites}) {
  requirePlan(Array.isArray(shape) && shape.length === 3, 'expected [Z,Y,X]')
  const [Z,Y,X] = shape
  requirePlan([Z,Y,X].every(v => integer(v) && v >= 1 && v <= LIMIT), 'invalid CT shape')
  requirePlan(integer(maxKeys) && maxKeys > 0 && maxKeys <= LIMIT, 'invalid key budget')
  requirePlan(expectedSites === undefined || (integer(expectedSites) && expectedSites >= 0),
              'invalid target size')
  requirePlan(Array.isArray(knownFill) && knownFill.length <= LIMIT, 'invalid fill list')
  const nx = Math.ceil(X/64), ny = Math.ceil(Y/64), nz = Math.ceil(Z/64)
  const plane = nx*ny
  const certified = new Set(), required = new Map()
  for (const triple of knownFill) {
    requirePlan(Array.isArray(triple) && triple.length === 3, 'expected fill [bz,by,bx]')
    const [z,y,x] = triple
    requirePlan(integer(x) && x >= 0 && x < nx && integer(y) && y >= 0 && y < ny &&
                integer(z) && z >= 0 && z < nz, 'fill outside grid')
    certified.add(z*plane + y*nx + x)
  }

  // Direction components are bounded by one. Each axis spans at most
  // sixteen voxels before bracketing, so two block slots always suffice.
  const a = new Uint32Array(4), b = new Uint32Array(4), c = new Uint32Array(4)
  let sites = 0, geometry = 0, open = true, complete = -1

  function include(id, mask) {
    if (id === complete) return
    const old = required.get(id)
    if (old === undefined && required.size >= maxKeys)
      throw new RangeError('distinct block budget exceeded')
    const bits = (old || 0) | mask
    if (bits !== old) required.set(id, bits)
    if (bits === ALL) complete = id
  }

  function add(rays, valid) {
    requirePlan(open, 'closed source plan')
    open = false
    try {
      requirePlan(fixed(rays, Float32Array) && rays.length % 6 === 0, 'expected Float32 sextets')
      const count = rays.length / 6
      requirePlan(valid === undefined || (fixed(valid, Uint8Array) && valid.length === count),
                  'expected geometric flags')
      requirePlan(integer(sites+count) && (expectedSites === undefined || sites+count <= expectedSites),
                  'too many sites')
      for (let s = 0, i = 0; s < count; ++s, i += 6) {
        if (valid !== undefined) {
          if (valid[s] === 0) continue
          requirePlan(valid[s] === 1, 'nonbinary geometric flag')
        } else if (Number.isNaN(rays[i])) continue
        const x = rays[i], y = rays[i+1], z = rays[i+2]
        const u = rays[i+3], v = rays[i+4], w = rays[i+5]
        requirePlan(Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z) &&
                    Math.abs(u) <= 1 && Math.abs(v) <= 1 && Math.abs(w) <= 1, 'invalid active ray')
        ++geometry
        const na = axis(x,u,X,a)
        if (!na) continue
        const nb = axis(y,v,Y,b)
        if (!nb) continue
        const nc = axis(z,w,Z,c)
        if (!nc) continue
        for (let k = 0; k < nc; k += 2) {
          const layer = c[k]*plane
          for (let j = 0; j < nb; j += 2) {
            const yz = b[j+1] & c[k+1]
            if (!yz) continue
            const row = layer + b[j]*nx
            for (let h = 0; h < na; h += 2) {
              const mask = yz & a[h+1]
              if (mask) include(row+a[h], mask)
            }
          }
        }
      }
      sites += count
      open = true
    } catch (error) {
      required.clear()
      certified.clear()
      throw error
    }
  }

  function finish() {
    requirePlan(open, 'closed source plan')
    open = false
    try {
      requirePlan(expectedSites === undefined || sites === expectedSites, 'incomplete target')
      // IDs can occupy 36 bits. Sort exactly in Number arithmetic, reserving
      // 32-bit bitwise operations for the depth masks and bounded voxel indices.
      const ids = Float64Array.from(required.keys()).sort()
      const depthMask = new Uint32Array(ids.length)
      const keys = [], fetch = [], fill = []
      for (let i = 0; i < ids.length; ++i) {
        const id = ids[i]
        const key = [Math.floor(id/plane), Math.floor((id%plane)/nx), id%nx]
        keys.push(key)
        depthMask[i] = required.get(id)
        if (certified.has(id)) fill.push(key)
        else fetch.push(key)
      }
      return {keys, fetch, fill, sites, geometry, depthMask}
    } finally {
      required.clear()
      certified.clear()
    }
  }
  return Object.freeze({add, finish})
}

export function plan17(options) {
  const plan = createPlan17(options)
  plan.add(options.rays, options.valid)
  return plan.finish()
}
