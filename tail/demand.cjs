'use strict';
// Every read is recorded before the response, even on a rejected promise.
const assert=require('node:assert/strict');
async function check(make){
  let cases=0,observed=0,skipped=0,demanded=0;
  for(const role of ['ordinary','tail']) for(const k of [5,7]){
    for(const kind of ['empty','middle','required']){
      const {C,hooks}=make(role);
      const center=(kind==='empty'?182:180)+k;
      const s=new C.Sheet('generated-yz',Array(6).fill(center),
        [11,12,13,11,12,13],[22,22,22,23,23,23],3,2,1);
      assert.equal(s.sign,1);
      const shifts=Array.from({length:k},(_,j)=>2*j+1-k);
      const trace=[],fast=[],support=[];
      let count=0,done=0;
      const low=new Uint8Array(64**3);
      if(kind!=='empty'){
        const dx=(kind==='middle'?173:177)-128;
        for(let p=dx;p<low.length;p+=64)low[p]=211;
      }
      const unreadable=Error('generated later key unavailable');
      const V={shape:[64,64,256],async chunk(z,y,x){
        trace.push([count,z,y,x]);
        assert(z===0 && y===0 && (x===2||x===3));
        if(x===3)throw unreadable;
        return kind==='empty'?null:low;
      }};
      hooks.fast=(d,c)=>fast.push([count,d,c]);
      hooks.sample=(x,y,shift,t)=>{
        assert.equal(shift,shifts[support.length]);support.push(t.n);
      };
      hooks.forward=()=>{count++;return new Float32Array(65536);};
      let caught;
      try {
        await C.detect(V,s,{model:'argus-v3',shifts,ahead:1,onTile:()=>done++});
      } catch(error){caught=error;}
      await new Promise(resolve=>setImmediate(resolve));
      const mustFail=kind==='required';
      if(mustFail){assert.equal(caught,unreadable);demanded++;}
      else {assert(!caught);skipped++;}
      const expect=kind==='empty'?[0]:kind==='middle'?[6,0]:[6,6];
      assert.deepEqual(support,expect);
      assert.equal(done,mustFail?0:1);
      assert.equal(count,2*expect.filter(Boolean).length);
      const calls=[[0,0,0,2]];
      if(kind!=='empty')calls.push([2,0,0,2]);
      if(mustFail){
        if(role==='ordinary')calls.push([4,0,0,2]);
        calls.push([4,0,0,3]);
      }
      assert.deepEqual(trace,calls);
      const attempts=shifts.slice(0,expect.length+Number(mustFail));
      assert.deepEqual(fast,role==='ordinary'?[]:attempts.map((v,i)=>[i*2,i?2:17,i?v+7.5:v]));
      observed+=trace.length;cases++;
    }
  }
  return {cases,observed,skipped,demanded};
}
module.exports={check};

