// SPDX-License-Identifier: MIT
// Regional 17-layer sampling on a trusted, stationary exact InkTab source.
import {planChunks} from './planner.mjs'

function need(ok, why) {
  if (!ok) throw Error(why)
}
function bytes(b) {
  return b instanceof Uint8Array && b.buffer instanceof ArrayBuffer && !b.buffer.resizable
}
const int = Number.isSafeInteger
function layout(input) {
  const {w,h,left,top,cropW,cropH,step,shape,sign,k,origins} = input
  need([w,h,left,top,cropW,cropH,w*h].every(int) &&
       Math.min(cropW,cropH) >= 2 && cropW*cropH <= 1048576 &&
       Math.min(left,top) >= 0 && left+cropW <= w && top+cropH <= h &&
       int(step) && step >= 1 && step <= 64, 'knot extent or pitch')
  need(Array.isArray(shape) && shape.length === 3 &&
       Array.from(shape).every(d => int(d) && d >= 1 && d <= 262144), 'volume shape')
  need([1,5,7].includes(k) && [1,-1].includes(sign), 'preset or sign')
  const W = 1+Math.round((w-1)*step), H = 1+Math.round((h-1)*step)
  need(Math.max(W,H) <= 2147483647 && Array.isArray(origins) &&
       origins.length >= 1 && origins.length <= 64, 'chart or selection extent')
  const halo = 1 + Math.ceil(3*Math.max(.8,8/step))
  function axis(q,full,n,start,length) {
    const end = Math.max(0,full-256)
    need(int(q) && q >= 0 && q <= end && (q===end || q%128===0), 'not a parent origin')
    const cell = p => Math.min(n-2,Math.floor(p/step))
    const a = Math.max(0,cell(q)-halo)
    const b = Math.min(n-1,cell(Math.min(full-1,q+255))+1+halo)
    need(start <= a && start+length > b, 'incomplete normal halo')
  }
  const selected = []
  for (const pair of origins) {
    need(Array.isArray(pair) && pair.length === 2, 'origin pair')
    const [x,y] = pair
    axis(x,W,w,left,cropW)
    axis(y,H,h,top,cropH)
    const last = selected.at(-1)
    need(!last || y>last[1] || (y===last[1] && x>last[0]), 'ordered unique origins')
    selected.push(Object.freeze([x,y]))
  }
  return Object.freeze({w,h,left,top,cropW,cropH,step,shape:Object.freeze([...shape]),sign,k,
    origins:Object.freeze(selected),W,H,halo})
}

/** Minimal knot rectangle and every parent origin touching a half-open target.
 *  The clamped last origin can contribute in addition to the last regular one.
 */
export function region({w,h,step,shape,sign,k},{x,y,width,height}) {
  need([w,h,w*h,step].every(int) && Math.min(w,h)>=2 && step>=1 && step<=64,'parent')
  const halo=1+Math.ceil(3*Math.max(.8,8/step))
  function axis(n,q,size) {
    const full=1+(n-1)*step
    need(full<=2147483647 && [q,size,q+size].every(int) && q>=0 && size>=1 &&
         q+size<=full,'target outside parent')
    const last=Math.max(0,full-256), list=[]
    const start=Math.max(0,128*(Math.floor((q-256)/128)+1))
    for (let p=start; p<last && p<q+size; p+=128) {
      need(list.length<64,'too many origins')
      list.push(p)
    }
    if (last+256>q && last<q+size) list.push(last)
    need(list.length>0 && list.length<=64,'origin extent')
    const cell=p=>Math.min(n-2,Math.floor(p/step))
    const lo=Math.max(0,cell(list[0])-halo)
    const hi=Math.min(n,cell(Math.min(full-1,list.at(-1)+255))+2+halo)
    return {list,lo,size:hi-lo}
  }
  const col=axis(w,x,width), row=axis(h,y,height)
  need(col.list.length*row.list.length<=64,'too many origins')
  return layout({w,h,step,sign,k,shape,left:col.lo,top:row.lo,cropW:col.size,cropH:row.size,
    origins:row.list.flatMap(b=>col.list.map(a=>[a,b]))})
}

/** Convenience for an existing, unedited Sheet with the parent sign already set.
 *  P arrays carry the constructor's invalid knots, not original input file bytes.
 */
export function fromSheet(sheet,shape,target,k) {
  const {w,h,step,sign,P}=sheet
  const spec=region({w,h,step,sign,k,shape},target)
  need(sheet.W===spec.W && sheet.H===spec.H && Array.isArray(P) && P.length===3,'sheet layout')
  const {left,top,cropW,cropH}=spec
  const xyz=new Uint8Array(cropW*cropH*12), out=new DataView(xyz.buffer)
  for (let c=0;c<3;++c) {
    const plane=P[c]
    need(plane instanceof Float32Array && plane.length===w*h,'sheet component')
    for (let y=0;y<cropH;++y) for (let x=0;x<cropW;++x)
      out.setFloat32((y*cropW+x)*12+c*4,plane[(y+top)*w+x+left],true)
  }
  return {spec,xyz}
}

function planes(xyz, n) {
  const interleaved = !Array.isArray(xyz)
  const parts = interleaved ? [xyz] : xyz
  need(parts.length === (interleaved ? 1 : 3), 'expected one interleaved or three planar inputs')
  const views = Array.from(parts, a => {
    need(bytes(a) && a.length === n*(interleaved?12:4), 'expected cropped Float32 bytes')
    return new DataView(a.buffer,a.byteOffset,a.byteLength)
  })
  return [0,1,2].map(axis => {
    const v = views[interleaved?0:axis], a = new Float32Array(n)
    for (let i=0; i<n; ++i) {
      const value = v.getFloat32(4*(interleaved ? 3*i+axis : i),true)
      need(Number.isNaN(value) || Math.abs(value)<=262144, 'unsupported coordinate')
      a[i] = value
    }
    return a
  })
}

function setup(C,spec,xyz) {
  need(C?.TILE===256 && typeof C.Sheet==='function' && typeof C._normalise==='function','core API')
  const s=layout(spec), abc=planes(xyz,s.cropW*s.cropH)
  const local=new C.Sheet('operator',...abc,s.cropW,s.cropH,s.step)
  local.sign=s.sign
  return {s,local,normalize:C._normalise}
}

const AREA = 256*256, SIZE = 17*AREA
const blockId = (z,y,x) => ((z*4096)+y)*4096+x

function project(local,s,x,y) {
  const {w,h,W,H,cropW,left,top,step,sign}=s
  const pt=new Float32Array(6*AREA), valid=new Uint8Array(AREA)
  const [px,py,pz]=local.P, [nx,ny,nz]=local.N
  let count=0,lowX=Infinity,highX=-Infinity,lowY=Infinity,highY=-Infinity
  let lowZ=Infinity, highZ=-Infinity
  function dot(a,t,r,q,b,c,d,e) {
    return a[t]*b+a[t+1]*c+a[r]*d+a[q]*e
  }
  for (let dy=0;dy<256 && y+dy<H;++dy) {
    const v=(y+dy)/step, row=Math.min(h-2,Math.floor(v)), fy=v-row
    const base=(row-top)*cropW-left
    for (let dx=0;dx<256 && x+dx<W;++dx) {
      const u=(x+dx)/step, col=Math.min(w-2,Math.floor(u)), fx=u-col
      const i=base+col, j=i+cropW
      const b=(1-fx)*(1-fy), c=fx*(1-fy), d=(1-fx)*fy, e=fx*fy
      const X=dot(px,i,j,j+1,b,c,d,e)
      if (Number.isNaN(X)) continue // zero-weight invalid corners still participate
      const p=dy*256+dx, t=p*6
      pt[t]=X
      pt[t+1]=dot(py,i,j,j+1,b,c,d,e)
      pt[t+2]=dot(pz,i,j,j+1,b,c,d,e)
      pt[t+3]=sign*dot(nx,i,j,j+1,b,c,d,e)
      pt[t+4]=sign*dot(ny,i,j,j+1,b,c,d,e)
      pt[t+5]=sign*dot(nz,i,j,j+1,b,c,d,e)
      for (let f=t;f<t+6;++f) need(Number.isFinite(pt[f]),'active ray')
      valid[p]=1; ++count
      const mx=15*Math.abs(pt[t+3])+5,my=15*Math.abs(pt[t+4])+5,mz=15*Math.abs(pt[t+5])+5
      lowX=Math.min(lowX,pt[t]-mx);highX=Math.max(highX,pt[t]+mx)
      lowY=Math.min(lowY,pt[t+1]-my);highY=Math.max(highY,pt[t+1]+my)
      lowZ=Math.min(lowZ,pt[t+2]-mz);highZ=Math.max(highZ,pt[t+2]+mz)
    }
  }
  const width=(a,b)=>Math.floor(b/64)-Math.floor(a/64)+1
  const nX=width(lowX,highX),nY=width(lowY,highY)
  need(!count || (nX<=4096 && nY<=4096),'ambiguous packed key')
  const compact=!count || nX*nY*width(lowZ,highZ)<=1024
  return {pt,valid,count,compact}
}

// Bound the planner before the reader constructs a potentially large Map.
// For compact windows no scan is necessary. Otherwise every reached sample
// has an in-bounds floor donor (lower fringe clamped to zero), and at most
// 7 adjacent blocks beyond that anchor. More than 128 distinct anchors
// would necessarily exceed the same exact burst limit.
function boundAnchors(g,shape,shift) {
  if (g.compact) return
  const a=new Set(), {valid,pt}=g
  const [D,H,W]=shape
  for (let p=0;p<AREA;++p) if (valid[p]) {
    const i=6*p
    for (let t=shift-8;t<=shift+8;++t) {
      const x=pt[i]+t*pt[i+3],y=pt[i+1]+t*pt[i+4],z=pt[i+2]+t*pt[i+5]
      if (x<=-1 || y<=-1 || z<=-1 || x>=W || y>=H || z>=D) continue
      a.add(blockId(Math.max(0,z>>6),Math.max(0,y>>6),Math.max(0,x>>6)))
      need(a.size<=128,'exact burst exceeds anchor bound')
    }
  }
}

// Return the original reader's exact ordered key set, including fill.
function addresses(g,shape,shift,seen) {
  if (!g.count) return []
  boundAnchors(g,shape,shift)
  const r=planChunks({pt:g.pt,mask:g.valid,S:256,D:17,shift,shape})
  need(r.invalid===0 && r.keys.size<=128,'exact geometry or burst')
  for (const [id,key] of r.keys) {
    need(key.length===3 && key.every((q,i)=>int(q) && q>=0 && q*64<shape[i]) &&
         blockId(...key)===id,'address outside volume')
    seen.set(id,Object.freeze(key))
    need(seen.size<=4096,'union limit')
  }
  return [...r.keys.values()]
}

function mix(a,b,t) { return (1-t)*a+t*b }
function blend(a,b,c,d,e,f,g,h,x,y,z) {
  const low=mix(mix(a,b,x),mix(c,d,x),y)
  const high=mix(mix(e,f,x),mix(g,h,x),y)
  return Math.round(mix(low,high,z))
}

// Called only for the first 17 planes or the next two incoming planes.
// cells is fresh for the entire 17-plane request each time. It is never a
// cross-arm map. Declared empty is null, absent in-bounds donor is an error.
function append(g,shape,cells,shift,previous) {
  const mask=new Uint8Array(AREA)
  if (!g.count) return {n:0,mask,vol:null}
  const vol=new Uint8Array(SIZE)
  const active=previous ? previous.active : new Uint32Array(AREA)
  if (previous) {
    need(previous.shift+2===shift && previous.n>0,'shift order')
    vol.set(previous.tail)
  }
  const [D,H,W]=shape, {pt,valid}=g
  let last=-1, block, n=0
  function cube(x,y,z) {
    const k=blockId(z>>6,y>>6,x>>6)
    if (k!==last) {
      last=k;block=cells.get(k)
      need(block!==undefined,'absent donor')
    }
    return block
  }
  function at(x,y,z) {
    if(x<0 || y<0 || z<0 || x>=W || y>=H || z>=D) return 0
    const a=cube(x,y,z)
    return a===null ? 0 : a[(x&63)+64*(y&63)+4096*(z&63)]
  }
  const first=previous ? 15 : 0
  for (let p=0;p<AREA;++p) {
    if (!valid[p]) continue
    let bits=active[p]>>>2
    const t=p*6
    for (let i=first;i<17;++i) {
      const offset=i-8+shift
      const x=pt[t]+offset*pt[t+3],y=pt[t+1]+offset*pt[t+4],z=pt[t+2]+offset*pt[t+5]
      if(x<=-1 || y<=-1 || z<=-1 || x>=W || y>=H || z>=D) continue
      const u=Math.floor(x),v=Math.floor(y),w=Math.floor(z)
      const dx=x-u,dy=y-v,dz=z-w
      let a
      if(u>=0 && v>=0 && w>=0 && (u&63)<63 && (v&63)<63 && (w&63)<63 &&
         u+1<W && v+1<H && w+1<D) {
        const b=cube(u,v,w)
        if (b===null) continue
        const j=(u&63)+64*(v&63)+4096*(w&63)
        a=blend(b[j],b[j+1],b[j+64],b[j+65],
                b[j+4096],b[j+4097],b[j+4160],b[j+4161],dx,dy,dz)
      } else {
        a=blend(at(u,v,w),dx?at(u+1,v,w):0,
                dy?at(u,v+1,w):0,dx&&dy?at(u+1,v+1,w):0,
                dz?at(u,v,w+1):0,dx&&dz?at(u+1,v,w+1):0,
                dy&&dz?at(u,v+1,w+1):0,dx&&dy&&dz?at(u+1,v+1,w+1):0,
                dx,dy,dz)
      }
      vol[p+i*AREA]=a
      if (a) bits|=1<<i
    }
    active[p]=bits
    if (bits) {mask[p]=1; ++n}
  }
  return {n,mask,vol,active,shift}
}

function body(value,shape,z,y,x) {
  if (value===null) return null
  need(bytes(value) && value.length===262144,'missing or malformed block')
  const a=Uint8Array.from(value)
  const depth=shape[0]-64*z, height=shape[1]-64*y, width=shape[2]-64*x
  if (Math.min(depth,height,width)<64) for (let p=0; p<a.length; ++p) {
    if (a[p]) need((p>>12)<depth && ((p>>6)&63)<height && (p&63)<width,'nonzero padding')
  }
  return a
}

function guard(signal) {
  if (signal?.aborted) throw signal.reason ?? Error('aborted')
}

// Yield only the geometry for the current origin. The observer receives copies.
function* regions(ctx,grid,signal) {
  for (const [index,[x,y]] of ctx.s.origins.entries()) {
    guard(signal)
    const g=project(ctx.local,ctx.s,x,y)
    if (grid) {
      const done=grid({index,x,y,count:g.count,pt:g.pt.slice(),valid:g.valid.slice()})
      if (done!==undefined) {
        Promise.resolve(done).catch(()=>{})
        throw Error('grid observer must be synchronous and return nothing')
      }
    }
    yield {index,x,y,g}
  }
}

/** Potential addresses for every shift. No CT reads. Do not assume all will be reached. */
export function plan(C,{spec,xyz,grid,signal}) {
  guard(signal)
  const ctx=setup(C,spec,xyz), {s}=ctx, seen=new Map(), windows=[]
  for (const {index,x,y,g} of regions(ctx,grid,signal)) {
    for (let shift=1-s.k; shift<s.k; shift+=2) {
      guard(signal)
      const keys=addresses(g,s.shape,shift,seen)
      windows.push({index,x,y,shift,keys})
    }
  }
  return {spec:s,windows,keys:[...seen.values()].sort((a,b)=>a[0]-b[0] || a[1]-b[1] || a[2]-b[2])}
}

// One settled burst at a time. Validate every newly decoded block before retention.
// The cache stores admitted bytes only. A hit cannot create an unrequested cell.
function provider(shape,read,cap,stats,signal) {
  const cache=new Map()
  return async keys=>{
    const pending=[]
    try {
      for (const key of keys) {
        guard(signal)
        const id=blockId(...key)
        if (cache.has(id)) {
          ++stats.hits
          pending.push(cache.get(id))
        } else {
          ++stats.blocks
          // Copy direct bytes now. A promised body must be stable through settlement.
          const value=read(...key)
          const admit=v=>body(v,shape,...key)
          pending.push(typeof value?.then==='function'
            ? Promise.resolve(value).then(admit) : admit(value))
        }
      }
      const values=await Promise.all(pending)
      guard(signal)
      const cells=new Map()
      for (let i=0;i<keys.length;++i) {
        const id=blockId(...keys[i]), data=values[i]
        if (!cache.has(id)) {
          if (data===null) ++stats.providersEmpty
          else ++stats.providersStored
        }
        cells.set(id,data)
      }
      // Commit in key order, independent of completion order or synchronous hits.
      if (cap) for (const [id,data] of cells) {
        cache.delete(id)
        if (cache.size===cap) {
          cache.delete(cache.keys().next().value)
          ++stats.evictions
        }
        cache.set(id,data)
        stats.peak=Math.max(stats.peak,cache.size)
      }
      return cells
    } catch (err) {
      await Promise.allSettled(pending)
      throw err
    }
  }
}

/** Write one complete attempt and await its consumption before any next request.
 *  Inputs: immutable cropped coordinates and verified ZYX blocks, null only for known fill.
 *  Output: owned arrays, both orders together, or null directions on the terminal blank.
 */
export async function sample(C,{spec,xyz,chunk,write,cacheBlocks=0,signal,grid}) {
  guard(signal)
  need(typeof chunk==='function' && typeof write==='function','expected chunk and write callbacks')
  need(int(cacheBlocks) && cacheBlocks>=0 && cacheBlocks<=384,'cache capacity')
  const ctx=setup(C,spec,xyz), {s,normalize}=ctx, seen=new Map()
  const t={attempts:0,windows:0,calls:0,blanks:0,prefixes:[],logical:0,
           outside:0,stored:0,fill:0,payloadBytes:0,
           blocks:0,hits:0,evictions:0,providersStored:0,providersEmpty:0,peak:0}
  const read=provider(s.shape,chunk,cacheBlocks,t,signal)
  for (const {index,x,y,g} of regions(ctx,grid,signal)) {
    t.prefixes.push(0)
    let previous=null
    for (let shift=1-s.k; shift<s.k; shift+=2) {
      guard(signal)
      const keys=addresses(g,s.shape,shift,seen)
      const cells=await read(keys)
      guard(signal)
      const {vol,mask,n,active}=append(g,s.shape,cells,shift,previous)
      let fill=0, forward=null, reverse=null
      for (const value of cells.values()) if (value===null) ++fill
      cells.clear()
      ++t.attempts
      t.logical+=keys.length
      t.stored+=keys.length-fill
      t.fill+=fill
      if (n) {
        ++t.windows
        ++t.prefixes[index]
        t.calls+=2
        // The normalizer depends on a histogram. Depth reversal permutes its output.
        forward=normalize(vol)
        need(forward instanceof Float32Array && forward.length===SIZE,'normalized shape')
        for (let i=0;i<SIZE;++i) need(Number.isFinite(forward[i]),'nonfinite input')
        reverse=new Float32Array(SIZE)
        for (let d=0;d<17;++d)
          reverse.set(forward.subarray(d*AREA,(d+1)*AREA),(16-d)*AREA)
      } else ++t.blanks
      // Keep the overlap private even if the sink transfers or recycles every array.
      previous=n && shift+2<s.k ? {tail:vol.slice(2*AREA),active,shift,n} : null
      t.payloadBytes+=(vol?.byteLength??0)+mask.byteLength+(n?2*forward.byteLength:0)
      guard(signal)
      const accepted=await write({index,x,y,shift,geometry:g.count,n,keys,fill,vol,mask,forward,reverse})
      need(accepted!==false,'consumer refused attempt')
      guard(signal)
      if (!n) break
    }
  }
  return {spec:s,totals:t}
}
