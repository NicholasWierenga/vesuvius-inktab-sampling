// SPDX-License-Identifier: MIT
import {createHash} from 'node:crypto'
import {Buffer} from 'node:buffer'
import {stamp,read} from './io.mjs'

const limit = 2 ** 21
function check(condition) {
  if (!condition) throw Error('Invalid deck request')
}

export function dimensions(shape, target) {
  check(Array.isArray(shape) && shape.length === 3 &&
    shape.every(n => Number.isSafeInteger(n) && n > 0 && n <= 262144))
  const {x,y,width,height} = target
  check([x,y,width,height].every(Number.isSafeInteger) && x >= 0 && y >= 0 &&
    width > 0 && height > 0 && width <= 2048 && height <= 2048 &&
    x+width <= 2147483647 && y+height <= 2147483647)
  return {shape:[...shape],target:{x,y,width,height}}
}

// A request contains geometry fingerprints and global indices, never local paths.
// Serialize from recomputed fields in fixed order. This is a private record.
export function serialize({shape,target,rays}, identity, planned) {
  const {w,h,W,H,step,sign} = rays.spec
  const raysSha256 = createHash('sha256')
    .update(new Uint8Array(rays.pt.buffer,rays.pt.byteOffset,rays.pt.byteLength))
    .update(rays.valid).digest('hex')
  const record = {
    format:'ITD1-request-1', ...dimensions(shape,target),
    parent:{w,h,W,H,step}, sign, shift:0, depth:17, block:64,
    coreSha256:identity.coreSha256, knotSha256:identity.knotSha256, raysSha256,
    geometry:planned.geometry, keys:planned.keys, depthMask:Array.from(planned.depthMask)
  }
  const bytes = Buffer.from(JSON.stringify(record)+'\n')
  check(bytes.length <= limit)
  return bytes
}

// Parse only the intended rectangle and full voxel shape. Never use stored
// addresses or geometry digests to authorize a read until the entire file matches.
export function loadRequest(file) {
  const before = stamp(file,limit)
  const bytes = read(file,limit,before)
  const doc = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes))
  check(doc?.format === 'ITD1-request-1')
  return {...dimensions(doc.shape,doc.target),
    match(fresh) { check(Buffer.compare(bytes,fresh) === 0) },
    confirm() { check(stamp(file,limit) === before) }}
}
