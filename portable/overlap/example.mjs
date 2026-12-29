// SPDX-License-Identifier: MIT
// A generated sheet and a mathematical byte volume. No file or model access.
import {fromSheet, sample as ordinary} from '../panel.mjs'
import {sample as overlap} from './panel.mjs'
import {selected} from './route.mjs'

const area = 256 ** 2
const length = 17 * area
const cache = 8

function check(ok, label) {
  if (!ok) throw Error(label)
}

function packetFor(C) {
  const n = 65 * 65
  const X = Float32Array.from({length:n}, (_,i) => 8 + 2*(i%65))
  const Y = Float32Array.from({length:n}, (_,i) => 8 + 2*Math.floor(i/65))
  const Z = new Float32Array(n).fill(64)
  const parent = new C.Sheet('plane', X, Y, Z, 65, 65, 16)
  parent.sign = 1
  const normal = parent.N[2][32*65+32]
  check(Math.abs(normal) === 1, 'expected flat sheet')
  const target = {x:256, y:256, width:512, height:512}
  return {normal, ...fromSheet(parent, [128,128,128], target, 5)}
}

// A dark column and two columns visible at opposite depth extremes.
// The rest of the volume varies with all three axes.
function voxel(x,y,z) {
  const j = x & 15
  if (j === 0) return 0
  if (j === 4) return z === 52 ? 211 : 0
  if (j === 8) return z === 76 ? 211 : 0
  return 8 + z + (x & 63) + ((y & 63) >> 1)
}

function block(z,y,x) {
  check([z,y,x].every(i => i === 0 || i === 1), 'outside generated volume')
  const bytes = new Uint8Array(64 ** 3)
  for (let p=0; p<bytes.length; ++p)
    bytes[p] = voxel(x*64+(p&63), y*64+((p>>6)&63), z*64+(p>>12))
  return bytes
}

function equal(a,b,T,n,label) {
  check(a instanceof T && b instanceof T && a.length === n && b.length === n, label)
  const words = v => new Uint32Array(v.buffer, v.byteOffset, v.byteLength/4)
  const u = words(a), v = words(b)
  for (let i=0; i<u.length; ++i) if (u[i] !== v[i]) throw Error(label)
}

function compare(C, normal, turn, a, b) {
  const index = Math.floor(turn/5), shift = 2*(turn%5)-4
  const x = 128*(1+index%5), y = 128*(1+Math.floor(index/5))
  const n = area - (Math.abs(shift) === 4 ? 2 : 3)*512
  for (const t of [a,b]) {
    check(turn < 125 && t.index === index && t.x === x && t.y === y &&
          t.shift === shift && t.n === n && t.geometry === area && t.fill === 0, 'window')
  }
  const spans = [1,2,2,1,1]
  check(a.keys.length === 2*spans[index%5]*spans[Math.floor(index/5)] &&
        JSON.stringify(a.keys) === JSON.stringify(b.keys), 'ordered donors')
  equal(a.mask, b.mask, Uint8Array, area, 'mask')
  equal(a.vol, b.vol, Uint8Array, length, 'raw')
  equal(a.forward, b.forward, Float32Array, length, 'forward words')
  equal(a.reverse, b.reverse, Float32Array, length, 'reverse words')

  // Every origin starts at a multiple of 128. Fractional columns have
  // a bright neighbor. Only exact dark or inactive columns lose support.
  for (let i=0; i<area; ++i) {
    const u = i & 127
    const dark = u === 64 || (u === 96 && shift*normal !== -4) ||
                             (u === 0 && shift*normal !== 4)
    check(a.mask[i] === (dark ? 0 : 1), 'column support')
  }
  for (let d=0; d<17; ++d) {
    const z = 64 + normal*(d-8+shift)
    check(a.vol[d*area+24] === voxel(8+(x+24)/8,8+y/8,z), 'ramp')
  }
  // The two implementations share a reversal shortcut. Check it against
  // normalization of an independently depth-reversed raw input.
  const flipped = new Uint8Array(length)
  for (let d=0; d<17; ++d)
    flipped.set(a.vol.subarray(d*area,(d+1)*area), (16-d)*area)
  equal(C._normalise(flipped), a.reverse, Float32Array, length, 'independent reversal')
  check(a.forward.some((value,i) => value !== a.reverse[i]), 'ambiguous direction')
}

// In this release the overlap entry reads options.write once. Delegation
// passes the same options to the ordinary entry, which reads it again.
// Calibrate that observation on the same packet without doing a block read.
async function checkDelegation(C, spec, xyz) {
  const stop = Error('stop at first projection')
  let reads = 0
  const unexpected = () => { throw Error('unexpected output') }
  try {
    await overlap(C, {spec, xyz, cacheBlocks:0, chunk:unexpected,
      get write() { ++reads; return unexpected },
      grid() { throw stop }})
  } catch (error) {
    if (error === stop && reads === 2) return
    throw error
  }
  throw Error('fallback was not observed')
}

export async function demonstrateOverlap(C) {
  const {normal, spec, xyz} = packetFor(C)
  check(selected(spec,xyz,cache) && !selected(spec,xyz,0), 'route eligibility')
  await checkDelegation(C,spec,xyz)

  // Each writer waits for the other arm. Wake a waiting peer on any error
  // or early end. Never retain an entire series of full Float32 inputs.
  let waiting, failure, ended = false, turn = 0
  function arrive(side, attempt) {
    check(!ended, 'different lengths')
    if (!waiting) {
      const {promise,resolve} = Promise.withResolvers()
      waiting = {side,attempt,resolve}
      return promise
    }
    const first = waiting
    check(first.side !== side, 'unawaited writer')
    compare(C,normal,turn,first.attempt,attempt)
    ++turn
    waiting = undefined
    first.resolve(true)
    return true
  }

  async function run(side, sample) {
    let reads = 0
    const loads = []
    const write = attempt => arrive(side,attempt)
    try {
      const {totals:t} = await sample(C, {spec,xyz,cacheBlocks:cache,
        get write() { ++reads; return write },
        chunk(z,y,x) { loads.push(4*z+2*y+x); return block(z,y,x) }})
      check(reads === 1 && t.attempts === 125 && t.windows === 125 && t.calls === 250 &&
            t.blanks === 0 && t.logical === 490 && t.blocks === 8 && t.hits === 482 &&
            t.evictions === 0 && loads.length === 8 && new Set(loads).size === 8, 'route or totals')
      return loads
    } catch (error) {
      // Preserve the cause before waking a peer with a refused write.
      failure ??= {error}
      throw error
    } finally {
      ended = true
      const pending = waiting
      waiting = undefined
      pending?.resolve(false)
    }
  }
  const [a,b] = await Promise.allSettled([run(0,ordinary),run(1,overlap)])
  if (failure) throw failure.error
  check(a.status === 'fulfilled' && b.status === 'fulfilled', 'sampling failed')
  check(!waiting && turn === 125 && a.value.join() === b.value.join(), 'provider order')
  return {route:'overlap', fallbackObserved:true, origins:25, windows:turn,
          directionArrays:2*turn, logicalRequests:490, blocksPerArm:a.value.length, modelCalls:0}
}
