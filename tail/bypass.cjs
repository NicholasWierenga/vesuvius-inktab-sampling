'use strict';

// Integration contract for the two prepared sources. Only the public Sheet
// and detect entry points are called. The four labels select inert test hooks.
const assert = require('node:assert/strict');
const labels = ['argus-v3','reader-v3','reader-v4','ink-9um'];

function* plans() {
  yield {tag:'default', order:[0]};
  yield {tag:'zero', order:[0]};
  yield {tag:'custom', order:[1.5,-1,0,.25]};
  for (const n of [5,7]) {
    const preset=Array.from({length:n},(_,i)=>2*i+1-n);
    const off=preset.slice();
    off[1]+=.5;
    yield {tag:'preset',order:preset,eligible:true};
    yield {tag:'off-step',order:off};
    yield {tag:'descending',order:preset.slice().reverse()};
    yield {tag:'change-away',order:preset,mutate:off,eligible:true};
    yield {tag:'change-into',order:off,mutate:preset};
    yield {tag:'intercept',order:preset};
  }
}

function plane(C, change) {
  // Columns advance along Z, rows along X. The normal points along Y.
  const sheet=new C.Sheet('generated',[41,41,45,45,49,49],Array(6).fill(96.25),
    [7,11,7,11,7,11],2,3,4);
  const block=new Uint8Array(64**3);
  for(let z=7;z<=11;z++) for(let y=0;y<64;y++) for(let x=41;x<=49;x++)
    block[(z*64+y)*64+x]=1+y+z+x-41;
  let first=true;
  const V={shape:[64,128,64],async chunk(z,y,x){
    assert(z===0 && y===1 && x===0);
    if (first) { first=false; await Promise.resolve(); change?.(); }
    return block;
  }};
  return {sheet,V};
}

function volume(vol, side, depth, center, flip=false) {
  assert.equal(vol.length,depth*side*side);
  for(let d=0;d<depth;d++) {
    const level=40.25+center+(flip ? -1 : 1)*(d-(depth-1)/2);
    for (const [x,y] of [[0,0],[2,3],[4,8]])
      assert.equal(vol[(d*side+y)*side+x],Math.round(level+x+y),'wrong plane');
    assert.equal(vol[d*side*side+5],0,'padding');
  }
}

async function check(make) {
  const totals={runs:0,eligible:0,bypassed:0,fastReads:0,raw:0,mutations:0,directions:0};
  const logits=new Float32Array(65536);
  for(const role of ['ordinary','tail']) {
    const {C,hooks}=await make(role);
    const {sheet,V}=plane(C);
    const reject=()=>assert.fail('direct tile entered detector or private sampler');
    hooks.fast=hooks.sample=hooks.forward=hooks.blend=hooks.complete=reject;
    for (const [side,depth,shift] of [[256,17,-4],[256,2,7.5],[10,4,.5]]) {
      const t=await sheet.tile(V,0,0,side,depth,shift);
      assert.equal(t.n,45);
      volume(t.vol,side,depth,shift);
      totals.raw++;
    }

    for(const model of labels) for(const p of plans()) {
      const {order,tag,mutate}=p;
      const supplied=mutate ? Float32Array.from(order) : order.slice();
      let changed=false;
      const task=plane(C,()=>{
        if (mutate) { supplied.set(mutate); changed=true; }
      });
      const raw=[], fast=[], samples=[], blends=[], finished=[];
      if(tag==='intercept') {
        const original=task.sheet.tile;
        task.sheet.tile=function(v,x,y,side,depth,s) {
          assert(this===task.sheet && v===task.V && !x && !y && side===256 && depth===17);
          raw.push(s);
          return original.call(this,v,x,y,side,depth,s);
        };
      }
      let calls=0;
      hooks.fast=(depth,s)=>fast.push([depth,s]);
      hooks.sample=(x,y,s,t)=>{
        assert(x===0 && y===0 && t.n===45);
        volume(t.vol,256,17,s);
        samples.push(s);
      };
      hooks.forward=(key,vol)=>{
        assert.equal(key,model);
        const j=calls++;
        volume(vol,256,17,order[j>>1],!!(j%2));
        return logits;
      };
      hooks.blend=(x,y,s)=>{ assert(x===0 && y===0); blends.push(s); };
      hooks.complete=(x,y)=>finished.push([x,y]);
      const opts={model,ahead:1};
      if (tag!=='default') opts.shifts=supplied;
      const r=await C.detect(task.V,task.sheet,opts);
      const eligible=role==='tail' && !!p.eligible;
      const expected=eligible ? order.map((s,i)=>i===0 ? [17,s] : [2,s+7.5]) : [];
      const stage=[role,model,tag,order.length].join(' / ');
      assert.deepEqual(fast,expected,stage);
      assert.deepEqual(raw,tag==='intercept' ? order : [],stage);
      assert.deepEqual(samples,order,stage);
      assert.deepEqual(blends,order,stage);
      assert.deepEqual(finished,[[0,0]],stage);
      assert.equal(changed,!!mutate,stage);
      assert.deepEqual(Array.from(supplied),mutate||order,stage);
      assert.equal(calls,2*order.length,stage);
      assert(r.done===1 && r.total===1 && r.pixels===45,stage);
      assert.equal(r.execution.model,model,stage);
      assert.deepEqual(Array.from(r.execution.shifts),order,stage);
      for(let j=0;j<45;j++) assert.equal(r.ct[j],40+(j%5)+Math.floor(j/5),stage);
      totals.runs++;
      totals[eligible ? 'eligible' : 'bypassed']++;
      totals.fastReads+=fast.length;
      totals.mutations+=Number(changed);
      totals.directions+=calls;
    }
  }
  assert.deepEqual(totals,{runs:120,eligible:16,bypassed:104,fastReads:96,raw:6,mutations:32,directions:1248});
  return {passed:true,...totals};
}

module.exports={check};