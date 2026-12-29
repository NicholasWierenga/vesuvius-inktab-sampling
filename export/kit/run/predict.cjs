'use strict';
// One trusted local parent owns the CPU session. This module never opens
// a descriptor. Both streams must be dedicated binary pipes for one job.
const {createHash} = require('node:crypto');
const {types} = require('node:util');
const {endianness} = require('node:os');
const {performance} = require('node:perf_hooks');
const used = new WeakSet();
const PIXELS = 256 * 256, INPUT = 17 * PIXELS, HEAD = 32;
const MODEL = 'argus-v3';

function need(ok) {
  if (!ok) throw new Error('Local prediction refused');
}
function finite(a, n) {
  need(types.isFloat32Array(a) && a.length === n &&
       types.isArrayBuffer(a.buffer) && !a.buffer.resizable);
  for (let i=0; i<n; ++i) need(Number.isFinite(a[i]));
}
function frame(tag, seq, x, y, shift, direction, size) {
  const h = Buffer.alloc(HEAD);
  h.write(tag,0,4,'ascii');
  h.writeUInt32LE(seq,4);
  h.writeUInt32LE(x,8);
  h.writeUInt32LE(y,12);
  h.writeInt32LE(shift,16);
  h.writeUInt32LE(direction,20);
  h.writeUInt32LE(size,24);
  return h;  // Last four bytes are zero.
}
function transport(rx, tx, timeoutMs) {
  need(endianness() === 'LE' && Number.isSafeInteger(timeoutMs) && timeoutMs >= 1 &&
       timeoutMs <= 600000 && rx !== tx && !used.has(rx) && !used.has(tx));
  need(rx.readable && !rx.readableEnded && !rx.destroyed && !rx.isTTY &&
       !rx.readableEncoding && !rx.readableObjectMode && !rx.readableLength &&
       !rx.listenerCount('data') && !rx.listenerCount('readable') &&
       tx.writable && !tx.writableEnded && !tx.destroyed && !tx.isTTY &&
       !tx.writableObjectMode && !tx.writableLength);
  used.add(rx);
  used.add(tx);
  let pending = null, failed = false, ended = false, sealed = false;

  function refuse() {
    if (failed || sealed) return;
    failed = true;
    const p = pending;
    pending = null;
    if (p) {
      clearTimeout(p.timer);
      p.reject(new Error('Predictor pipe incomplete'));
    }
    // Only these two exclusive endpoints. The parent owns lifetime limits.
    try { rx.destroy(); } catch {}
    try { tx.destroy(); } catch {}
  }
  function live() { need(!failed && !sealed); }
  function check(p) {
    if (pending !== p || !p.written || !p.returned || !p.drained ||
        p.used !== p.body.length + HEAD || (p.last && !ended)) return;
    if (performance.now() >= p.until) return refuse();
    clearTimeout(p.timer);
    pending = null;
    if (p.last) sealed = true;
    p.resolve();
  }

  rx.on('error', refuse);
  tx.on('error', refuse);
  rx.once('close', () => { if (!ended) refuse(); });
  tx.once('close', refuse);
  tx.once('finish', refuse);
  rx.once('end', () => {
    ended = true;
    const p = pending;
    if (!p || !p.last || p.used !== HEAD+p.body.length) return refuse();
    check(p);
  });
  tx.on('drain', () => {
    if (pending) { pending.drained = true; check(pending); }
  });
  rx.on('data', b => {
    const p = pending;
    if (!p || !Buffer.isBuffer(b) || !b.length || b.length > HEAD+p.body.length-p.used)
      return refuse();
    let i = 0;
    while (p.used < HEAD && i < b.length) {
      if (p.header[p.used++] !== b[i++]) return refuse();
    }
    if (i < b.length) {
      p.body.set(b.subarray(i),p.used-HEAD);
      p.used += b.length-i;
    }
    check(p);
  });

  function exchange(bytes, header, body, last) {
    live();
    need(!pending && !ended);
    return new Promise((resolve,reject) => {
      const p = pending = {resolve,reject,body,header,last,used:0,drained:false,
                           until:performance.now()+timeoutMs};
      p.timer = setTimeout(refuse,timeoutMs);
      try {
        const ready = tx.write(bytes, error => {
          if (error) return refuse();
          p.written = true;
          check(p);
        });
        p.returned = true;
        p.drained = p.drained || ready === true;
        check(p);
      } catch { refuse(); }
    });
  }
  return {live, exchange, refuse};
}

function ordinalAt(x, y, w, h) {
  function column(u, n) {
    const last = Math.max(0, n-256);
    need(Number.isSafeInteger(u) && u >= 0 && u <= last && (u === last || !(u % 128)));
    return Math.ceil(u/128);
  }
  return column(y,h)*Math.max(1, Math.ceil(w/128)-1) + column(x,w);
}

// Supply the existing bridge, evidence-wrapped output, pinned ordinary sheet,
// stable local provider and normalization. No predictor path or executable.
async function runPipe(options, {fromParent=process.stdin, toParent=process.stdout,
                                 timeoutMs=90000, maxCalls} = {}) {
  need(process.versions.node === '26.13.1' && process.permission &&
       ['net','child','worker','addons'].every(k => !process.permission.has(k)));
  const {bridge, output, beforeAck, sheet, V, normalise, k, model, id, volume, mean, dest, signal} = options;
  const {W,H} = sheet;
  need(typeof beforeAck === 'function' && model === MODEL && [1,5,7].includes(k) && typeof bridge?.runToDisk === 'function' &&
       typeof output?.create === 'function' && [W,H].every(n => Number.isSafeInteger(n) &&
       n >= 1 && n <= 65536) && W*H <= 134217728);
  const total = Math.max(1,Math.ceil(W/128)-1)*Math.max(1,Math.ceil(H/128)-1);
  need(Number.isSafeInteger(maxCalls) && maxCalls >= 0 && maxCalls % 2 === 0);
  const cap = Math.min(maxCalls,2*k*total);
  const wire = transport(fromParent,toParent,timeoutMs);
  const digest = createHash('sha256');
  const prefixes = [];
  let state='opening', calls=0, windows=0, blanks=0, live=0;

  // The very next legal address comes from accepted band pushes, not
  // from a jump in request ordinals. A blank consumes no wire records.
  function address(x,y,shift) {
    need(prefixes.length < total && ordinalAt(x,y,W,H) === prefixes.length &&
         shift === 2*live + 1 - k);
  }
  function onAttempt(x,y,shift,n) {
    wire.live();
    address(x,y,shift);
    need(state === 'open' && Number.isInteger(n) && n >= 0 && n <= PIXELS &&
         calls === 2*windows + (n ? 2 : 0));
    if (n) { windows++; live++; } else blanks++;
    if (!n || live === k) { prefixes.push(live); live = 0; }
  }
  let writer, rollback, proof, completed;
  async function predict(input, addr) {
    try {
      wire.live();
      need(state === 'open' && calls < cap && addr.model === MODEL);
      state = 'predicting';
      const {x,y,shift,direction} = addr, reverse = calls % 2;
      address(x,y,shift);
      need(calls === 2*windows + reverse &&
           direction === (reverse ? 'reverse' : 'forward'));
      finite(input,INPUT);
      const packet = Buffer.allocUnsafe(HEAD + INPUT*4);
      frame('INQ1',calls,x,y,shift,reverse,INPUT*4).copy(packet);
      packet.set(new Uint8Array(input.buffer,input.byteOffset,input.byteLength),HEAD);
      const reply = new Float32Array(PIXELS), body = new Uint8Array(reply.buffer);
      const header = frame('INR1',calls,x,y,shift,reverse,body.length);
      digest.update(packet);
      await wire.exchange(packet,header,body,false);
      wire.live();
      need(state === 'predicting');
      finite(reply,PIXELS);
      digest.update(header).update(body);
      ++calls;
      state = 'open';
      return reply;
    } catch (error) {
      wire.refuse();
      throw error;
    }
  }
  function abort() {
    wire.refuse();
    if (!rollback && writer && !completed) {
      state = 'failed';
      rollback = Promise.resolve().then(() => writer.abort());
    }
    return rollback;
  }
  const guarded = Object.freeze({
    async create(spec,capture,target) {
      wire.live();
      need(state === 'opening' && capture.model === MODEL && spec.W === W &&
           spec.H === H && spec.k === k && target === dest);
      state = 'creating';
      writer = await output.create(spec,capture,target);
      wire.live();
      need([writer?.row,writer?.finish,writer?.abort].every(f => typeof f === 'function'));
      state = 'open';
      return Object.freeze({
        row(row) {
          wire.live();
          need(state === 'open' && !(calls % 2));
          return writer.row(row);
        },
        async finish(r) {
          wire.live();
          need(state === 'open' && !(calls % 2) && r.W === W && r.H === H && r.k === k &&
               r.total === total && r.done === total && prefixes.length === total && !live &&
               calls === 2*windows && r.windows === windows && r.blanks === blanks &&
               r.attempts === windows+blanks);
          state = 'closing';
          const hash = digest.digest(), ack = Buffer.alloc(32);
          const verifyTerminal = await beforeAck({
            calls,windows,blanks,attempts:r.attempts,total,done:r.done,
            prefixes:Object.freeze(prefixes),transcript:hash.toString('hex')
          });
          wire.live();
          need(state === 'closing' && typeof verifyTerminal === 'function');
          const terminal = Buffer.concat([frame('INF1',calls,W,H,k,0,32),hash]);
          await wire.exchange(terminal,frame('INA1',calls,W,H,k,0,32),ack,true);
          need(ack.equals(hash) && state === 'closing');
          verifyTerminal();
          proof = Object.freeze({calls,windows:calls/2,transcript:hash.toString('hex'),
                                 acknowledged:true,replyEOF:true});
          const files = await writer.finish(r);
          completed = {result:r,files};
          state = 'finished';
          return files;
        },
        abort
      });
    }
  });
  try {
    const admission = Object.freeze({
      get aborted() {
        wire.live();
        return Boolean(signal?.aborted);
      }
    });
    const response = await bridge.runToDisk({sheet,V,normalise,predict,onAttempt,k,id,model,volume,
                                              mean,dest,signal:admission,output:guarded});
    need(state === 'finished' && response.result === completed.result &&
         response.files === completed.files);
    return Object.freeze({...completed,service:proof});
  } catch (error) {
    try { await abort(); }
    catch (cleanup) { throw new AggregateError([error,cleanup],'Local prediction cleanup failed'); }
    throw error;
  }
}

module.exports = Object.freeze({runPipe});
