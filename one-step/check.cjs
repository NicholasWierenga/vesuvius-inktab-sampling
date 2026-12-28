'use strict';
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Exact Chunk Planner contributors
// Local source check. Only hash-verified sampling functions enter the VM.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {compileFunction} = require('node:vm');
process.exitCode = 1;
let stage = 'Use restricted Node 26 and supply one stock core path';

function pinned(text, hash) {
  assert.equal(createHash('sha256').update(text).digest('hex'), hash);
  return text;
}

function source(name, hash) {
  const file = path.resolve(name);
  assert(!/^[/\\]{2}/.test(file));
  const info = fs.lstatSync(file);
  assert(info.isFile() && info.size <= 1048576 && fs.realpathSync.native(file) === file);
  return pinned(fs.readFileSync(file, 'utf8').replaceAll('\r\n','\n'), hash);
}

function readers() {
  assert(process.argv.length === 3 && process.versions.node.startsWith('26.'));
  assert(process.permission && ['fs.write','net','worker','child','addons'].every(
    ability => !process.permission.has(ability)));
  stage = 'Check the stock core path, read grant and supported revision';
  const lines = source(process.argv[2],
    '43a002be3e55c0f576d6d1be092b350d3ad9562363f896c4384cf2322d9b9fed').split('\n');
  stage = 'Check the project root, read grants and released sources';
  const planner = source('planner.mjs',
    '25fea8482db1e0fce23b16cc379c368dee32d10188f1bace340e8c3250d4c448');
  const builder = source('prepare.py',
    '908fcf518c7a304fed2d7dded77af43f095202a63a6f0c9b3d64b1e31760f71c');

  // Recover the two original adapter literals as data, without running Python.
  const insert = key => builder.split(key + ' = b"""')[1].split('\n"""')[0];
  const part = (a,b) => lines.slice(a-1,b).join('\n');
  const body = (...chunks) => ["'use strict';",...chunks,'return {Sheet};'].join('\n');
  const stock = body(part(24,24),part(146,217));
  const exact = body('const planTileSources = (() => {',planner.replace('export function','function'),
    'return planChunks;','})();',part(24,24),part(146,194),insert('planning'),part(202,202),
    insert('addressing'),part(204,217));
  const norm = ["'use strict';",part(423,430),'return normalise;'].join('\n');
  stage = 'Unexpected local sampler identity';
  pinned(stock,'7496944c7ab18c5148ab6a9223d33bb7b7ea5cb9b7864ff186ff9f87295ebb2a');
  pinned(exact,'07c64e350cf1d61c36d7b854e2e63616daf473f3362c9278d43d0d49bd93cf46');
  pinned(norm,'47da4114c3499d1ff01b86df1a084d3c5ef610f2bee74fcc5b8ee1f0d749d157');
  return [stock,exact,norm].map(text => compileFunction(text,[])());
}

const N = 256*256, target = 32*256, full = 33*33;
function chart({Sheet}) {
  // Only the bottom left ray straddles both block boundaries.
  const s = new Sheet('example',[63.25,95.25,63.25,95.25],
    [31.75,31.75,63.75,63.75],[32,32,32,32],2,2,32);
  assert.deepEqual([s.W,s.H,s.sign],[33,33,1]);
  return s;
}

function provider(mode) {
  const solid = new Uint8Array(64**3).fill(192);
  const pulse = new Uint8Array(64**3);
  pulse.fill(192,37*4096,38*4096);
  const calls = [];
  return {shape:[64,128,128], calls, chunk(z,y,x) {
    assert(z===0 && (x===0 || x===1) && (y===0 || y===1));
    const key = 2*y+x;
    calls.push(key);
    if (mode==='empty') return null;
    if (mode==='corner') return key===2 ? solid : null;
    if (mode==='pulse' && key===2) return pulse;
    if (mode==='fault' && key===2) throw Error('Missing generated donor');
    return solid;
  }};
}

async function test(sheet,exact,normalise,mode,shift) {
  const v = provider(mode);
  const {mask,vol,n} = await sheet.tile(v,0,0,256,17,shift);
  assert.deepEqual(v.calls.sort(),exact ? [0,1,2,3] : [0,1,3]);
  const broad = mode==='uniform' || mode==='pulse';
  assert.equal(n,broad ? full : Number(exact && mode==='corner'));
  assert.equal(mask.length,N);
  assert.equal(vol.length,N*17);
  for (let i=0;i<N;i++) {
    const inside = (i&255)<=32 && (i>>>8)<=32;
    const live = broad ? inside : n===1 && i===target;
    assert.equal(mask[i],Number(live));
    for (let d=0;d<17;d++) {
      let want = inside && broad ? 192 : 0;
      if (i===target) {
        const present = exact && (mode==='uniform' || (mode==='pulse' && 24+d+shift===37));
        want = broad ? (present ? 192 : 84) : 108*n;
      }
      if (vol[d*N+i]!==want) throw Error('Sample mismatch');
    }
  }
  // With this padding the median and MAD are zero. The 99th percentile
  // is 192 for a broad field and zero for the single supported ray.
  const peaks = [];
  if (n) for (const reverse of [false,true]) {
    const input = new Uint8Array(vol.length);
    for (let d=0;d<17;d++)
      input.set(vol.subarray(d*N,(d+1)*N),(reverse ? 16-d : d)*N);
    const reference = input.slice();
    const values = normalise(input);
    assert(values instanceof Float32Array && values.length===input.length);
    for (let i=0;i<values.length;i++)
      if (values[i] !== (broad ? reference[i] : 0)) throw Error('Normalization mismatch');
    if (mode==='pulse') for (let d=0;d<17;d++)
      if (values[d*N+target]===192) peaks.push(d);
  }
  assert.deepEqual(peaks,mode==='pulse' && exact && shift===-2 ? [15,1] : []);
  return {value:vol[target],n,peaks,requests:v.calls.length};
}

async function main() {
  const [stock,exact,normalise] = readers();
  stage = 'Generated comparison disagreed with the expected samples or requests';
  const pair = [chart(stock),chart(exact)];
  const report = {};
  for (const mode of ['uniform','corner','empty','pulse']) {
    for (const shift of (mode==='pulse' ? [-4,-2] : [-4])) {
      const a = await test(pair[0],false,normalise,mode,shift);
      const b = await test(pair[1],true,normalise,mode,shift);
      if (mode==='uniform') report.requests=[a.requests,b.requests];
      if (mode==='pulse') {
        if (shift===-2) report.pulsePlanes=b.peaks;
      } else report[mode]={sample:[a.value,b.value],supported:[a.n,b.n]};
    }
  }
  await assert.rejects(pair[1].tile(provider('fault'),0,0,256,17,-4),/Missing generated donor/);
  console.log(JSON.stringify({passed:true,order:['stock','exact'],...report,missingRefused:true}));
  process.exitCode=0;
}
main().catch(()=>console.error(stage));
