'use strict';
// Local synthetic regression only. No app, network, model or device.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {createHash} = require('node:crypto');
const {readFileSync} = require('node:fs');
assert.equal(process.versions.node.split('.')[0],'26');
for (const p of ['net','fs.write','child','worker','addons']) assert(!process.permission.has(p));
const identity={
  ordinary:'1dc7000b7d2e3f4f4fa9e07c076e11ded88b3b582a23c4ac4d59cba611caf868',
  tail:'631f5eb67e4e98d56c536e72f2c20008878f190246fe2e10b48a1f1d50d6ec17'
};
const sources=JSON.parse(readFileSync(0,'utf-8'));
const roles=Object.keys(identity);
for (const k of roles) {
  assert.equal(createHash('sha256').update(sources[k]).digest('hex'),identity[k]);
  new vm.Script(sources[k]);
}
function blocked(){ throw Error('Unavailable during the offline check'); }
const noop=()=>{};
function make(role) {
  assert(roles.includes(role));
  const lines=sources[role].split('\n'), tail=role==='tail';
  const hooks={sample:noop,fast:noop,blend:noop,complete:noop,forward:blocked};
  const fn=lines.findIndex(s=>s.startsWith('async function detect('));
  const extra=Number(tail); // the adapter adds the cursor declaration inside this loop
  assert(fn>0 && lines[fn+31+extra].includes('await '));
  // Observe the actual scheduler, never add a yield or alter its decisions.
  const at=lines[fn+31+extra].indexOf(';');
  assert(at>0);
  lines[fn+31+extra]=lines[fn+31+extra].slice(0,at+1)+' hooks.sample(x0,y0,shift,t);'+lines[fn+31+extra].slice(at+1);
  lines[fn+35+extra]='hooks.blend(x0,y0,shift);'+lines[fn+35+extra];
  const ready=lines[fn+40+extra].indexOf('onTile?');
  assert(ready>0);
  lines[fn+40+extra]=lines[fn+40+extra].slice(0,ready)+'hooks.complete(x0,y0);'+lines[fn+40+extra].slice(ready);
  if(tail){
    const i=lines.findIndex(s=>s.startsWith('async function fastTile('));
    assert(i>0 && lines[i].endsWith('{'));
    lines[i]+=' hooks.fast(D,shift);';
  }
  const endpoint=lines.findIndex(s=>s.startsWith('window.InkCore ='));
  assert(endpoint>fn);
  lines[endpoint]=[
    'loadModel=async key=>{if(!approved.includes(key))stop();};',
    'runTile=(key,vol)=>hooks.forward(key,vol);',
    'hooks.reverse=flipDepth;hooks.normalize=normalise;',
    tail?'hooks.open=openTail;':'',
    lines[endpoint]
  ].join('\n');
  const host={};
  const init=vm.compileFunction(lines.join('\n'),
    ['window','hooks','approved','stop','fetch','navigator','document']);
  init(host,hooks,['argus-v3','reader-v3','reader-v4','ink-9um'],blocked,
    blocked,Object.freeze({}),undefined);
  return {C:host.InkCore,hooks};
}

async function profiles(){
  const oracle=require('./oracle.cjs'), {make:profile}=require('./profile.cjs');
  const report=[];
  for(const n of [1,5,7]){
    const rows=[];
    for(const role of roles){
      const {C,hooks}=make(role);
      const f=profile(C,n);
      const {sheet,V,shifts,x0,y0,S,D}=f;
      const expected=oracle.reference({...f,shape:V.shape});
      const actual=[], probes=[];
      hooks.fast=(depth,center)=>probes.push([depth,center]);
      const cursor=hooks.open?.(sheet,V,x0,y0,S,D,shifts,'argus-v3');
      assert.equal(!!cursor,role==='tail' && n!==1);
      for(const shift of shifts){
        const item=await (cursor ? cursor(shift) : sheet.tile(V,x0,y0,S,D,shift));
        actual.push({shift,n:item.n,mask:item.mask,vol:item.vol});
        if(!item.n) break;
      }
      const checks=oracle.compare(expected,actual);
      assert.deepEqual(actual.map(t=>t.n),shifts.map(s=>s?576:432));
      if(cursor) assert.deepEqual(probes,shifts.map((s,j)=>j?[2,s+7.5]:[17,s]));
      else assert.deepEqual(probes,[]);
      if(n>1) {
        let recovered=0;
        for(let p=0;p<65536;p++)
          if(actual[0].mask[p] && !actual[n>>1].mask[p] && actual.at(-1).mask[p])recovered++;
        assert.equal(recovered,144);
        assert(actual.at(-1).vol.subarray(15*65536).every(byte=>byte===0));
      }
      rows.push({role,checks,readDepths:probes.map(([d])=>d),chunkCalls:f.stats.calls});
    }
    report.push({n,rows});
  }
  return report;
}
let stage='profiles';
async function main(){
  const report={profiles:await profiles()};
  for(const check of ['cursor_gate','bypass','faults','demand','blend']){
    stage=check;
    report[check]=await require('./'+check+'.cjs').check(make);
  }
  console.log(JSON.stringify({passed:true,...report}));
}
const timer=setTimeout(()=>{console.error('Timeout',stage);process.exit(2);},90000);
main().catch(e=>{
  console.error('Refused',stage,String(e.message).slice(0,160),e.cause?.message||'');
  process.exitCode=1;
}).finally(()=>clearTimeout(timer));

