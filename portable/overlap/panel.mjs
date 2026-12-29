// SPDX-License-Identifier: MIT
// All state belongs to one call. No prior plan is trusted as admission.
import {sample as ordinary} from '../panel.mjs'
import {planChunks} from '../planner.mjs'
import {selected} from './route.mjs'
import {projection} from './project.mjs'
import {provider} from './provider.mjs'
import {extend} from './kernel.mjs'
export {region, fromSheet, plan} from '../panel.mjs'

const A=65536, Q=16384, N=17*A
function need(ok, why) {
  if (!ok) throw new Error(why)
}
function guard(signal) {
  if (signal?.aborted) throw signal.reason ?? new Error('aborted')
}

// Bound distinct lower anchors before the planner constructs its Map.
// Each anchor implies at most seven additional neighboring blocks.
function guardSpread({pt,valid}, [Z,Y,X], shift) {
  const anchors = new Set()
  for (let p=0; p<A; ++p) {
    if (!valid[p]) continue
    const i=6*p
    for (let t=shift-8; t<=shift+8; ++t) {
      const x=pt[i]+t*pt[i+3], y=pt[i+1]+t*pt[i+4], z=pt[i+2]+t*pt[i+5]
      if (x<=-1 || x>=X || y<=-1 || y>=Y || z<=-1 || z>=Z) continue
      // Only (-1,0) can be negative. Truncate it to the in-grid donor.
      anchors.add((z>>>6)*16777216 + (y>>>6)*4096 + (x>>>6))
      need(anchors.size<=128,'anchor bound')
    }
  }
}

function demand(g, shape, shift, union) {
  if (!g.count) return []
  if (!g.compact) guardSpread(g,shape,shift)
  const plan=planChunks({pt:g.pt,mask:g.valid,S:256,D:17,shift,shape})
  need(plan.invalid===0 && plan.keys.size<=128,'invalid geometry or burst')
  const keys=[]
  for (const [id,key] of plan.keys) {
    need((key[0]*4096+key[1])*4096+key[2]===id,'planner address')
    union.add(id)
    need(union.size<=4096,'union limit')
    keys.push(Object.freeze(key))
  }
  return keys
}

function cell(row) {
  const raw=new Uint8Array(25*Q)
  return {row, raw, words:new Uint32Array(raw.buffer), bits:new Uint32Array(Q), high:0}
}

function trim(c, end) {
  c.raw.fill(0,end*Q)
  if (end===0) c.bits.fill(0)
  else {
    const mask=(1<<end)-1
    for (let i=0; i<Q; ++i) c.bits[i] &= mask
  }
  c.high=end
}

// Copy into a fresh, transferable depth-major tile. Integer word copies
// preserve bytes on either endianness. No temporary row views needed.
function copy(c, start, offset, dst, mask) {
  const src=c.words
  let i=start*(Q/4)
  for (let d=0; d<17; ++d) {
    let j=d*(A/4)+(offset>>2)
    for (let y=0; y<128; ++y,j+=64) {
      for (let k=0; k<32; k+=4,i+=4) {
        dst[j+k]=src[i]
        dst[j+k+1]=src[i+1]
        dst[j+k+2]=src[i+2]
        dst[j+k+3]=src[i+3]
      }
    }
  }
  const support=0x1ffff<<start
  let n=0
  for (let y=0,p=0; y<128; ++y) {
    const row=offset+y*256
    for (let x=0; x<128; ++x) {
      const flag=(c.bits[p++] & support) !== 0 ? 1 : 0
      mask[row+x]=flag
      n+=flag
    }
  }
  return n
}

function gather(slots, ix, iy, g, shape, cells, phase, evicted) {
  const mask=new Uint8Array(A)
  if (!g.count) return {n:0,mask,vol:null}
  const vol=new Uint8Array(N), dest=new Uint32Array(vol.buffer)
  const start=2*phase, end=start+17
  let n=0
  for (let q=0; q<4; ++q) {
    const part=g.parts[q]
    if (!part.count) continue
    const col=ix+(q&1), row=iy+(q>>1), id=(row&1)*6+col
    const c=slots[id] ??= cell(row)
    if (c.row!==row) {
      trim(c,0)
      c.row=row
    }
    // Once a block leaves the LRU, retain only this origin's overlap.
    // If eviction starts mid-origin, discard any longer pre-existing
    // prefix but preserve exactly the same 15 old planes as the base.
    if (evicted) {
      const own=phase ? end-2 : 0
      if (c.high>own) trim(c,own)
    }
    if (c.high<end) {
      need(c.high===(phase ? end-2 : 0),'discontinuous sample prefix')
      extend(part.pt,part.valid,shape,cells,c.raw,c.bits,c.high,end)
      c.high=end
    }
    const offset=(q>>1)*128*256+(q&1)*128
    n+=copy(c,start,offset,dest,mask)
  }
  return {vol,mask,n}
}

function directions(normalize,vol) {
  // One original histogram per origin and shift, including all zeros.
  const forward=normalize(vol)
  need(forward instanceof Float32Array && forward.length===N,'normalized shape')
  for (let i=0; i<N; ++i) need(Number.isFinite(forward[i]),'nonfinite input')
  const reverse=new Float32Array(N)
  for (let d=0; d<17; ++d)
    reverse.set(forward.subarray(d*A,(d+1)*A),(16-d)*A)
  return {forward,reverse}
}

function publish(grid,index,x,y,g) {
  const result=grid({index,x,y,count:g.count,pt:g.pt.slice(),valid:g.valid.slice()})
  if (result!==undefined) {
    Promise.resolve(result).catch(()=>{})
    throw new Error('synchronous grid observer required')
  }
}

// The outer caller supplies one stationary, verified source. In particular,
// cache admission and provider errors remain observable on a full reuse hit.
export async function sample(C,options) {
  const {spec,xyz,chunk,write,cacheBlocks=0,signal,grid}=options
  guard(signal)
  need(typeof chunk==='function' && typeof write==='function','chunk and write required')
  need(Number.isInteger(cacheBlocks) && cacheBlocks>=0 && cacheBlocks<=384,'cache capacity')
  const s=selected(spec,xyz,cacheBlocks)
  if (!s) return ordinary(C,options)
  need(C?.TILE===256 && typeof C.Sheet==='function' &&
       typeof C._normalise==='function','core API')
  const project=projection(C,s,xyz), normalize=C._normalise
  const slots=new Array(12), union=new Set()
  const t={attempts:0,windows:0,calls:0,blanks:0,prefixes:[],logical:0,
           outside:0,stored:0,fill:0,payloadBytes:0,
           blocks:0,hits:0,evictions:0,providersStored:0,providersEmpty:0,peak:0}
  const read=provider(s.shape,chunk,cacheBlocks,t,signal)
  for (let index=0; index<s.origins.length; ++index) {
    guard(signal)
    const [x,y]=s.origins[index], ix=index%5, iy=Math.floor(index/5)
    const g=project(ix,iy)
    if (grid) publish(grid,index,x,y,g)
    t.prefixes.push(0)
    for (let phase=0; phase<5; ++phase) {
      guard(signal)
      const shift=2*phase-4
      const keys=demand(g,s.shape,shift,union)
      const cells=await read(keys)
      guard(signal)
      const {vol,mask,n}=gather(slots,ix,iy,g,s.shape,cells,phase,t.evictions!==0)
      let fill=0
      for (const v of cells.values()) if (v===null) ++fill
      cells.clear()
      ++t.attempts
      t.logical+=keys.length
      t.stored+=keys.length-fill
      t.fill+=fill
      let forward=null, reverse=null
      if (n) {
        const pair=directions(normalize,vol)
        forward=pair.forward
        reverse=pair.reverse
        ++t.windows
        ++t.prefixes[index]
        t.calls+=2
      } else ++t.blanks
      t.payloadBytes+=(vol?.byteLength??0)+A+(n ? 8*N : 0)
      guard(signal)
      const accepted=await write({index,x,y,shift,geometry:g.count,n,keys,fill,vol,mask,forward,reverse})
      need(accepted!==false,'consumer refused attempt')
      guard(signal)
      if (!n) break
    }
  }
  return {spec:s,totals:t}
}
