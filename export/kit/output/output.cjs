'use strict';
// A single serial consumer of final, top-to-bottom weighted rows.
const {types} = require('node:util');
const {createHash} = require('node:crypto');
const {capture,summarize} = require('./score.cjs');
const {createPngPair} = require('./png.cjs');
const {staging} = require('./disk.cjs');

function check(ok) {
  if (!ok) throw Error('Inconsistent row or completion');
}
function size(n) { return Number.isInteger(n) && n > 0 && n <= 65536; }
function axis(n) { return 1 + Math.ceil(Math.max(n - 256, 0) / 128); }
function tone(p) {
  if (p <= .25) return 235;
  if (p >= .80) return 0;
  return Math.trunc(235 - 235*((p-.25)/.55));
}

function create(spec, metadata, dest) {
  const {W,H,k} = spec;
  check(size(W) && size(H) && [1,5,7].includes(k));
  check(spec.sign === undefined || spec.sign === 1);
  const {id,model,volume,mean,sign,slot,shifts} = metadata;
  check(sign === 1 && slot === 1);
  const sequence = Array.from({length:k}, (_,j) => 2*j+1-k);
  const cap = capture({id,model,volume,mean,sign,slot,
    shifts:shifts === undefined ? sequence : shifts});
  check(cap.shifts.length === k);
  const total = axis(W)*axis(H);
  const hits = [0,0], hash = [createHash('sha256'), createHash('sha256')];
  const gray = [new Uint8Array(W), new Uint8Array(W)], alpha = new Uint8Array(W);
  const scan = Buffer.alloc(1+2*W);
  let next = 0, pixels = 0, state = 'open', active;
  function live() { check(state === 'busy'); }
  const disk = staging(dest,W,H,live);
  const png = createPngPair({W,H,write:disk.write});

  function render({y,wt,sum}) {
    check(y === next && y < H && Array.isArray(sum) && sum.length === 2);
    const [a,b] = sum;
    for (const plane of [wt,a,b]) {
      check(types.isFloat32Array(plane) && plane.length === W &&
            types.isArrayBuffer(plane.buffer) && !plane.buffer.resizable);
    }
    for (let x=0; x<W; x++) {
      const w=wt[x], m=a[x], f=b[x];
      check(Number.isFinite(w) && w>=0 && m>=0 && m<=w && f>=0 && f<=w);
      if (w===0) {
        alpha[x] = gray[0][x] = gray[1][x] = 0;
        continue;
      }
      pixels++;
      alpha[x] = 255;
      const p=m/w, q=f/w;
      if (p>.7) hits[0]++;
      if (q>.7) hits[1]++;
      gray[0][x] = tone(p);
      gray[1][x] = tone(q);
    }
    // Digest each canonical scanline before the encoder splits the stream.
    for (let j=0; j<2; j++) {
      for (let x=0; x<W; x++) {
        scan[2*x+1] = gray[j][x];
        scan[2*x+2] = alpha[x];
      }
      hash[j].update(scan);
    }
  }

  function completion(r) {
    check(next === H && r.W === W && r.H === H && r.k === k &&
          r.total === total && r.done === total && r.pixels === pixels);
    check((r.sign === undefined || r.sign === 1) && !r.failed && !r.stopped &&
          !r.aborted && !r.interrupted && !r.cancelled && !r.canceled && !r.partial &&
          !r.swap && !r.orientation_swapped && r.complete !== false && r.ok !== false &&
          (r.run_state === undefined || r.run_state === 'complete'));
    const status = pixels ? 'complete' : 'no-support';
    check(r.status === undefined || r.status === status);
    const {attempts,windows,blanks} = r;
    check([attempts,windows,blanks].every(n => Number.isSafeInteger(n) && n >= 0));
    check(blanks <= total && windows+blanks === attempts &&
          windows >= k*(total-blanks) && attempts <= total*k);
    // A partially cropped tile can be supported only in its padding.
    check(pixels <= windows*Math.min(256,W)*Math.min(256,H) &&
          (pixels || !windows || W<256 || H<256));
    const info = summarize(cap,{W,H,done:total,total,pixels,hits});
    check(r.hits?.length === 2 && r.score?.length === 2 && r.choice === info.choice);
    for (const j of [0,1]) {
      check(Object.is(r.hits[j],hits[j]) && Object.is(r.score[j],info.score[j]));
    }
    return {info, status, attempts, windows, blanks};
  }

  // The first overlapping operation poisons the open attempt. An abort
  // before commit prevents a pending operation from exposing a ready tree.
  function perform(final, value) {
    if (state !== 'open') {
      if (state === 'busy') state = 'failed';
      return Promise.reject(Error('Closed or overlapping output operation'));
    }
    state = 'busy';
    active = (async () => {
      try {
        await Promise.resolve(); // Install the active promise before touching caller objects.
        live();
        if (!final) {
          render(value);
          value = null;
          live();
          if (!next) await disk.start();
          await png.push(next,gray[0],gray[1],alpha);
          live();
          next++;
          state = 'open';
          return;
        }
        const {info,status,attempts,windows,blanks} = completion(value);
        value = null;
        live();
        await png.finish();
        live();
        const raw = hash.map(h => h.digest('hex'));
        const directory = await disk.seal(info,png.bytesEach,raw);
        live();
        const {choice,order,score,pngNames,primaryName,csvName} = info;
        const receipt = Object.freeze({
          directory,pngNames,csvName,primaryName,choice,order,score,
          status,pixels,hits:Object.freeze(hits.slice()),W,H,k,total,done:total,
          attempts,windows,blanks,pngBytesEach:png.bytesEach,csvBytes:info.csv.length
        });
        disk.commit();
        state = 'ready';
        return receipt;
      } catch {
        state = 'failed';
        try { await disk.close(); } catch { throw Error('Output close failed'); }
        throw Error('Output withheld');
      }
    })();
    return active;
  }
  async function abort() {
    if (state === 'ready') return;
    state = 'failed';
    if (active) await active.catch(() => {});
    await disk.close();
  }
  return Object.freeze({
    row: row => perform(false,row),
    finish: result => perform(true,result),
    abort
  });
}

module.exports = Object.freeze({create});
