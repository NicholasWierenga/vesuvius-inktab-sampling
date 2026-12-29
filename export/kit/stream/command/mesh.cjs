'use strict'

// Stationary unmasked input. Classic II, one uncompressed BlackIsZero
// Float32 image per axis. Each strip holds a whole number of rows.
const fs = require('node:fs')
const path = require('node:path')
const nodes = 1048576, overhead = 65536
function need(ok, reason) {
  if (!ok) throw new Error(reason)
}

function read(root, name, limit) {
  const file = path.join(root, name)
  const stat = () => fs.lstatSync(file, {bigint:true})
  const before = stat()
  need(before.isFile() && before.nlink === 1n && before.size > 0n &&
    before.size <= BigInt(limit) && fs.realpathSync.native(file) === file, 'Unsupported mesh file')
  const same = s => need(s.isFile() && s.nlink === 1n &&
    s.dev === before.dev && s.ino === before.ino && s.size === before.size &&
    s.mtimeNs === before.mtimeNs && s.ctimeNs === before.ctimeNs, 'Mesh changed')
  const fd = fs.openSync(file, fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0))
  try {
    same(fs.fstatSync(fd, {bigint:true}))
    const data = new Uint8Array(Number(before.size))
    for (let pos = 0; pos < data.length;) {
      const got = fs.readSync(fd, data, pos, data.length-pos, pos)
      need(got > 0, 'Short mesh read')
      pos += got
    }
    same(fs.fstatSync(fd, {bigint:true}))
    same(stat())
    return data.buffer
  } finally {
    fs.closeSync(fd)
  }
}

// Require the complete source directory. Never silently lose a validity
// mask, alternate axis spelling or unknown auxiliary channel.
function checkDirectory(root) {
  need(typeof root === 'string' && path.isAbsolute(root) &&
    !/^[/\\]{2}/.test(root) && path.resolve(root) === root &&
    fs.lstatSync(root).isDirectory() && fs.realpathSync.native(root) === root, 'Local mesh root required')
  const pending = new Set(['x.tif','y.tif','z.tif','meta.json'])
  const dir = fs.opendirSync(root, {bufferSize:8})
  try {
    for (let e; (e = dir.readSync());)
      need(pending.delete(e.name) && e.isFile(), 'Expected a four-file unmasked mesh')
    need(!pending.size, 'Missing mesh member')
  } finally { dir.closeSync() }
}

// Single private decoder page. Copy byte spans, never convert samples
// through JS Number. Only the physical container layout changes.
function repack(bytes, w, h, offsets, lengths) {
  const out = new Uint8Array(136 + w*h*4)
  const v = new DataView(out.buffer)
  const fields = [[256,4,w],[257,4,h],[258,3,32],[259,3,1],[262,3,1],
    [273,4,136],[277,3,1],[278,4,h],[279,4,w*h*4],[339,3,3]]
  v.setUint16(0, 0x4949, true)
  v.setUint16(2, 42, true)
  v.setUint32(4, 8, true)
  v.setUint16(8, fields.length, true)
  let p = 10
  for (const [tag,type,value] of fields) {
    v.setUint16(p, tag, true)
    v.setUint16(p+2, type, true)
    v.setUint32(p+4, 1, true)
    v.setUint32(p+8, value, true)
    p += 12
  }
  // Zero next-IFD pointer and padding are provided by Uint8Array.
  let pos = 136
  for (let i = 0; i < offsets.n; ++i) {
    const n = lengths.at(i)
    out.set(new Uint8Array(bytes, offsets.at(i), n), pos)
    pos += n
  }
  need(pos === out.length, 'Incomplete strip assembly')
  return out.buffer
}

function inspect(bytes) {
  const view = new DataView(bytes)
  const u16 = at => view.getUint16(at, true)
  const u32 = at => view.getUint32(at, true)
  const spans = []
  function reserve(start, length) {
    const end = start + length
    need(start >= 8 && !(start % 2) && length > 0 && end <= bytes.byteLength, 'Invalid TIFF layout')
    spans.push([start,end])
  }
  need(bytes.byteLength >= 14 && u16(0) === 0x4949 && u16(2) === 42, 'Expected classic II TIFF')
  const dir = u32(4)
  need(dir + 2 <= bytes.byteLength, 'Missing TIFF directory')
  const count = u16(dir)
  need(count <= 20, 'Too many TIFF fields')
  reserve(dir, 6 + count*12)
  need(u32(dir+2+count*12) === 0, 'Multiple TIFF images')
  const tags = new Map()
  let last = 0
  for (let j = 0; j < count; j++) {
    const p = dir+2+12*j
    const tag = u16(p), type = u16(p+2), n = u32(p+4), value = u32(p+8)
    need(tag > last, 'Duplicate or unordered TIFF tag')
    last = tag
    if (tag === 273 || tag === 279) {
      // Two SHORTs fit inline. Two LONGs already require an external table.
      need((type === 3 || type === 4) && n >= 1 && n <= overhead/4, 'Unsupported strip table')
      const width = type === 3 ? 2 : 4
      const start = n*width <= 4 ? p+8 : value
      if (n*width > 4) reserve(start, n*width)
      const get = type === 3 ? u16 : u32
      tags.set(tag, {n, at:i => get(start+i*width)})
      continue
    }
    tags.set(tag, type === 3 ? u16(p+8) : value)
    if ([270,305,306].includes(tag)) {
      need(type === 2 && n >= 1 && n <= 4096, 'Unsupported TIFF description')
      if (n > 4) reserve(value,n)
      need(view.getUint8((n > 4 ? value : p+8)+n-1) === 0, 'Unterminated TIFF field')
    } else if (tag === 282 || tag === 283) {
      need(type === 5 && n === 1, 'Invalid TIFF resolution')
      reserve(value,8)
      need(u32(value) > 0 && u32(value+4) > 0, 'Invalid TIFF rational')
    } else {
      const dimension = [256,257,278].includes(tag)
      const scalar = [258,259,262,274,277,284,296,317,339].includes(tag)
      need(n === 1 && ((dimension && (type === 3 || type === 4)) ||
        (scalar && type === 3)), 'Unsupported TIFF tag or type')
    }
  }
  const w = tags.get(256), h = tags.get(257), rows = tags.get(278)
  const offsets = tags.get(273), lengths = tags.get(279)
  need(w >= 2 && h >= 2 && w*h <= nodes && rows > 0 &&
    bytes.byteLength <= w*h*4 + overhead, 'Unsupported TIFF extent')
  const countStrips = Math.ceil(h/rows)
  need(offsets?.n === countStrips && lengths?.n === countStrips, 'Inconsistent strip counts')
  need(tags.get(258) === 32 && tags.get(339) === 3 &&
    [259,262,277].every(tag => tags.get(tag) === 1) &&
    [274,284,317].every(tag => !tags.has(tag) || tags.get(tag) === 1) &&
    (!tags.has(296) || [1,2,3].includes(tags.get(296))), 'Unsupported TIFF encoding')
  for (let i = 0; i < countStrips; ++i) {
    const length = lengths.at(i)
    need(length === 4*w*Math.min(rows, h-i*rows), 'Incorrect strip length')
    reserve(offsets.at(i), length)
  }
  // Only the span index is sorted. Both tables retain logical row order.
  spans.sort((a,b) => a[0]-b[0])
  for (let i = 1; i < spans.length; ++i)
    need(spans[i-1][1] <= spans[i][0], 'Overlapping TIFF regions')
  const buffer = countStrips === 1 ? bytes : repack(bytes,w,h,offsets,lengths)
  const samples = new DataView(buffer, countStrips === 1 ? offsets.at(0) : 136, w*h*4)
  return {w,h,buffer, at:i => samples.getFloat32(4*i, true)}
}

async function loadMesh(C, absoluteMeshRoot) {
  const root = absoluteMeshRoot
  checkDirectory(root)
  const originalFiles = {'meta.json':read(root, 'meta.json', overhead)}
  const files = {...originalFiles}
  const text = new TextDecoder('utf-8',{fatal:true}).decode(files['meta.json'])
  const meta = JSON.parse(text)
  // Check even escaped keys and references before trusting a four-file handoff.
  const objects = []
  for (const [token] of text.matchAll(/[{}]|"(?:[^"\\]|\\.)*"(?:\s*:)?/g)) {
    if (token === '{') objects.push(new Set())
    else if (token === '}') objects.pop()
    else if (token.endsWith(':')) {
      const key = JSON.parse(token.slice(0,-1)), keys = objects.at(-1)
      need(!keys.has(key) && !/mask/i.test(key), 'Ambiguous or masked mesh metadata')
      keys.add(key)
    } else need(!/(?:^\s*mask\s*$|mask\.tiff?\b)/i.test(JSON.parse(token)), 'Mesh references a mask')
  }
  const id = meta?.name || meta?.uuid
  need(typeof id === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(id), 'Invalid mesh name')
  const scale = meta.scale
  const scalar = Array.isArray(scale) ? scale[0] : scale
  need(typeof scalar === 'number' && scalar > 0 &&
    (!Array.isArray(scale) || (scale.length === 2 && scalar === scale[1])), 'Expected isotropic scale')
  const step = 1/scalar
  need(Number.isInteger(step) && step >= 1 && step <= 64, 'Expected an integral step in 1..64')
  const planes = ['x.tif','y.tif','z.tif'].map(name => {
    originalFiles[name] = read(root, name, nodes*4 + overhead)
    const plane = inspect(originalFiles[name])
    files[name] = plane.buffer
    return plane
  })
  const {w,h} = planes[0]
  const W = 1+(w-1)*step, H = 1+(h-1)*step
  // Match the caller's output ceiling before the stock decoder smooths the grid.
  need(W <= 65536 && H <= 65536 && W*H <= 134217728 &&
    planes.every(p => p.w === w && p.h === h),
    'Incompatible mesh dimensions')
  let active = 0
  for (let i = 0; i < w*h; i++) {
    let positive = 0, negative = false
    for (const p of planes) {
      const v = p.at(i)
      need(Number.isFinite(v) && Math.abs(v) <= 262144, 'Invalid mesh coordinate')
      if (v > 0) positive++
      if (v < 0) negative = true
    }
    // All-zero nodes are valid to some writers but inactive to this reader.
    need(positive === 3 || (positive === 0 && negative), 'Ambiguous coordinate triple')
    if (positive) active++
  }
  need(active > 0, 'No active mesh nodes')
  const s = await C.tifxyz(files, originalFiles)
  checkDirectory(root)
  need(s.id === id && s.sign === 1 && s.step === step && s.w === w && s.h === h &&
    s.W === W && s.H === H && s.mean?.length === 3 && s.mean.every(Number.isFinite) &&
    typeof s.tile === 'function', 'Unexpected decoded sheet')
  return s
}

exports.loadMesh = loadMesh
exports.checkDirectory = checkDirectory
