// SPDX-License-Identifier: MIT
// In-memory qualification only. Inject an authenticated InkCore in this realm.
import assert from 'node:assert/strict'
import {Buffer} from 'node:buffer'
import {createHash} from 'node:crypto'

const sha = bytes => createHash('sha256').update(bytes).digest('hex')

// Deliberately unaligned byte views. Generate each crop at its parent indices.
function input(point, [w,h], [x,y,width,height], [left,top,cropW,cropH]) {
  const n = cropW * cropH * 12
  const xyz = Buffer.alloc(n + 7, 0xa5).subarray(3, 3 + n)
  let k = 0
  for (let r = top; r < top + cropH; ++r)
    for (let c = left; c < left + cropW; ++c)
      for (const value of point(c,r)) { xyz.writeFloatLE(value,k); k += 4 }
  assert.equal(k,n)
  return {w,h,x,y,width,height,left,top,cropW,cropH,xyz}
}

// Construct the entire sheet independently of the crop and the packed words.
function fullPlanes(C,point,[w,h]) {
  const planes = [0,1,2].map(d => Float32Array.from({length:w*h},
    (_,i) => point(i % w, Math.floor(i / w))[d]))
  const sheet = new C.Sheet('generated',...planes,w,h,20)
  return [...sheet.P,...sheet.N]
}

function inspect(buf, planes, {w,h,x,y,width,height}, [left,top,cols,rows]) {
  const size = 24 * cols * rows
  assert.ok(Buffer.isBuffer(buf))
  assert.equal(buf.length,64 + size)
  assert.equal(buf.subarray(0,4).toString('hex'),'534b3230')
  assert.deepEqual(Array.from({length:15},(_,i) => buf.readUInt32LE(4 + 4*i)),
    [1,20,1,w,h,x,y,width,height,left,top,cols,rows,size,0])
  let pos = 64
  for (let j = top; j < top+rows; ++j) for (let i = left; i < left+cols; ++i) {
    for (const p of planes) {
      // Object.is semantics include -0 and accept a processed NaN hole.
      assert.equal(buf.readFloatLE(pos),p[j*w+i],`SK20 word at byte ${pos}`)
      pos += 4
    }
  }
}

// Use full-parent indices, every corner and a left fold seeded by the first
// product. A +0 seed would lose the sign of a sum of four negative zeros.
function expected(planes,{w,h,x,y,width,height}) {
  const mask = Buffer.alloc(width*height), rays = Buffer.alloc(24*mask.length)
  let geometry = 0
  for (let p = 0; p < mask.length; ++p) {
    const u = (x + p%width)/20, v = (y + Math.floor(p/width))/20
    const i = Math.min(w-2,Math.floor(u)), j = Math.min(h-2,Math.floor(v))
    const dx = [1-(u-i),u-i], dy = [1-(v-j),v-j]
    const ids = [0,1,w,w+1].map(d => i + j*w + d)
    if (ids.some(q => Number.isNaN(planes[0][q]))) continue
    mask[p] = 1
    ++geometry
    planes.forEach((view,d) => {
      const terms = ids.map((q,k) => view[q] * (dx[k%2] * dy[k>>1]))
      const value = terms.reduce((s,t) => s+t)
      assert.ok(Number.isFinite(value))
      rays.writeFloatLE(value,24*p + 4*d)
    })
  }
  return {raysSha256:sha(rays),validSha256:sha(mask),geometry}
}

export function check(C,pack,reference) {
  const records = []
  let refusals = 0
  const parent = [25,21], target = [163,147,95,76]
  const corners = [8,7,6,6], halo = [4,3,14,14]
  const curve = (c,r) => [32.25+2*c+r/32, 38+c/16+3*r,
    95+(c-11)**2/8+(r-9)**2/16+(c*r%11)/32]
  const replace = (col,row,triple) => (c,r) => c===col && r===row ? triple : curve(c,r)
  const gap = replace(10,9,[NaN,NaN,NaN])

  function compare(name, point, rect, packed, source, count, dims = parent) {
    const planes = fullPlanes(C,point,dims)
    const full = input(point,dims,rect,[0,0,...dims])
    const want = expected(planes,full)
    assert.equal(want.geometry,count,name)
    let first
    for (const req of [full,input(point,dims,rect,source)]) {
      const before = Buffer.from(req.xyz)
      const buf = pack(C,req)
      inspect(buf,planes,req,packed)
      if (first) assert.ok(buf.equals(first),`${name} halo parity`)
      else first = Buffer.from(buf)
      const got = reference(C,req)
      for (const k of Object.keys(want)) assert.equal(got[k],want[k],`${name} ${k}`)
      assert.ok(before.equals(req.xyz),`${name} input mutation`)
    }
    records.push({name,...want})
    return first
  }

  const ordinary = compare('curved',curve,target,corners,halo,7220)
  // One missing knot removes [180,220) x [160,200) even on grid lines.
  const holes = compare('nan',gap,target,corners,halo,5620)
  for (const sentinel of [[-1,-1,-1],[-1,0,0]]) {
    const other = compare(`sentinel-${sentinel.join('_')}`,replace(10,9,sentinel),
      target,corners,halo,5620)
    assert.ok(other.equals(holes),'equivalent sentinel')
  }
  compare('zero-weight-hole',gap,[179,159,2,2],[8,7,3,3],[4,3,11,11],3)
  compare('last-cell',curve,[480,400,1,1],[23,19,2,2],[19,15,6,6],1)
  compare('last-hole',replace(23,19,[-2,-2,-2]),[480,400,1,1],
    [23,19,2,2],[19,15,6,6],0)
  compare('clipped',replace(24,20,[-1,-1,-1]),[459,379,22,22],
    [22,18,3,3],[18,14,7,7],43)

  // Change one raw Z just inside and one just outside the blur + tangent halo.
  for (const c of [4,3]) {
    const xyz = curve(c,7)
    xyz[2] += 200
    const moved = compare(`ring-${8-c}`,replace(c,7,xyz),target,corners,halo,7220)
    assert.equal(moved.equals(ordinary),c===3,'extent of normal dependence')
    assert.equal(records.at(-1).raysSha256===records[0].raysSha256,c===3)
  }

  // Increasing columns point along -Y. The X component of the cross is -0.
  const flat = (c,r) => [50+2*r,320-3*c,80]
  const wide = compare('negative-zero',flat,[19,0,1536,1],[0,0,79,2],
    [0,0,80,2],1536,[80,2])
  assert.equal(wide.readUInt32LE(64+12),0x80000000)

  // A malformed target on an otherwise complete source cannot be rejected
  // merely because moving the target made its old crop too small.
  const good = input(curve,parent,target,[0,0,...parent])
  function refuse(req,core=C) {
    assert.throws(() => pack(core,req))
    if (core === C) assert.throws(() => reference(core,req))
    ++refusals
  }
  for (const crop of [[5,3,13,14],[4,4,14,13],[4,3,13,14],[4,3,14,13]])
    refuse(input(curve,parent,target,crop))
  for (const bad of [{x:-1},{y:0.5},{width:0},{height:NaN},{x:387},{y:326},
                     {step:19},{sign:-1},{xyz:good.xyz.subarray(1)},
                     {xyz:Buffer.concat([good.xyz,Buffer.alloc(1)])}])
    refuse({...good,...bad})
  refuse(input(flat,[80,2],[19,0,1537,1],[0,0,80,2]))
  // Malformed triples outside the active halo must also fail validation.
  for (const bad of [[0,0,0],[-1,1,1],[-0,1,1],[NaN,NaN,1],[1,Infinity,3],[1,2,262145]])
    refuse(input(replace(0,0,bad),parent,target,[0,0,...parent]))
  refuse(good,{})
  for (const spoil of [s => s.P[0].fill(1), s => s.N[0].fill(NaN),
                       s => { s.N[2] = new Float32Array(1) }]) {
    const Sheet = class extends C.Sheet {
      constructor(...args) { super(...args); spoil(this) }
    }
    refuse(good,{Sheet})
  }
  return {cases:records.length,refusals,records}
}
