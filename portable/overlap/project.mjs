// SPDX-License-Identifier: MIT
// Geometry for a validated five-by-five panel of complete aligned tiles.
// Keep two rows of six quadrants. A row leaves only after its last overlap.
const SIDE = 128
const TILE = 2 * SIDE

function check(ok, message) {
  if (!ok) throw new Error(message)
}

function mesh(C, s, xyz) {
  const n = s.cropW * s.cropH
  check(typeof C?.Sheet === 'function' && Number.isSafeInteger(n) && n >= 4 &&
        n <= 1048576 && xyz instanceof Uint8Array && xyz.byteLength === n * 12 &&
        xyz.buffer instanceof ArrayBuffer && !xyz.buffer.resizable, 'invalid knot input')
  const source = new DataView(xyz.buffer, xyz.byteOffset, xyz.byteLength)
  const axes = [new Float32Array(n), new Float32Array(n), new Float32Array(n)]
  for (let j = 0, pos = 0; j < n; ++j) {
    for (let a = 0; a < 3; ++a, pos += 4) {
      const value = source.getFloat32(pos, true)
      check(Number.isNaN(value) || Math.abs(value) <= 262144, 'invalid knot coordinate')
      axes[a][j] = value
    }
  }
  // The reader computes its own normals on the entire supplied halo.
  const sheet = new C.Sheet('operator', ...axes, s.cropW, s.cropH, s.step)
  sheet.sign = s.sign
  return sheet
}

function buffer(side) {
  return {pt: new Float32Array(6 * side * side), valid: new Uint8Array(side * side), count: 0}
}

// Four binary64 products, accumulated left to right. Do not eliminate
// zero products: a missing knot invalidates even a sample exactly on an edge.
function blend(plane, upper, lower, a, b, c, d) {
  let v = plane[upper] * a
  v += plane[upper + 1] * b
  v += plane[lower] * c
  return v + plane[lower + 1] * d
}

function fill(slot, sheet, s, x, y) {
  const {pt, valid} = slot.part
  const {lo, hi} = slot
  const {w, h, step, left, top, cropW, cropH, sign} = s
  const [X, Y, Z] = sheet.P
  const [A, B, C] = sheet.N
  let count = 0
  lo.fill(Infinity)
  hi.fill(-Infinity)
  pt.fill(0)
  valid.fill(0)

  for (let dy = 0; dy < SIDE; ++dy) {
    const r = (y + dy) / step
    const j = Math.min(h - 2, Math.floor(r))
    const v = r - j
    check(j >= top && j + 1 < top + cropH, 'missing vertical stencil')
    const line = (j - top) * cropW
    for (let dx = 0; dx < SIDE; ++dx) {
      // Translate only the final knot subscript, never the fraction.
      const q = (x + dx) / step
      const i = Math.min(w - 2, Math.floor(q))
      const u = q - i
      check(i >= left && i + 1 < left + cropW, 'missing horizontal stencil')
      const upper = line + (i - left), lower = upper + cropW
      const a = (1 - u) * (1 - v), b = u * (1 - v), c = (1 - u) * v, d = u * v
      const px = blend(X, upper, lower, a, b, c, d)
      if (Number.isNaN(px)) continue

      const p = dy * SIDE + dx, offset = 6 * p
      pt[offset] = px
      pt[offset + 1] = blend(Y, upper, lower, a, b, c, d)
      pt[offset + 2] = blend(Z, upper, lower, a, b, c, d)
      pt[offset + 3] = sign * blend(A, upper, lower, a, b, c, d)
      pt[offset + 4] = sign * blend(B, upper, lower, a, b, c, d)
      pt[offset + 5] = sign * blend(C, upper, lower, a, b, c, d)
      // Enclose the stored Float32 rays, including shifted probe margins.
      for (let axis = 0; axis < 3; ++axis) {
        const pos = pt[offset + axis], dir = pt[offset + 3 + axis]
        check(Number.isFinite(pos) && Number.isFinite(dir), 'active ray')
        const margin = 15 * Math.abs(dir) + 5
        lo[axis] = Math.min(lo[axis], pos - margin)
        hi[axis] = Math.max(hi[axis], pos + margin)
      }
      valid[p] = 1
      ++count
    }
  }
  slot.part.count = count
}

function copy(part, tile, start) {
  for (let src = 0, dst = start; src < SIDE * SIDE; src += SIDE, dst += TILE) {
    tile.pt.set(part.pt.subarray(src * 6, (src + SIDE) * 6), dst * 6)
    tile.valid.set(part.valid.subarray(src, src + SIDE), dst)
  }
}

// s is the frozen result of region(). Borrow the tile and all four parts
// read-only until the next call. No caller callback runs during projection.
export function projection(C, s, xyz) {
  check(s?.origins?.length === 25, 'expected 25 origins')
  const [x0, y0] = s.origins[0]
  check(x0 >= 0 && y0 >= 0 && x0 % SIDE === 0 && y0 % SIDE === 0 &&
        x0 + 6 * SIDE <= s.W && y0 + 6 * SIDE <= s.H, 'expected interior tile grid')
  for (let i = 0; i < 25; ++i) {
    const [x, y] = s.origins[i]
    check(x === x0 + (i % 5) * SIDE && y === y0 + Math.floor(i / 5) * SIDE,
          'incorrect panel order')
  }

  const sheet = mesh(C, s, xyz)
  const slots = new Array(12)
  const tile = buffer(TILE)
  let current = -1
  return function project(ix, iy) {
    check(Number.isInteger(ix) && Number.isInteger(iy) && ix >= 0 && ix < 5 &&
          iy >= 0 && iy < 5 && iy >= current, 'unexpected projection address')
    current = iy
    const parts = []
    const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity]
    let count = 0
    for (let j = 0; j < 2; ++j) {
      for (let i = 0; i < 2; ++i) {
        const row = iy + j, col = ix + i, id = (row % 2) * 6 + col
        const slot = slots[id] ??= {
          row: -1, part: buffer(SIDE), lo: [0, 0, 0], hi: [0, 0, 0]
        }
        if (slot.row !== row) {
          slot.row = -1
          fill(slot, sheet, s, x0 + col * SIDE, y0 + row * SIDE)
          slot.row = row
        }
        const part = slot.part
        parts.push(part)
        count += part.count
        for (let axis = 0; axis < 3; ++axis) {
          lo[axis] = Math.min(lo[axis], slot.lo[axis])
          hi[axis] = Math.max(hi[axis], slot.hi[axis])
        }
        copy(part, tile, j * SIDE * TILE + i * SIDE)
      }
    }

    let compact = true
    if (count) {
      const spans = lo.map((a, i) => Math.floor(hi[i] / 64) - Math.floor(a / 64) + 1)
      check(spans[0] <= 4096 && spans[1] <= 4096, 'ambiguous packed address')
      // The caller checks anchors on the noncompact path before planning.
      compact = spans[0] * spans[1] * spans[2] <= 1024
    }
    return {pt: tile.pt, valid: tile.valid, count, compact, parts}
  }
}
