'use strict';

const assert = require('node:assert/strict');
const cases = ['first-error','later-error','first-short','later-short','first-undefined',
  'later-undefined','blank-error','middle','partial','later-null','preabort','stop-after'];

// A reversed normal on a YZ plane. The minimum sampled X is 130.25,
// 128.25, then 126.25. The second block is first needed on shift three.
async function probe({C,hooks}, n, kind, totals) {
  const shifts = Array.from({length:n}, (_,i) => 2*i+1-n);
  const center = 139-n;
  const sheet = new C.Sheet('plane', Array(6).fill(center+.25),
    [23,26,29,23,26,29], [33,33,33,36,36,36], 3,2,3);
  sheet.sign = -1;
  assert(sheet.W===7 && sheet.H===4);
  const [when,fault] = kind.split('-');
  const fail = ['first','later'].includes(when) && fault!=='null';
  const controller = new AbortController(), marker = new Error('generated source failure');
  const reads = new Set(), blocks = new Map();
  let windows=0, calls=0, done=0, result, error;

  function density(x,col) {
    if (kind==='blank-error') return 0;
    if (kind==='middle') return x===146 || x===126 ? 80 : 0;
    if (kind==='partial') {
      if (col===0) return x===center ? 80 : 0;
      if (x===146 && col<=3) return 80;
      if (x===126 && [1,2,4].includes(col)) return 80;
      return x===132-2*n && col===5 ? 80 : 0;
    }
    return kind==='later-null' && x<128 ? 0 : 88;
  }
  const V = {shape:[64,64,192], async chunk(z,y,b) {
    assert(z===0 && y===0 && (b===1 || b===2));
    if (!reads.has(b)) assert.equal(calls,b===2 ? 0 : 4,'premature source demand');
    reads.add(b);
    if (kind==='blank-error') { if (b===1) throw marker; return null; }
    if (b===(when==='first' ? 2 : 1) && (when==='first' || when==='later')) {
      if (fault==='error') throw marker;
      if (fault==='short') return new Uint8Array(64**3-1).fill(88);
      if (fault==='undefined') return undefined;
      if (fault==='null') return null;
    }
    if (!blocks.has(b)) {
      const a=new Uint8Array(64**3);
      for (let row=33;row<=36;row++) for (let col=0;col<7;col++) for (let x=0;x<64;x++)
        a[(64*row+23+col)*64+x]=density(64*b+x,col);
      blocks.set(b,a);
    }
    return blocks.get(b);
  }};

  const counts=new Array(7).fill(0), central=new Array(7).fill(0);
  hooks.sample=(x,y,shift,t) => {
    const k=windows++;
    assert(x===0 && y===0 && shift===shifts[k]);
    if (kind==='stop-after' && k===1) { assert.equal(calls,2); controller.abort(); }
    let live=0;
    for (let col=0;col<7;col++) {
      let supported=false;
      for (let d=0;d<17;d++) {
        const left=center+8-d-shift;
        const byte=Math.round((3*density(left,col)+density(left+1,col))/4);
        if (byte) supported=true;
        if (shift===0 && d===8) central[col]=byte;
        for (let row=0;row<4;row++) assert.equal(t.vol[d*65536+256*row+col],byte);
      }
      if (supported) { counts[col]++; live+=4; }
      for (let row=0;row<4;row++) assert.equal(t.mask[256*row+col],Number(supported));
    }
    assert.equal(t.n,live);
  };
  hooks.forward=(_name,input) => {
    assert.equal(input.length,17*65536);
    calls++;
    return new Float32Array(65536);
  };
  if (kind==='preabort') controller.abort();
  try {
    result=await C.detect(V,sheet,{shifts,ahead:1,signal:controller.signal,
      onTile:r=>{ assert.equal(r.total,1); done=r.done; }});
  } catch (e) { error=e; }

  const before=kind==='preabort';
  const attempts=before ? 0 : fail ? (when==='first' ? 0 : 2) :
    kind==='blank-error' ? 1 : kind==='middle' ? 2 : n;
  const blank=kind==='blank-error' || kind==='middle';
  assert.equal(windows,attempts);
  assert.equal(calls,2*(attempts-Number(blank)));
  assert.deepEqual([...reads],before ? [] : blank || when==='first' ? [2] : [2,1]);
  assert.equal(done,Number(!before && !fail));
  assert.equal(controller.signal.aborted,before || kind==='stop-after');
  let refusal;
  if (before || fail) {
    assert.equal(result,undefined);
    if (before) {
      assert.equal(error?.name,'AbortError');
      assert(error.done===0 && error.total===1);
    } else if (fault==='error') assert.equal(error,marker);
    else {
      assert.equal(error?.name,'Error');
      assert(error!==marker && error.message);
      refusal=error.message;
    }
  } else {
    if (error) throw error;
    assert(result.done===1 && result.total===1);
    assert.equal(result.pixels,kind==='blank-error' ? 0 : kind==='partial' ? 24 : 28);
    if (kind==='partial') assert.deepEqual(counts,[n,n-1,n-1,1,n-2,1,0]);
    for (let col=0;col<7;col++) {
      let w=0;
      for (let j=0;j<counts[col];j++) w=Math.fround(w+Math.fround(.03)**2);
      for (let i=col;i<28;i+=7) {
        assert.equal(result.wt[i],w);
        assert.equal(result.ct[i],central[col]);
        assert.equal(result.mask[i],Number(counts[col]>0));
      }
    }
  }
  totals.checks++; totals.windows+=windows; totals.calls+=calls;
  totals.faults+=Number(fail); totals.completed+=done;
  return refusal;
}

async function check(make) {
  const totals={checks:0,windows:0,calls:0,faults:0,completed:0};
  const validation = new Map();
  for (const role of ['ordinary','tail']) {
    const runtime=await make(role);
    for (const n of [5,7]) for (const kind of cases) {
      try {
        const message=await probe(runtime,n,kind,totals);
        if (role==='ordinary') validation.set(n+kind,message);
        else assert.equal(message,validation.get(n+kind),'different malformed block refusal');
      } catch (cause) { throw Error([role,n,kind,cause.message].join(' / '),{cause}); }
    }
  }
  assert.deepEqual(totals,{checks:48,windows:108,calls:200,faults:24,completed:20});
  return {passed:true,...totals};
}

module.exports={check};