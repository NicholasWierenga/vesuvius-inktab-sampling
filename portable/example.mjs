// SPDX-License-Identifier: MIT
// A generated, decoded TIFXYZ grid and a stationary mathematical volume.
// No file access. Pass a trusted prepared InkCore from this JavaScript realm.
import {fromSheet, plan, sample} from './panel.mjs'

const area = 256 * 256
const size = 17 * area
const support = 256 * 193
const shape = [128, 64, 128]
const target = {x: 512, y: 16, width: 1, height: 1}

function check(ok, label) {
  if (!ok) throw new Error(label)
}

function sameList(a, b, label) {
  check(JSON.stringify(a) === JSON.stringify(b), label)
}

function equalBits(a, b, Type, length, label) {
  check(a instanceof Type && b instanceof Type && a.length === length && b.length === length, label)
  const left = new Uint8Array(a.buffer, a.byteOffset, a.byteLength)
  const right = new Uint8Array(b.buffer, b.byteOffset, b.byteLength)
  for (let i = 0; i < left.length; ++i) {
    if (left[i] !== right[i]) throw new Error(label + ' at byte ' + i)
  }
}

function parent(C) {
  // Three row-major Float32 planes, 41 columns by 13 rows, pitch 16.
  const X = new Float32Array(533), Y = new Float32Array(533), Z = new Float32Array(533)
  for (let p = 0; p < X.length; ++p) {
    X[p] = 8.25 + 2 * (p % 41)
    Y[p] = 8.125 + 4 * Math.floor(p / 41)
    Z[p] = 64.0625
  }
  const sheet = new C.Sheet('generated', X, Y, Z, 41, 13, 16)
  sheet.sign = -1
  return sheet
}

function volume(empty) {
  const blocks = []
  for (let z = 0; z < 2; ++z) for (let x = 0; x < 2; ++x) {
    if (empty) { blocks.push(null); continue }
    const b = new Uint8Array(64 ** 3)
    for (let i = 0; i < b.length; ++i) {
      // X resets at the seam. Y and Z stay continuous over the selected area.
      b[i] = 1 + 64*z + (i >> 12) + ((i >> 6) & 63) + (i & 63)
    }
    blocks.push(b)
  }
  return (z, y, x) => {
    check([0,1].includes(z) && y === 0 && [0,1].includes(x), 'block outside generated field')
    return blocks[2*z+x]
  }
}

// Check the unshifted depth in every reached window without using either sampler.
function verifyCenter(a, empty) {
  const layer = (8 - a.shift) * area
  for (let p = 0; p < area; ++p) {
    const row = p >> 8
    const valid = !empty && row < 193
    const X = 8.25 + (a.x + (p & 255)) / 8
    const Y = 8.125 + row / 4
    const u = X % 64
    const ramp = u < 63 ? u : 63 * (64 - u)
    const expected = valid ? Math.round(1 + 64.0625 + Y + ramp) : 0
    check(a.mask[p] === Number(valid) && a.vol[layer + p] === expected, 'center or mask')
  }
}

// Reverse the raw stack first and call the reader independently in each direction.
function compareDirections(C, raw, a) {
  const flipped = new Uint8Array(size)
  for (let p = 0; p < size; ++p) {
    flipped[p] = raw[(16 - Math.floor(p / area)) * area + (p % area)]
  }
  equalBits(C._normalise(raw), a.forward, Float32Array, size, 'forward')
  equalBits(C._normalise(flipped), a.reverse, Float32Array, size, 'reverse')
  check(a.forward.some((v, i) => v !== a.reverse[i]), 'indistinguishable directions')
}

async function compare(C, sheet, packet, planned, empty) {
  const direct = volume(empty)
  const portable = volume(empty)
  const shifts = empty ? [-4] : [-4, -2, 0, 2, 4]
  let seen = 0, reads = 0
  const {totals: t} = await sample(C, {
    ...packet, cacheBlocks: 4,
    chunk(z, y, x) { reads++; return portable(z, y, x) },
    async write(a) {
      const origin = Math.floor(seen / shifts.length)
      const step = seen % shifts.length
      check(origin < 2, 'extra attempt')
      sameList([a.index,a.x,a.y,a.shift], [origin,384+origin,0,shifts[step]], 'schedule')
      const keys = []
      const source = {shape, async chunk(z, y, x) {
        keys.push([z,y,x])
        return direct(z, y, x)
      }}
      const literal = await sheet.tile(source, a.x, a.y, 256, 17, a.shift)
      sameList(a.keys, keys, 'literal requests')
      sameList(a.keys, planned.windows[5*origin+step].keys, 'planned requests')
      check(keys.length === 4 && a.fill === (empty ? 4 : 0), 'key count or fill')
      check(a.geometry === support && a.n === literal.n && a.n === (empty ? 0 : support), 'support')
      equalBits(literal.mask, a.mask, Uint8Array, area, 'mask')
      equalBits(literal.vol, a.vol, Uint8Array, size, 'raw')
      verifyCenter(a, empty)
      if (empty) {
        check(a.forward === null && a.reverse === null && !a.vol.some(Boolean), 'empty window')
      } else compareDirections(C, literal.vol, a)
      seen++
    }
  })
  sameList([seen,t.attempts,t.windows,t.blanks,t.calls,t.logical,t.blocks,t.hits,reads,t.prefixes],
    empty ? [2,2,0,2,0,8,4,4,4,[0,0]] : [10,10,10,0,20,40,4,36,4,[5,5]], 'totals')
  return {attempts:seen, directionalInputs:t.calls, requests:t.logical, loads:reads}
}

export async function demonstrate(C) {
  const sheet = parent(C)
  const packet = fromSheet(sheet, shape, target, 5)
  const s = packet.spec
  sameList([s.W,s.H,s.sign,s.left,s.top,s.cropW,s.cropH], [641,193,-1,20,0,21,13], 'halo')
  sameList(s.origins, [[384,0],[385,0]], 'overlapping starts')
  const planned = plan(C, packet)
  check(planned.windows.length === 10, 'potential shifts')
  sameList(planned.keys, [[0,0,0],[0,0,1],[1,0,0],[1,0,1]], 'block union')
  const live = await compare(C, sheet, packet, planned, false)
  const fill = await compare(C, sheet, packet, planned, true)
  const missing = new Error('generated missing block')
  let refused = false, writes = 0
  try {
    await sample(C, {...packet, chunk() { throw missing }, write() { writes++ }})
  } catch (error) {
    if (error !== missing) throw error
    refused = true
  }
  check(refused && writes === 0, 'missing block accepted')
  return {starts:[384,385], supportedPerLiveWindow:support, live, fill, missingRejected:refused}
}
