// SPDX-License-Identifier: MIT
// Dense, parent-registered geometry. The caller supplies the InkTab Sheet API.

function check(test, message) {
  if (!test) throw new Error('rays: ' + message)
}

const integer = Number.isSafeInteger
const knotLimit = 1048576

function axis(n, step, first, size, halo) {
  const full = (n - 1) * step + 1
  check(full <= 2147483647 && integer(first) && integer(size) &&
    first >= 0 && size > 0 && first <= full - size, 'target outside parent')
  // The final parent pixel uses the last cell at fraction one.
  const cell = pixel => Math.min(n - 2, Math.floor(pixel / step))
  const start = Math.max(0, cell(first) - halo)
  const end = Math.min(n, cell(first + size - 1) + 2 + halo)

  // Count regular starts strictly before the final clamped start, then
  // count that start once. No origin list or per-window work is needed.
  const last = Math.max(0, full - 256)
  const a = Math.max(0, Math.floor((first - 256) / 128) + 1)
  const b = Math.ceil(Math.min(last, first + size) / 128)
  const origins = Math.max(0, b - a) + Number(last < first + size && last + 256 > first)
  return {full, start, length: end - start, origins}
}

/** Minimum knot rectangle for a half-open rectangle of absolute parent pixels. */
export function region(parent, {x, y, width, height}) {
  const {w, h, step, sign} = parent
  check([w, h, w * h, step].every(integer) && w >= 2 && h >= 2 &&
    step >= 1 && step <= 64, 'parent knot dimensions or pitch')
  check(sign === 1 || sign === -1, 'explicit parent orientation required')
  const halo = 1 + Math.ceil(3 * Math.max(0.8, 8 / step))
  const u = axis(w, step, x, width, halo)
  const v = axis(h, step, y, height, halo)
  check((parent.W === undefined || parent.W === u.full) &&
    (parent.H === undefined || parent.H === v.full), 'inconsistent parent extent')
  check(u.length * v.length <= knotLimit, 'knot rectangle too large')
  return Object.freeze({
    w, h, step, sign, W: u.full, H: v.full, halo,
    left: u.start, top: v.start, cropW: u.length, cropH: v.length,
    originCount: u.origins * v.origins,
    target: Object.freeze({x, y, width, height})
  })
}

// A packet covering larger windows may also contain the entire required halo.
function validate(spec, target) {
  const min = region(spec, target)
  const {left, top, cropW, cropH} = spec
  check([left, top, cropW, cropH].every(integer) && left >= 0 && top >= 0 &&
    left <= min.left && top <= min.top && cropW <= min.w - left && cropH <= min.h - top &&
    cropW >= min.left + min.cropW - left && cropH >= min.top + min.cropH - top &&
    cropW * cropH <= knotLimit, 'incomplete halo or invalid knot rectangle')
  return Object.freeze({...min, left, top, cropW, cropH})
}

function decode(xyz, n) {
  const planar = Array.isArray(xyz)
  const sources = planar ? xyz : [xyz]
  const floats = planar && sources[0] instanceof Float32Array
  const stride = planar ? 1 : 3
  check(sources.length === (planar ? 3 : 1), 'expected XYZ planes')
  const inputs = Array.from(sources, src => {
    check((floats ? src instanceof Float32Array : src instanceof Uint8Array) &&
      src.byteLength === 4 * stride * n && src.buffer instanceof ArrayBuffer &&
      !src.buffer.resizable, 'expected fixed-size Float32 planes or little-endian bytes')
    return floats ? src : new DataView(src.buffer, src.byteOffset, src.byteLength)
  })
  return [0, 1, 2].map(c => {
    const src = inputs[planar ? c : 0]
    const out = new Float32Array(n)
    for (let i = 0; i < n; ++i) {
      const f = floats ? src[i] : src.getFloat32(4 * (i * stride + (planar ? 0 : c)), true)
      check(Number.isNaN(f) || Math.abs(f) <= 262144, 'unsupported coordinate')
      out[i] = f
    }
    return out
  })
}

// Preserve the four products and their order, even at a knot or cell edge.
function interpolate(a, i, j, tl, tr, bl, br) {
  return a[i] * tl + a[i + 1] * tr + a[j] * bl + a[j + 1] * br
}

/** Return owned row-major Float32 XYZ,Nx,Ny,Nz and Uint8 geometry validity. */
export function project(C, {spec, xyz, target = spec.target}) {
  check(C?.TILE === 256 && typeof C.Sheet === 'function', 'expected InkTab Sheet API')
  const s = validate(spec, target)
  const {left, top, cropW, cropH, step, w, h, sign} = s
  const {x, y, width, height} = s.target
  const n = cropW * cropH
  const sheet = new C.Sheet('region', ...decode(xyz, n), cropW, cropH, step)
  sheet.sign = sign
  const [X, Y, Z] = sheet.P, [Nx, Ny, Nz] = sheet.N
  check([X, Y, Z, Nx, Ny, Nz].every(p => p?.length === n), 'sheet plane extent')

  // Divide in the parent frame. Subtracting the crop offset before division
  // can change the last bits, even when the cell index stays the same.
  const cols = new Uint32Array(width), fractions = new Float64Array(width)
  for (let dx = 0; dx < width; ++dx) {
    const u = (x + dx) / step
    const col = Math.min(w - 2, Math.floor(u))
    cols[dx] = col - left
    fractions[dx] = u - col
  }

  const pt = new Float32Array(6 * width * height)
  const valid = new Uint8Array(width * height)
  let count = 0
  for (let dy = 0, p = 0; dy < height; ++dy) {
    const v = (y + dy) / step
    const row = Math.min(h - 2, Math.floor(v))
    const fy = v - row, base = (row - top) * cropW
    for (let dx = 0; dx < width; ++dx, ++p) {
      const fx = fractions[dx], i = base + cols[dx], j = i + cropW
      const tl = (1 - fx) * (1 - fy), tr = fx * (1 - fy)
      const bl = (1 - fx) * fy, br = fx * fy
      const px = interpolate(X, i, j, tl, tr, bl, br)
      if (Number.isNaN(px)) continue
      const t = p * 6
      pt[t] = px
      pt[t + 1] = interpolate(Y, i, j, tl, tr, bl, br)
      pt[t + 2] = interpolate(Z, i, j, tl, tr, bl, br)
      pt[t + 3] = sign * interpolate(Nx, i, j, tl, tr, bl, br)
      pt[t + 4] = sign * interpolate(Ny, i, j, tl, tr, bl, br)
      pt[t + 5] = sign * interpolate(Nz, i, j, tl, tr, bl, br)
      for (let k = t; k < t + 6; ++k) check(Number.isFinite(pt[k]), 'nonfinite active ray')
      valid[p] = 1
      ++count
    }
  }
  return {pt, valid, count, spec: s, target: s.target}
}

/** One synchronous regional read. The caller retains ownership of the mesh. */
export function fromSource(C, mesh, target, sign = mesh.sign) {
  const spec = region({w: mesh.w, h: mesh.h, W: mesh.W, H: mesh.H, step: mesh.step, sign}, target)
  const xyz = mesh.readKnotRectangle(spec.left, spec.top, spec.cropW, spec.cropH)
  return project(C, {spec, xyz})
}
