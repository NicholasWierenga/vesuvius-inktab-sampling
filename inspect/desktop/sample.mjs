// SPDX-License-Identifier: MIT
// Centered CT bytes only. Use one stationary registered source for a whole call.
import {plan17} from '../index/plan17.mjs'
import {interpolate} from '../reader/interpolate.mjs'

function need(ok, why) {
  if (!ok) throw Error(why)
}

function extent({target, rays}) {
  const {x,y,width,height} = target
  need([x,y,width,height].every(Number.isSafeInteger) && x >= 0 && y >= 0 &&
    width > 0 && height > 0 && width <= 2048 && height <= 2048 &&
    x+width <= 2147483647 && y+height <= 2147483647, 'target extent')
  const n = width*height
  need(rays.pt instanceof Float32Array && rays.pt.length === 6*n &&
    rays.valid instanceof Uint8Array && rays.valid.length === n &&
    Number.isSafeInteger(rays.count) && rays.count >= 0 && rays.count <= n, 'ray layout')
  if (rays.spec) need(rays.spec.sign === 1 && x+width <= rays.spec.W &&
    y+height <= rays.spec.H, 'parent registration')
  if (rays.target) need(['x','y','width','height'].every(k =>
    rays.target[k] === target[k]), 'target registration')
  return n
}

export function plan(context) {
  const expectedSites = extent(context)
  const {rays,shape} = context
  const p = plan17({shape, rays:rays.pt, valid:rays.valid, expectedSites})
  need(p.geometry === rays.count, 'geometry count')
  return p
}

// The reader requests positive donors through a numeric Map. Its fixed radix
// differs from the ordinal of a block in a particular physical volume.
class Cubes extends Map {
  constructor(keys, shape, chunk, capacity) {
    super()
    this.chunk = chunk
    this.capacity = capacity
    this.keysById = new Map()
    this.seen = new Set()
    this.loads = 0
    need(Array.isArray(keys) && keys.length <= 65536, 'source key limit')
    for (const key of keys) {
      need(Array.isArray(key) && key.length === 3 && [0,1,2].every(i =>
        Number.isInteger(key[i]) && key[i] >= 0 && key[i]*64 < shape[i]), 'source key')
      const [z,y,x] = key
      this.keysById.set((z*4096+y)*4096+x, key)
    }
    need(this.keysById.size === keys.length, 'duplicate source key')
  }

  get(id) {
    let value = super.get(id)
    if (value !== undefined) {
      this.delete(id)
    } else {
      const key = this.keysById.get(id)
      need(key, 'unplanned donor')
      if (this.size === this.capacity) this.delete(this.keys().next().value)
      value = this.chunk(...key)
      need(value === null || (value instanceof Uint8Array && value.length === 262144 &&
        value.buffer instanceof ArrayBuffer && !value.buffer.resizable), 'unknown donor')
      this.seen.add(id)
      ++this.loads
    }
    this.set(id, value)
    return value
  }
}

// chunk must return owned, stable, already checked raw bytes or certified null.
// Regions are consecutive row strips, so the destination is filled exactly once.
export function render(context, planned, chunk, capacity=256) {
  const n = extent(context)
  const {target:{width,height},rays,shape} = context
  need(typeof chunk === 'function' && Number.isInteger(capacity) &&
    capacity >= 1 && capacity <= 384, 'source or capacity')
  need(planned.sites === n && planned.geometry === rays.count, 'plan mismatch')
  const cells = new Cubes(planned.keys,shape,chunk,capacity)
  const planes = new Uint8Array(17*n), support = new Uint8Array(n)
  let supported = 0, geometry = 0
  const stride = width*Math.min(height,Math.floor(65536/width))
  for (let start=0; start<n; start+=stride) {
    const end = Math.min(n,start+stride)
    const pt = rays.pt.subarray(6*start,6*end), valid = rays.valid.subarray(start,end)
    let count = 0
    for (const v of valid) count += v
    const part = interpolate({pt,valid,count},shape,cells)
    geometry += count
    supported += part.n
    support.set(part.mask,start)
    const size = end-start
    for (let d=0; d<17; ++d)
      planes.set(part.vol.subarray(d*size,(d+1)*size),d*n+start)
  }
  need(cells.seen.size === planned.keys.length && geometry === rays.count, 'incomplete source use')
  return {planes,support,supported,loads:cells.loads}
}
