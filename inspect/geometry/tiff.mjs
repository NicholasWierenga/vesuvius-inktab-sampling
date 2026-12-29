// SPDX-License-Identifier: MIT
import {decodeLzw} from './lzw.mjs'
import {restoreFloat32} from './float.mjs'

// Fixed-profile TIFXYZ. A source owns its storage and lifetime.
const axisLimit = 1048576, stripLimit = 262144, block = 65536
const integer = Number.isSafeInteger
const SHORT = 3, LONG = 4, LONG8 = 16

function need(ok, reason) {
  if (!ok) throw new Error('TIFXYZ: ' + reason)
}
function bytes(a) {
  return a instanceof Uint8Array && a.buffer instanceof ArrayBuffer && !a.buffer.resizable
}
function data(a) {
  return new DataView(a.buffer,a.byteOffset,a.byteLength)
}

function readStep(raw) {
  need(bytes(raw) && raw.length > 0 && raw.length <= block, 'metadata size')
  const text = new TextDecoder('utf-8', {fatal:true}).decode(raw)
  const info = JSON.parse(text)
  need(info && typeof info === 'object' && !Array.isArray(info) &&
    Object.hasOwn(info,'scale'), 'missing scale')
  // Check original tokens too. JSON.parse alone loses duplicate keys.
  const scopes = []
  for (const token of text.matchAll(/[{}]|"(?:[^"\\]|\\.)*"/g)) {
    const s = token[0]
    if (s === '{') scopes.push(new Set())
    else if (s === '}') scopes.pop()
    else {
      const value = JSON.parse(s)
      let p = token.index+s.length
      while (p < text.length && /\s/.test(text[p])) p++
      if (text[p] === ':') {
        const names = scopes.at(-1)
        need(!names.has(value), 'duplicate metadata key')
        need(!/mask/i.test(value), 'mask dependency')
        names.add(value)
      } else need(!/^\s*mask\s*$|mask\.(?:tiff?|png|jpe?g|bmp|npy|zarr)\b/i.test(value), 'mask reference')
    }
  }
  let scale = info.scale
  if (Array.isArray(scale)) {
    need(scale.length === 2 && scale[0] === scale[1], 'expected isotropic scale')
    scale = scale[0]
  }
  need(typeof scale === 'number' && scale > 0, 'scale must be numeric')
  const step = 1/scale
  need(integer(step) && step >= 1 && step <= 64, 'expected integral pitch in 1..64')
  return step
}

function indexPlane(source) {
  const length = source.size
  need(integer(length) && length >= 8 && typeof source.read === 'function', 'source')
  const read = source.read.bind(source)
  function inside(offset, size) {
    need(integer(offset) && offset >= 0 && integer(size) && size > 0 &&
      offset <= length-size, 'range outside file')
  }
  function range(offset, size) {
    inside(offset,size)
    need(size <= block, 'range budget')
    const a = read(offset,size)
    need(bytes(a) && a.length === size, 'short or invalid range')
    return data(a)
  }
  const pre = range(0,8)
  const order = pre.getUint16(0)
  const le = order === 0x4949
  need(le || order === 0x4d4d, 'byte order')
  const version = pre.getUint16(2,le), big = version === 43
  need(big || (version === 42 && length <= 2**32), 'TIFF version or classic extent')
  const slot = big ? 8 : 4, prefix = big ? 8 : 2, entry = big ? 20 : 12
  function number(v,p,width) {
    if (width === 2) return v.getUint16(p,le)
    if (width === 4) return v.getUint32(p,le)
    const u = v.getBigUint64(p,le)
    need(u <= 9007199254740991n, 'unsafe BigTIFF integer')
    return Number(u)
  }
  if (big) need(pre.getUint16(4,le) === 8 && pre.getUint16(6,le) === 0, 'BigTIFF header')
  const directory = big ? number(range(8,8),0,8) : number(pre,4,4)
  const header = big ? 16 : 8
  need(directory >= header, 'directory in header')
  const n = number(range(directory,prefix),0,prefix)
  need(n > 0 && n <= 256, 'directory size')
  const bodySize = n*entry+slot
  inside(directory,prefix+bodySize)
  // Keep the directory safe from a range provider that recycles a buffer.
  const body = range(directory+prefix,bodySize)
  const v = data(Uint8Array.from(new Uint8Array(body.buffer,body.byteOffset,bodySize)))
  need(number(v,n*entry,slot) === 0, 'multiple images')
  const regions = [[0,header],[directory,directory+prefix+bodySize]]
  const fields = new Map()
  const descriptions = [269,270,271,272,285,305,306,315,316,33432]
  const sizes = {2:1,3:2,4:4,5:8,16:8}
  for (let i=0;i<n;i++) {
    const p = i*entry, tag = number(v,p,2), type = number(v,p+2,2)
    const count = number(v,p+4,slot), width = sizes[type]
    need(!fields.has(tag), 'duplicate TIFF tag')
    need(width && (type !== LONG8 || big) && count >= 1 &&
      count <= stripLimit, 'field type or count')
    if (tag === 324 || tag === 325) {
      need(big && le && type === LONG8 && count === 1, 'unsupported TIFF field '+tag)
    } else if (tag === 273 || tag === 279) {
      need([SHORT,LONG,LONG8].includes(type), 'strip table type')
    } else if (descriptions.includes(tag)) {
      need(type === 2 && count <= block, 'description format')
    } else if (tag === 282 || tag === 283) {
      need(type === 5 && count === 1, 'resolution format')
    } else if (tag === 297) {
      need(type === SHORT && count === 2, 'page number')
    } else {
      const dim = [256,257,278,322,323,32997,32998].includes(tag)
      const attr = [255,258,259,262,266,274,277,284,296,317,339].includes(tag)
      need(count === 1 && ((dim && [SHORT,LONG].includes(type)) ||
        (attr && type === SHORT) || (tag === 254 && type === LONG)), 'unsupported TIFF field '+tag)
    }
    const size = width*count, pos = p+entry-slot
    const offset = size > slot ? number(v,pos,slot) : null
    if (offset !== null) {
      inside(offset,size)
      regions.push([offset,offset+size])
    }
    fields.set(tag,{width,count,pos,offset})
  }
  regions.sort((a,b) => a[0]-b[0])
  for (let i=1;i<regions.length;i++)
    need(regions[i-1][1] <= regions[i][0], 'overlapping TIFF metadata')

  function scalar(tag, defaultValue) {
    const field = fields.get(tag)
    if (field) return number(v,field.pos,field.width)
    need(defaultValue !== undefined, 'missing tag '+tag)
    return defaultValue
  }
  if (fields.has(297)) {
    const pos = fields.get(297).pos
    need(number(v,pos,2) === 0 && number(v,pos+2,2) <= 1, 'page index')
  }
  need(scalar(254,0) === 0 && scalar(255,1) === 1 &&
    scalar(32997,1) === 1 && scalar(32998,1) === 1, 'subimage or volume')
  need(scalar(258) === 32 && scalar(339) === 3 && scalar(262) === 1 &&
    scalar(277,1) === 1 && [1,2].includes(scalar(284,1)), 'expected one BlackIsZero Float32 plane')
  need(scalar(274,1) === 1 && scalar(266,1) === 1, 'orientation or fill order')
  need([1,2,3].includes(scalar(296,1)), 'resolution unit')
  const w = scalar(256), h = scalar(257), rows = Math.min(h,scalar(278,h))
  need(w >= 2 && w <= axisLimit && h >= 2 && h <= axisLimit && rows > 0, 'grid extent')
  // A tiled profile is independent of all strip tags, including RowsPerStrip.
  if ([322,323,324,325].some(tag => fields.has(tag))) {
    need(big && le && [322,323,324,325].every(tag => fields.has(tag)) &&
      ![273,278,279].some(tag => fields.has(tag)), 'mixed or incomplete tile layout')
    need(scalar(259,1) === 5 && scalar(317,1) === 3 &&
      scalar(284,1) === 1, 'expected single-channel LZW with floating predictor')
    const tileWidth = scalar(322), tileHeight = scalar(323)
    need(tileWidth >= w && tileHeight >= h && tileWidth <= 1024 && tileHeight <= 1024 &&
      tileWidth%16 === 0 && tileHeight%16 === 0, 'expected one bounded padded tile')
    const start = scalar(324), packedBytes = scalar(325), tileBytes = 4*tileWidth*tileHeight
    need(packedBytes > 0 && packedBytes <= 8*1024*1024, 'packed tile budget')
    inside(start,packedBytes)
    for (const [a,b] of regions)
      need(start >= b || start+packedBytes <= a, 'tile overlaps metadata')

    // Tile padding participates in prediction but is outside the logical grid.
    let tile
    function unpack() {
      const packed = new Uint8Array(packedBytes)
      for (let p=0;p<packed.length;p+=block) {
        const v = range(start+p,Math.min(block,packed.length-p))
        packed.set(new Uint8Array(v.buffer,v.byteOffset,v.byteLength),p)
      }
      const restored = restoreFloat32(decodeLzw(packed,tileBytes),tileWidth,tileHeight)
      return data(restored)
    }
    function copy(out,axis,left,top,width,height) {
      tile ??= unpack()
      for (let y=0;y<height;y++) {
        let pos = 4*((top+y)*tileWidth+left)
        let dest = 12*y*width+4*axis
        for (let x=0;x<width;x++,pos+=4,dest+=12)
          out.setUint32(dest,tile.getUint32(pos,true),true)
      }
    }
    return {w,h,copy,description:Object.freeze({
      version,littleEndian:le,tiled:true,tileWidth,tileHeight,
      tiles:1,compression:5,predictor:3,packedBytes,tileBytes
    })}
  }
  need(scalar(259,1) === 1 && scalar(317,1) === 1, 'compression or predictor')
  const strips = Math.ceil(h/rows)
  need(strips <= stripLimit, 'strip limit')
  function table(tag) {
    const f = fields.get(tag)
    need(f?.count === strips, 'strip table count')
    const values = new Float64Array(strips)
    const batch = block/f.width
    for (let first=0;first<strips;first+=batch) {
      const amount = Math.min(batch,strips-first)
      const inline = f.offset === null
      const src = inline ? v : range(f.offset+first*f.width,amount*f.width)
      for (let j=0;j<amount;j++)
        values[first+j] = number(src,(inline ? f.pos : 0)+j*f.width,f.width)
    }
    return values
  }
  const offsets = table(273), counts = table(279)
  const physical = new Uint32Array(strips)
  for (let i=0;i<strips;i++) {
    need(counts[i] === 4*w*Math.min(rows,h-i*rows), 'strip length')
    inside(offsets[i],counts[i])
    physical[i] = i
  }
  physical.sort((a,b) => offsets[a]-offsets[b])
  let previous = 0, m = 0
  for (const i of physical) {
    const start = offsets[i], end = start+counts[i]
    while (m < regions.length && regions[m][1] <= start) m++
    need(previous <= start && (m === regions.length || regions[m][0] >= end),
      'overlapping strip')
    previous = end
  }
  function copy(out, axis, left, top, width, height) {
    const stride = 4*w
    for (let row=0;row<height;row++) {
      const y = top+row
      const start = offsets[Math.floor(y/rows)] + (y%rows)*stride + left*4
      let dst = 12*row*width+4*axis
      for (let col=0;col<width;col+=block/4) {
        const amount = Math.min(block/4,width-col)
        const words = range(start+col*4,4*amount)
        for (let i=0;i<amount;i++,dst+=12) out.setUint32(dst,words.getUint32(i*4,le),true)
      }
    }
  }
  return {w,h,copy,description:Object.freeze({version,littleEndian:le,rowsPerStrip:rows,strips})}
}

function validateCrop(values) {
  for (let at=0;at<values.byteLength;at+=12) {
    let positive = 0, negative = 0, missing = 0
    for (let p=at;p<at+12;p+=4) {
      const v = values.getFloat32(p,true)
      if (Number.isNaN(v)) missing++
      else {
        need(Math.abs(v) <= 262144, 'coordinate range')
        if (v > 0) positive++
        if (v < 0) negative++
      }
    }
    need(positive === 3 || missing === 3 ||
      (missing === 0 && positive === 0 && negative > 0), 'ambiguous coordinate triple')
  }
}

/** Caller supplies stationary sources and has independently excluded masks. */
export function createKnotReader(sources, metaBytes) {
  need(Array.isArray(sources) && sources.length === 3, 'expected XYZ sources')
  const step = readStep(metaBytes)
  const indexed = Array.from(sources,indexPlane)
  const {w,h} = indexed[0]
  need(indexed.every(a => a.w === w && a.h === h), 'different plane dimensions')
  const W = 1+(w-1)*step, H = 1+(h-1)*step
  const planes = Object.freeze(indexed.map(a => a.description))
  function readKnotRectangle(left,top,width,height) {
    need([left,top,width,height].every(integer) && left >= 0 && top >= 0 &&
      width > 0 && height > 0 && left <= w-width && top <= h-height &&
      width*height <= 1048576 && height <= 16384, 'rectangle outside grid or budget')
    const xyz = new Uint8Array(12*width*height), out = data(xyz)
    indexed.forEach((plane,i) => plane.copy(out,i,left,top,width,height))
    validateCrop(out)
    return xyz
  }
  return Object.freeze({w,h,step,W,H,planes,readKnotRectangle})
}
