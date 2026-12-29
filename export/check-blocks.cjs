'use strict';

// Optional read-only check of the exact reader's reached windows.
// No job, model, output module, image, retry or automatic export.
const fs = require('node:fs');
const path = require('node:path');
const {types} = require('node:util');
const {performance} = require('node:perf_hooks');
const {createHash} = require('node:crypto');
const {compileFunction} = require('node:vm');
const CORE = 'b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af';
const sha = b => createHash('sha256').update(b).digest('hex');
const stat = {bigint:true};
const need = ok => { if (!ok) throw Error('Input refused'); };
const same = (a,b) => ['dev','ino','size','mtimeNs','ctimeNs','nlink'].every(k => a[k] === b[k]);

function direct(p, dir) {
  need(typeof p === 'string' && p.length <= 4096 && !/[\x00-\x1f*,?]/.test(p) &&
       path.isAbsolute(p) && p !== path.dirname(p) && p === path.resolve(p) &&
       !/^[/\\]{2}/.test(p));
  const s = fs.lstatSync(p,stat);
  need(s.ino !== 0n && (dir ? s.isDirectory() : s.isFile() && s.nlink === 1n) &&
       fs.realpathSync.native(p) === p);
  return s;
}

function read(file, limit) {
  const s = direct(file,false);
  need(s.size > 0n && s.size <= BigInt(limit));
  const b = Buffer.alloc(Number(s.size));
  const fd = fs.openSync(file,fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0));
  try {
    need(same(s,fs.fstatSync(fd,stat)));
    for (let i=0; i<b.length;) {
      const n = fs.readSync(fd,b,i,b.length-i,i);
      need(n>0);
      i+=n;
    }
    need(same(s,fs.fstatSync(fd,stat)) && same(s,direct(file,false)));
  } finally { fs.closeSync(fd); }
  return b;
}

// JSON.parse validates syntax first. Match object keys in that valid text
// so a repeated declaration cannot silently replace the first one.
function json(bytes) {
  const text = new TextDecoder('utf8',{fatal:true}).decode(bytes);
  const value = JSON.parse(text), objects = [];
  for (const [token] of text.matchAll(/[{}]|"(?:[^"\\]|\\.)*"(?:\s*:)?/g)) {
    if (token === '{') objects.push(new Set());
    else if (token === '}') objects.pop();
    else if (token.endsWith(':')) {
      const name = JSON.parse(token.slice(0,-1)), keys = objects.at(-1);
      need(!keys.has(name));
      keys.add(name);
    }
  }
  return value;
}

function readers() {
  // The failure diagnostic relies on the insertion order of this provider.
  const base = path.join(__dirname,'kit','stream','command');
  const mesh = path.join(base,'mesh.cjs'), blocks = path.join(base,'blocks.cjs');
  need(sha(read(mesh,65536)) === '734f1cd4a81372831187250c51c0a8278e060268fe09327d1fb35d082a01888d');
  need(sha(read(blocks,65536)) === 'c7b87b458ac5663aaf0cd2ef08e7f7b178c737a7802d25087459f61897310879');
  const {loadMesh, checkDirectory} = require(mesh);
  return {loadMesh, checkDirectory, openBlocks:require(blocks).openBlocks};
}

function sample(t, width, height) {
  const bytes = (a,n) => types.isUint8Array(a) && a.length === n &&
    !types.isSharedArrayBuffer(a.buffer) && !a.buffer.resizable;
  need(bytes(t.mask,65536) && (t.vol === null || bytes(t.vol,17*65536)));
  let n = 0;
  for (let i=0; i<65536; i++) {
    let hit = 0;
    if (t.vol) for (let d=i; d<t.vol.length; d+=65536) {
      if (t.vol[d]) { hit=1; break; }
    }
    need(t.mask[i] === hit && (!hit || (i%256 < width && (i>>8) < height)));
    n+=hit;
  }
  need(n === t.n);
  return n;
}

// All requests in a failed batch reject together. The first rejecting
// Promise need not correspond to the file that failed. In this exact
// reader each unique key is requested once, in Map insertion order.
function missing(err, keys, before, after, profile, root, mount) {
  if (err?.message !== 'Undeclared missing block or directory' || before.failed ||
      !after.failed || after.batches !== before.batches+1 ||
      after.outside !== before.outside || after.calls-before.calls !== keys.length) return;
  const i = after.reads-before.reads + after.empty-before.empty;
  if (!keys[i] || new Set(keys.map(k => k.join('.'))).size !== keys.length) return;
  const [z,y,x] = keys[i];
  const [nz,ny,nx] = profile.shape.map(d => Math.ceil(d/64));
  if (!(z>=0 && z<nz && y>=0 && y<ny && x>=0 && x<nx)) return;
  const id = (z*ny+y)*nx+x;
  if (profile.emptyRuns?.some(([start,n]) => id>=start && id<start+n)) return;
  need(same(mount,direct(root,true)));
  try { fs.lstatSync(path.join(root,keys[i].join('.')+'.raw')); }
  catch (e) { if (e.code === 'ENOENT' && same(mount,direct(root,true))) return keys[i]; }
}

async function attempt(sheet, V, profile, root, mount, {x,y,shift}) {
  const before = V.stats, keys = [];
  let active=0, wake;
  function settled() { active--; if (!active && wake) wake(); }
  const view = {shape:V.shape, name:V.name, chunk(z,y,x) {
    if (keys.length<128) keys.push([z,y,x]);
    const p = V.chunk(z,y,x);  // preserve the original synchronous burst
    ++active;
    p.then(settled,settled);
    return p;
  }};
  let tile, failure;
  try { tile = await sheet.tile(view,x,y,256,17,shift); }
  catch (error) { failure = error; }
  await V.drain();
  if (active) await new Promise(resolve => { wake=resolve; });
  const after = V.stats;
  if (after.failed) {
    const block = missing(failure,keys,before,after,profile,root,mount);
    if (block) return {block};
    const msg = failure?.message;
    const reason = msg === 'Tile block allowance exceeded' ? 'burst-limit' :
      msg === 'Declared empty block has a file' ? 'conflicting-fill' :
      msg === 'Nonzero block padding' ? 'block-padding' : 'block-read';
    return {reason};
  }
  if (after.outside !== before.outside) return {reason:'outside-request'};
  if (failure || !tile) return {reason:'sampling'};
  return {n:sample(tile,sheet.W-x,sheet.H-y)};
}

function* starts(size) {
  const last = Math.max(0,size-256);
  for (let i=0; i<last; i+=128) yield i;
  yield last;
}

async function checkBlocks({core, mesh, blocks, volume, k}) {
  const start = performance.now();
  const info = {modelCalls:0};
  let phase='permissions', V, origin;
  function report(status, fields={}) {
    return {status,...info,blocks:V?.stats,elapsedMs:Math.round(performance.now()-start),...fields};
  }
  try {
    need(process.versions.node === '26.13.1' && process.permission &&
      ['net','fs.write','child','worker','addons'].every(p => !process.permission.has(p)));
    phase='arguments';
    need([1,5,7].includes(k));
    direct(mesh,true);
    const mount = direct(blocks,true);
    need(![mesh,blocks].some(d => [core,volume,d===mesh?blocks:mesh].some(
      p => p===d || p.startsWith(d+path.sep))));
    phase='kit';
    const {loadMesh, checkDirectory, openBlocks} = readers();
    phase='prepared-core';
    const source=read(core,45632), win=Object.create(null);
    need(source.length===45632 && sha(source)===CORE);
    compileFunction(source.toString('utf8'),['window','fetch','navigator'])(win);
    const C = win.InkCore;
    need(C.TILE===256 && typeof C._normalise==='function');
    phase='volume';
    const desc = read(volume,2097152);
    const profile = json(desc);
    need(profile && Object.keys(profile).every(n => ['name','shape','emptyRuns'].includes(n)) &&
      typeof profile.name==='string' && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,255}$/.test(profile.name));
    V = await openBlocks({...profile,root:blocks,maxBlocks:128});
    phase='mesh';
    const names = ['x.tif','y.tif','z.tif','meta.json'];
    let parts;
    const sheet = await loadMesh({tifxyz(files, originalFiles) {
      parts = names.map(n => sha(new Uint8Array(originalFiles[n])));
      return C.tifxyz(files);
    }},mesh);
    const {W,H}=sheet;
    need(sheet instanceof C.Sheet && sheet.tile===C.Sheet.prototype.tile &&
         sheet.sign===1 && W*H<=134217728);
    const count = n => 1 + Math.ceil(Math.max(n-256,0)/128);
    const total = count(W)*count(H);
    Object.assign(info,{W,H,k,total,maxCalls:2*k*total,done:0,attempts:0,windows:0,blanks:0,equivalentCalls:0});

    function confirm() {
      phase='input-recheck';
      checkDirectory(mesh);
      need(sha(read(core,45632))===CORE && read(volume,2097152).equals(desc) &&
        names.every((n,i) => sha(read(path.join(mesh,n),i===3?65536:4259840))===parts[i]) &&
        same(mount,direct(blocks,true)));
    }

    for (const y of starts(H)) for (const x of starts(W)) {
      for (let j=0; j<k; ++j) {
        origin={index:info.done,x,y,shift:2*j+1-k};
        phase='sample';
        ++info.attempts;
        const q = await attempt(sheet,V,profile,blocks,mount,origin);
        if (q.block || q.reason) {
          confirm();
          return q.block ? report('missing',{origin,block:q.block,callsBeforeFailure:info.equivalentCalls})
                         : report('refused',{origin,reason:q.reason});
        }
        if (!q.n) { ++info.blanks; break; }
        ++info.windows;
        info.equivalentCalls+=2;
      }
      ++info.done;
    }
    origin=undefined;
    phase='counts';
    need(info.done===total && info.attempts===info.windows+info.blanks &&
         info.equivalentCalls<=info.maxCalls && !V.stats.failed);
    confirm();
    return report('readable');
  } catch {
    return report('refused',{reason:phase,origin});
  }
}

module.exports = {checkBlocks};
if (require.main === module) {
  process.exitCode = 2;
  const [core,mesh,blocks,volume,preset]=process.argv.slice(2);
  const k = process.argv.length===7 && ['1','5','7'].includes(preset) ? Number(preset) : 0;
  checkBlocks({core,mesh,blocks,volume,k}).then(result => {
    const ok = result.status === 'readable';
    const out = ok ? process.stdout : process.stderr;
    out.write(JSON.stringify(result)+'\n', error => { if (!error && ok) process.exitCode=0; });
  });
}
