'use strict';

const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const S = 256, plane = S*S, W = 289, H = 49;
const shifts = [-4,-2,0,2,4];
const active = y => y < H && (y < 16 || y > 24);
const taper = Float32Array.from({length:S}, (_,i) =>
  Math.max(0.03, (1-Math.cos(2*Math.PI*i/255))/2));

function field(C) {
  const nodes = fn => Float32Array.from({length:76}, (_,i) => fn(i%19, Math.floor(i/19)));
  const sheet = new C.Sheet('generated-pair', nodes(i=>4+2*i), nodes((i,j)=>8+4*j),
    nodes(()=>32), 19, 4, 16);
  assert.equal(sheet.W,W);
  assert.equal(sheet.H,H);
  const block = new Uint8Array(64**3);
  for (let z=0; z<64; z++) for (let y=0; y<64; y++) {
    if (y>=12 && y<=14) continue;
    for (let x=0; x<64; x++) block[z*4096+y*64+x] = Math.min(255,2*x+y+3*z);
  }
  const V = {shape:[64,64,64], async chunk(z,y,x) {
    assert(z===0 && y===0 && x===0);
    return block;
  }};
  return {sheet,V};
}

// Closed form on the sampled region. The two terms straddle the empty stripe.
function value(x,y,z) {
  if (!active(y)) return 0;
  const row = 8 + Math.floor(y/4), a = (y%4)/4, base = 8+x/4+3*z;
  const low = row===11 ? (1-a)*(base+row) : base+row;
  if (row===11) return Math.round(low);
  if (row===14) return Math.round(a*(base+row+1));
  return Math.round(low+a);
}

async function unit(make,kind,ahead) {
  const {C,hooks} = make(kind);
  const {sheet,V} = field(C);
  const samples=[], blends=[], ends=[], progress=[], inputs=[];
  const logits = [1,-1].map(v => new Float32Array(plane).fill(v));
  const [wt,fwd,rev] = Array.from({length:3}, () => new Float32Array(W*H));
  function event(x,y,s) {
    assert((x===0 || x===33) && y===0 && shifts.includes(s));
    return (x ? 5 : 0)+shifts.indexOf(s);
  }
  let current = null;
  hooks.sample = (x,y,s,t) => {
    assert(!current && t.n===40*S && t.mask.length===plane);
    for (let p=0; p<plane; p++)
      if (t.mask[p]!==Number(active(Math.floor(p/S)))) throw Error('Window mask');
    const k=event(x,y,s);
    samples.push(k);
    current={x,s,k,vol:t.vol,dir:0};
  };
  hooks.forward = (model,vol) => {
    assert.equal(model,'argus-v3');
    assert(current && vol.length===17*plane);
    const {x,s,k,dir}=current;
    if (!dir) assert.equal(vol,current.vol);
    assert.equal(vol[16*plane]-vol[0],dir ? -48 : 48);
    for (let z=0; z<17; z++) for (let j=0; j<S; j++) {
      const start=z*plane+j*S, depth=32+s+(dir ? 8-z : z-8);
      for (let i=0; i<S; i++)
        if (vol[start+i]!==value(x+i,j,depth)) throw Error('Generated directional bytes');
    }
    const values=hooks.normalize(vol);
    assert(ArrayBuffer.isView(values) && values.length===vol.length && !inputs[k*2+dir]);
    inputs[k*2+dir]=createHash('sha256').update(Object.prototype.toString.call(values))
      .update(values).digest('hex');
    if (dir) current=null;
    else current.dir=1;
    return logits[dir];
  };
  hooks.blend = (x,y,s) => {
    const k=event(x,y,s);
    assert(inputs[2*k+1] && !blends.includes(k));
    blends.push(k);
    for (let j=0; j<H; j++) if (active(j)) for (let i=0; i<S; i++) {
      const p=j*W+x+i, w=taper[i]*taper[j];
      wt[p]+=w;
      fwd[p]+=w/(1+Math.exp(-1));
      rev[p]+=w/(1+Math.exp(1));
    }
  };
  hooks.complete = (x,y) => {
    const k=event(x,y,4);
    assert.equal(blends.at(-1),k);
    ends.push(k);
  };
  const r=await C.detect(V,sheet,{model:'argus-v3',shifts:[...shifts],ahead,
    onTile:t=>progress.push(t.done)});
  assert(!current && inputs.filter(Boolean).length===20);
  for (const order of [samples,blends]) {
    for (const start of [0,5]) assert.deepEqual(order.filter(k=>(k<5?0:5)===start),
      [start,start+1,start+2,start+3,start+4]);
    if (ahead===1) assert.deepEqual(order,[0,1,2,3,4,5,6,7,8,9]);
  }
  assert.deepEqual(ends,blends.filter(k=>k%5===4));
  assert.deepEqual(progress,[1,2]);
  assert(r.done===2 && r.total===2 && r.pixels===40*W);
  assert.deepEqual(Array.from(r.score),[1,0]);
  for (let p=0; p<W*H; p++) {
    const x=p%W, y=Math.floor(p/W), on=active(y);
    if (r.mask[p]!==Number(on) || r.ct[p]!==value(x,y,32) ||
        r.wt[p]!==wt[p] || r.sum[0][p]!==fwd[p] || r.sum[1][p]!==rev[p] ||
        r.ink[0][p]!== (on ? 186 : 0) || r.ink[1][p]!== (on ? 69 : 0))
      throw Error('Result differs from recorded-order reduction');
  }
  return {samples,blends,ends,inputs,arrays:[r.wt,...r.sum]};
}

function drift(a,b) {
  assert.deepEqual(a.inputs,b.inputs);
  const moved = key => a[key].filter((k,i)=>k!==b[key][i]).length;
  let floats=0, maxAbs=0;
  for (let k=0; k<3; k++) for (let p=0; p<W*H; p++) {
    const delta=Math.abs(a.arrays[k][p]-b.arrays[k][p]);
    if (delta) { floats++; maxAbs=Math.max(maxAbs,delta); }
  }
  if (!moved('blends')) assert.equal(floats,0);
  return {sampleMoves:moved('samples'),blendMoves:moved('blends'),
    completionMoves:moved('ends'),floats,maxAbs};
}

async function check(make) {
  const a=await unit(make,'ordinary',1), b=await unit(make,'tail',1);
  const c=await unit(make,'ordinary',2), d=await unit(make,'tail',2);
  return {runs:4,positionsPerRun:2,windowsPerRun:10,normalizedPerRun:20,pixels:W*40,
    serial:drift(a,b), concurrent:drift(c,d), ordinaryVsSerial:drift(a,c), tailVsSerial:drift(b,d)};
}

module.exports = {check};
