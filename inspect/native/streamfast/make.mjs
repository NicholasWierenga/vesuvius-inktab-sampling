// SPDX-License-Identifier: MIT
// Registration and source identities must arrive through a trusted controller.
// Only fixed original files are opened. No plug-in paths are read from JSON.
import {createHash} from 'node:crypto'
import {openSync,closeSync,readSync,writeSync,fstatSync,lstatSync,constants,
        realpathSync,readdirSync} from 'node:fs'
import {join,dirname,resolve,isAbsolute} from 'node:path'
import {endianness} from 'node:os'
import {compileFunction} from 'node:vm'
import {pack} from './pack.mjs'

const CORE='b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af'
const LIMIT=96*1024*1024
const members=['meta.json','x.tif','y.tif','z.tif']
const hash=b=>createHash('sha256').update(b).digest('hex')
const now=()=>process.hrtime.bigint()
const ns=(a,b)=>Number(b-a)

function need(ok,why) { if (!ok) throw Error(why) }
function canonical(path) {
  need(isAbsolute(path) && resolve(path)===path && !path.startsWith('//') &&
       !/[\x00-\x1f]/.test(path),'canonical absolute path required')
}
function read(path,pin,cap) {
  canonical(path)
  need(typeof pin==='string' && /^[a-f0-9]{64}$/.test(pin),'missing trusted hash')
  const opts={bigint:true}
  const before=lstatSync(path,opts)
  need(before.isFile() && before.size>0n && before.size<=BigInt(cap) &&
       before.nlink===1n && realpathSync.native(path)===path,'input profile')
  const verify=s=>need(['dev','ino','nlink','size','mtimeNs','ctimeNs'].every(
    key=>before[key]===s[key]),'source changed')
  const data=Buffer.alloc(Number(before.size))
  const fd=openSync(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK)
  try {
    verify(fstatSync(fd,opts))
    for (let i=0;i<data.length;) {
      const n=readSync(fd,data,i,data.length-i,i)
      need(n>0,'short input')
      i+=n
    }
    verify(fstatSync(fd,opts))
  } finally { closeSync(fd) }
  verify(lstatSync(path,opts))
  need(hash(data)===pin,'input hash')
  return data
}

function parse(bytes) {
  const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes)
  const result=JSON.parse(text)
  need(result && typeof result==='object' && !Array.isArray(result),'expected JSON object')
  // Once syntax is validated, only a key string can be followed by a colon.
  const scopes=[]
  for (const token of text.matchAll(/"(?:[^"\\]|\\.)*"|[{}]/g)) {
    const value=token[0]
    if (value==='{') scopes.push(new Set())
    else if (value==='}') scopes.pop()
    else if (/^\s*:/.test(text.slice(token.index+value.length))) {
      const field=JSON.parse(value), keys=scopes.at(-1)
      need(keys && !keys.has(field),'duplicate key')
      keys.add(field)
    }
  }
  return result
}
function sameKeys(a,expected) {
  return a && typeof a==='object' && !Array.isArray(a) &&
    Object.keys(a).length===expected.length && expected.every(k=>Object.hasOwn(a,k))
}

function registration(req) {
  const fields=['kind','w','h','step','sign','x','y','width','height','sha256']
  const mesh=req.kind==='mesh'
  need(mesh || req.kind==='xyz','source mode')
  need(sameKeys(req,mesh ? fields : [...fields,'left','top','cropW','cropH']),'request fields')
  need(req.step===20 && req.sign===1,'pitch or orientation')
  for (const [n,p,size] of [[req.w,req.x,req.width],[req.h,req.y,req.height]]) {
    need([n,p,size].every(Number.isSafeInteger) && n>=2 && n<=1048576 && p>=0 &&
         size>=1 && size<=1536 && p+size<=1+20*(n-1),'parent or target')
  }
  if (mesh) {
    need(sameKeys(req.sha256,members) && 12*req.w*req.h<=LIMIT,'XYZ inventory')
    return {...req,left:0,top:0,cropW:req.w,cropH:req.h}
  }
  for (const [n,p,count] of [[req.w,req.left,req.cropW],[req.h,req.top,req.cropH]])
    need([p,count].every(Number.isSafeInteger) && p>=0 && count>=2 && p+count<=n,'source extent')
  need(12*req.cropW*req.cropH<=LIMIT,'XYZ cap')
  return req
}

// Use only the explicitly pinned, locally supplied exact InkCore implementation.
// Its TIFF reader is for prevalidated meshes, not arbitrary TIFF inspection.
function trustedCore(path) {
  const src=read(path,CORE,65536)
  const host=Object.create(null)
  compileFunction(src.toString('utf8'),['window','fetch','navigator'])(host,undefined,undefined)
  const C=host.InkCore
  need(C?.TILE===256 && typeof C.Sheet==='function' && typeof C.readTiff==='function','core API')
  return C
}

async function source(C,request,path) {
  canonical(path)
  const {kind,sha256,cropW,cropH}=request
  const length=12*cropW*cropH
  if (kind==='xyz') {
    const xyz=read(path,sha256,length)
    need(xyz.length===length,'wrong raw source length')
    return {xyz,sourceBytes:length}
  }
  function inventory() {
    need(lstatSync(path).isDirectory() && realpathSync.native(path)===path &&
      JSON.stringify(readdirSync(path).sort())===JSON.stringify(members),'four-file mesh only')
  }
  inventory()
  const metaBytes=read(join(path,'meta.json'),sha256['meta.json'],65536)
  const meta=parse(metaBytes)
  const pair=Array.isArray(meta.scale)
  const scale=pair ? meta.scale : [meta.scale]
  const pending=[meta]
  while (pending.length) {
    const group=pending.pop()
    for (const [name,value] of Object.entries(group)) {
      need(!/mask/i.test(name),'mask metadata unsupported')
      if (value && typeof value==='object') pending.push(value)
    }
  }
  need(scale.length===(pair ? 2 : 1) &&
    scale.every(v=>typeof v==='number' && 1/v===20),'pitch 20 only')
  const xyz=Buffer.alloc(length)
  const interleaved=new Uint32Array(xyz.buffer,xyz.byteOffset,length/4)
  let sourceBytes=metaBytes.length
  for (let axis=0;axis<3;++axis) {
    const name=members[axis+1]
    const raw=read(join(path,name),sha256[name],LIMIT-sourceBytes)
    sourceBytes+=raw.length
    need(raw.byteOffset===0 && raw.byteLength===raw.buffer.byteLength,'TIFF backing')
    const plane=await C.readTiff(raw.buffer)
    need(plane.w===cropW && plane.h===cropH && plane.data instanceof Float32Array &&
      plane.data.length===cropW*cropH,'registered TIFF dimensions')
    const bits=new Uint32Array(plane.data.buffer,plane.data.byteOffset,plane.data.length)
    for (let i=0;i<bits.length;++i) interleaved[3*i+axis]=bits[i]
  }
  inventory()
  return {xyz,sourceBytes}
}

function exclusive(path,data) {
  canonical(path)
  need(realpathSync.native(dirname(path))===dirname(path),'indirect output parent')
  const fd=openSync(path,'wx',0o600)
  try {
    for (let i=0;i<data.length;) {
      const n=writeSync(fd,data,i,data.length-i,i)
      need(n>0,'short SK20 write')
      i+=n
    }
  } finally { closeSync(fd) }
}

async function main(args) {
  const t0=now()
  need(process.platform==='linux' && endianness()==='LE' && process.versions.node==='26.13.1' &&
    process.permission && ['addons','child','worker','net'].every(k=>!process.permission.has(k)),
    'restricted little-endian Linux Node 26.13.1 required')
  const [mode,corePath,record,pin,input,dest]=args
  if (mode==='fixture' && args.length===3) {
    const {fixture}=await import('./fixture.mjs')
    return fixture(trustedCore(corePath),record)
  }
  if (mode==='check' && args.length===2) {
    const {check}=await import('./check.mjs')
    const {reference}=await import('./reference.mjs')
    return check(trustedCore(corePath),pack,reference)
  }
  need((mode==='pack' && args.length===6) ||
       (mode==='reference' && args.length===5),'usage: pack|reference CORE REQUEST PIN SOURCE [OUT]')
  const req=registration(parse(read(record,pin,16384)))
  const C=trustedCore(corePath), t1=now()
  const {xyz,sourceBytes}=await source(C,req,input)
  const t2=now()
  const params={...req,xyz}
  const common={mode,requestSha256:pin,sourceBytes,xyzBytes:xyz.length,step:20,sign:1,
    width:req.width,height:req.height,x:req.x,y:req.y,
    fullSource:req.left===0 && req.top===0 && req.w===req.cropW && req.h===req.cropH}
  if (mode==='reference') {
    const {reference}=await import('./reference.mjs')
    return {...common,...reference(C,params)}
  }
  const grid=pack(C,params)
  const t3=now()
  const sha256=hash(grid)
  exclusive(dest,grid)
  const t4=now()
  return {...common,format:'SK20',bytes:grid.length,sha256,
    registrationAndCoreNs:ns(t0,t1),readAndDecodeNs:ns(t1,t2),
    sheetAndPackNs:ns(t2,t3),hashWriteCloseNs:ns(t3,t4),totalNs:ns(t0,t4)}
}

try {
  const report=await main(process.argv.slice(2))
  process.stdout.write(JSON.stringify(report)+'\n')
} catch (error) {
  process.exitCode=2
  process.stderr.write('SK20 preparation refused: '+(error.code || error.name || 'failure')+'\n')
}
