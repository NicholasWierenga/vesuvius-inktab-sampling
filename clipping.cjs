'use strict';
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Exact Chunk Planner contributors
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {compileFunction} = require('node:vm');

function check(ok) { if (!ok) throw Error('clipping regression'); }
function pinned(text, hash) {
  check(createHash('sha256').update(text).digest('hex') === hash);
  return text;
}
function source(name, hash) {
  const file = path.resolve(__dirname, name);
  check(!/^[/\\]{2}/.test(file));
  const info = fs.lstatSync(file);
  check(info.isFile() && info.size <= 1048576 && fs.realpathSync.native(file) === file);
  return pinned(fs.readFileSync(file, 'utf8').replaceAll('\r\n','\n'), hash);
}

// The published checker auto-runs. Take only its pinned reader factory.
function readers() {
  check(process.argv.length === 3 && process.versions.node.startsWith('26.'));
  check(process.permission && ['fs.write','net','worker','child','addons'].every(
    key => !process.permission.has(key)));
  const text = source('one-step/check.cjs',
    '70dfae0e006d0a8f9ef5524c39e8d88aebdcdba84f4b1bb8235509ff213fba1c');
  const start = text.indexOf('function readers() {'), end = text.indexOf('\n}\n', start);
  check(start > 0 && end > start && start === text.lastIndexOf('function readers() {'));
  return compileFunction("'use strict'; let stage;\n" + text.slice(start,end+2) + '\nreturn readers();',
    ['assert','source','pinned','compileFunction'])(check,source,pinned,compileFunction);
}

// Invert the chart at each block pixel. Each block is a complete 64-cube.
function block(by, bx, extra) {
  const b = new Uint8Array(64**3);
  for (let p=0; p<4096; p++) {
    const col = bx*64 + p%64 - 63, row = by*64 + Math.floor(p/64) - 65;
    if (col<0 || col>=64 || row<0 || row>=64) continue;
    if (col===0 && row===63) b[39*4096+p] = extra;
    else {
      b[32*4096+p] = b[48*4096+p] = 240;
      if (64*row+col < 2951) b[34*4096+p] = 240;
    }
  }
  return b;
}

async function read({Sheet}, extra, expected) {
  const pending = new Set(expected.split(' '));
  const V = {shape:[64,192,128], chunk(z,y,x) {
    check(z===0 && [0,1,2].includes(y) && [0,1].includes(x));
    check(pending.delete(''+z+y+x));
    return block(y,x,extra);
  }};
  const s = new Sheet('demo',[63,126,63,126],[65,65,128,128],[40,40,40,40],2,2,63);
  const t = await s.tile(V,0,0,256,17,0);
  check(!pending.size);
  check(t.mask instanceof Uint8Array && t.mask.length===N && t.vol instanceof Uint8Array && t.vol.length===17*N);
  return t;
}

const N = 256*256, target = 63*256;
function verifyRaw(u,r,off) {
  check(u.n===4095 && r.n===4096 && off.n===4095);
  for (let i=0; i<N; i++) {
    const x=i%256, y=Math.floor(i/256), inside=x<64 && y<64;
    const common=inside && i!==target;
    check(r.mask[i]===Number(inside) && u.mask[i]===Number(common) && off.mask[i]===u.mask[i]);
    for (let d=0; d<17; d++) {
      const j=d*N+i;
      // 2,951 = 46 full rows and seven more sites.
      const third = d===2 && (y<46 || (y===46 && x<7));
      const v = common && (d===0 || d===16 || third) ? 240 : 0;
      check(u.vol[j]===v && off.vol[j]===v);
      check(r.vol[j]===(i===target && d===7 ? 240 : v));
    }
  }
}

function order(raw, flip) {
  const out = new Uint8Array(raw.length);
  for (let d=0; d<17; d++)
    out.set(raw.subarray(d*N,(d+1)*N),(flip ? 16-d : d)*N);
  return out;
}

function compare(u,r,normalise,flip) {
  const a=order(u.vol,flip), b=order(r.vol,flip);
  const av=normalise(a), bv=normalise(b);
  check(av instanceof Float32Array && bv instanceof Float32Array && av.length===17*N && bv.length===17*N);
  let inputs=0, shared=0, changed=0;
  for (let j=0; j<17*N; j++) {
    const i=flip ? (16-Math.floor(j/N))*N + j%N : j;
    check(a[j]===u.vol[i] && b[j]===r.vol[i]);
    check(av[j]===0 && bv[j]===(b[j] ? Math.fround(213.6) : 0));
    if (a[j]!==b[j]) {
      check(j===(flip ? 9 : 7)*N+target);
      inputs++;
    } else if (av[j]!==bv[j]) shared++;
    if (av[j]!==bv[j]) changed++;
  }
  check(inputs===1 && shared===11141 && changed===11142);

  // Keep the mismatch but remove a shared bright byte from both copies.
  for (const v of [a,b]) {
    const index=flip ? 16*N : 0;
    check(v[index]===240);
    v[index]=0;
    const below=normalise(v);
    check(below.length===17*N && below.every(x=>x===0));
  }
}

async function main() {
  const [stock,exact,normalise] = readers();
  const u = await read(stock,240,'000 001 010 011 021');
  const r = await read(exact,240,'010 011 020 021');
  const off = await read(exact,0,'010 011 020 021');
  verifyRaw(u,r,off);
  for (const flip of [false,true]) compare(u,r,normalise,flip);
  process.stdout.write('PASS raw_changed=1 normalized_changed=11142 of_which_same_raw=11141 per_order zero_control=equal below_boundary=0\n');
  process.exitCode=0;
}
process.exitCode=1;
main().catch(() => process.stderr.write('STOP check pinned inputs and clipping regression\n'));
