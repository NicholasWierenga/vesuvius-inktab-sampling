// SPDX-License-Identifier: MIT
// Prospective local qualification only. Creates a new private fixture with
// original analytical point coordinates and a compact two-cube CT source.
import {createHash} from 'node:crypto'
import {mkdirSync, writeFileSync, realpathSync} from 'node:fs'
import {dirname, join, resolve} from 'node:path'
import {crc32} from 'node:zlib'
import {reference} from './reference.mjs'

const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const json=a=>Buffer.from(JSON.stringify(a)+'\n')

function tiff(a,w,h) {
  // One top-left float32 strip, little-endian classic TIFF.
  const tags=[[256,4,w],[257,4,h],[258,3,32],[259,3,1],[262,3,1],[273,4,0],
              [274,3,1],[277,3,1],[278,4,h],[279,4,a.byteLength],[284,3,1],[339,3,3]]
  const pos=8+2+12*tags.length+4
  const out=Buffer.alloc(pos+a.byteLength)
  out.write('II')
  out.writeUInt16LE(42,2)
  out.writeUInt32LE(8,4)
  out.writeUInt16LE(tags.length,8)
  tags.forEach(([id,type,value],i)=>{
    const o=10+12*i
    out.writeUInt16LE(id,o)
    out.writeUInt16LE(type,o+2)
    out.writeUInt32LE(1,o+4)
    out.writeUInt32LE(id===273 ? pos : value,o+8)
  })
  out.set(new Uint8Array(a.buffer,a.byteOffset,a.byteLength),pos)
  return out
}

export async function fixture(C,root) {
  if (resolve(root)!==root || realpathSync.native(dirname(root))!==dirname(root))
    throw Error('fresh absolute path required')
  mkdirSync(root,{mode:0o700})
  mkdirSync(join(root,'mesh'),{mode:0o700})
  function save(name,bytes) {
    writeFileSync(join(root,name),bytes,{flag:'wx',mode:0o600})
    return sha(bytes)
  }
  const w=15,h=15,x=102,y=106,width=67,height=67,n=w*h
  const reg={w,h,x,y,width,height,step:20,sign:1}
  const a=[0,1,2].map(()=>new Float32Array(n))
  const xyz=Buffer.alloc(n*12)
  for (let r=0;r<h;r++) for (let c=0;c<w;c++) {
    const i=r*w+c
    const p=(r===6 && c===6) ? [-1,-1,-1] :
      [43+3*c+r/4,12+2.5*r,16+((c-7)**2+(r-7)**2)/8]
    p.forEach((v,d)=>{a[d][i]=v; xyz.writeFloatLE(v,12*i+4*d)})
  }
  const pins={'meta.json':save('mesh/meta.json',json({scale:[0.05,0.05],name:'Generated'}))}
  for (const [i,f] of ['x.tif','y.tif','z.tif'].entries())
    pins[f]=save('mesh/'+f,tiff(a[i],w,h))
  const meshRequest=save('request.json',json({kind:'mesh',...reg,sha256:pins}))
  const source={...reg,left:0,top:0,cropW:w,cropH:h}
  const xyzRequest=save('xyz.json',json({kind:'xyz',...source,sha256:save('xyz.f32',xyz)}))

  const shape=[64,64,128], cubes=[0,1].map(b=>{
    const body=Buffer.alloc(64**3)
    for (let i=0;i<body.length;i++) {
      const X=64*b+(i&63), Y=(i>>6)&63, Z=i>>12
      body[i]=1+((X*17+Y*11+Z*5+X*Z)%251)
    }
    save(b+'.u8',body)
    return body
  })
  const manifest=save('blocks.txt',Buffer.from('0 0 0 0.u8\n0 0 1 1.u8\n'))
  save('missing.txt',Buffer.from('0 0 0 0.u8\n'))
  const used=new Set()
  const sheet=new C.Sheet('generated',...a,w,h,20)
  sheet.sign=1
  const out=await sheet.tile({shape,chunk(z,y,x) {
    if (z!==0 || y!==0 || ![0,1].includes(x)) throw Error('unexpected generated donor')
    used.add(x)
    return cubes[x]
  }},x,y,width,17,0)
  const rays=reference(C,{...source,xyz})
  if (used.size!==2 || rays.geometry!==out.n || !out.n || out.n>=width*height)
    throw Error('unexercised generated boundary')
  const bytes=Buffer.alloc(32+18*width*height)
  bytes.write('ITD1')
  for (const [i,v] of [width,height,x,y].entries()) bytes.writeUInt32LE(v,4+4*i)
  bytes[20]=1
  bytes[22]=17
  bytes.writeUInt32LE(out.n,24)
  bytes.set(out.mask,32)
  bytes.set(out.vol,32+width*height)
  bytes.writeUInt32LE(crc32(bytes.subarray(32),crc32(bytes.subarray(0,28))),28)
  return {mode:'generated-only',meshRequest,xyzRequest,manifest,shape,...rays,
          expectedItdSha256:sha(bytes),expectedItdBytes:bytes.length,
          supportSha256:sha(out.mask),volSha256:sha(out.vol)}
}
