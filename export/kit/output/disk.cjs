'use strict';
// Trusted private local parent, exclusive caller. Nothing is removed on refusal.
const path = require('node:path');
const native = require('node:fs');
const fs = require('node:fs/promises');
const {verifyPng} = require('./readback.cjs');

function need(ok) {
  if (!ok) throw Error('Output file check failed');
}

function staging(parent, W, H, live) {
  need(typeof parent === 'string' && path.isAbsolute(parent) &&
       !/^[/\\]{2}/.test(parent) && !/[\0\r\n*,?]/.test(parent));
  const root = path.resolve(parent);
  need(root !== path.parse(root).root && (parent === root || parent === root + path.sep));
  let temp, ready, sealed = false;
  const handles = [], parts = [], ids = [], offsets = [0, 0, 0];

  async function openPart(i) {
    live();
    parts[i] = path.join(temp, i + '.part');
    const fd = handles[i] = await fs.open(parts[i], 'wx', 0o600);
    const st = ids[i] = await fd.stat({bigint:true});
    need(st.isFile() && st.size === 0n && st.nlink === 1n);
  }

  async function start() {
    need(!temp && (await fs.lstat(root)).isDirectory() && await fs.realpath(root) === root);
    live();
    const owner = await fs.mkdtemp(path.join(root, 'inktab-'));
    temp = path.join(owner, 'staging.partial');
    ready = path.join(owner, 'ready');
    await fs.mkdir(temp, {mode:0o700});
    await openPart(0);
    await openPart(1);
  }

  async function write(i, bytes) {
    let at = 0;
    while (at < bytes.length) {
      live();
      const {bytesWritten:n} = await handles[i].write(bytes, at, bytes.length-at, offsets[i]);
      need(n > 0 && n <= bytes.length-at);
      offsets[i] += n;
      at += n;
    }
  }

  async function close() {
    let failed = false;
    for (let i=0; i<handles.length; i++) {
      if (!handles[i]) continue;
      try { await handles[i].close(); } catch { failed = true; }
      handles[i] = null;
    }
    need(!failed);
  }

  // Reopen each part. A returned view is valid only until the next read.
  async function inspect(i, expected, consume) {
    live();
    const check = st => need(st.isFile() && st.nlink === 1n &&
      st.size === BigInt(expected) && st.dev === ids[i].dev && st.ino === ids[i].ino);
    check(await fs.lstat(parts[i], {bigint:true}));
    const fd = await fs.open(parts[i], 'r');
    try {
      check(await fd.stat({bigint:true}));
      // A fixed read-ahead buffer avoids three physical reads per IDAT.
      const buf = Buffer.alloc(65558);
      let at=0, end=0, fetched=0;
      await consume(async n => {
        live();
        need(Number.isInteger(n) && n > 0 && n <= 65535);
        if (end-at < n) {
          buf.copyWithin(0, at, end);
          end -= at;
          at = 0;
          while (end < n) {
            live();
            const room = Math.min(buf.length-end, expected-fetched);
            need(room > 0);
            const {bytesRead:m} = await fd.read(buf, end, room, fetched);
            need(m > 0 && m <= room);
            end += m;
            fetched += m;
          }
        }
        const view = buf.subarray(at,at+n);
        at += n;
        return view;
      });
      need(at === end && fetched === expected && (await fd.read(buf, 0, 1, fetched)).bytesRead === 0);
      check(await fd.stat({bigint:true}));
    } finally {
      await fd.close();
    }
  }

  async function seal(info, bytesEach, raw) {
    need(!sealed && temp);
    const names = [...info.pngNames, info.csvName];
    need(new Set(names.map(s => s.toLowerCase())).size === 3);
    need(names.every(s => path.basename(s) === s && path.dirname(path.join(temp,s)) === temp));
    need(info.csv.length > 0 && info.csv.length <= 65535);
    need(offsets[0] === bytesEach && offsets[1] === bytesEach);
    await openPart(2);
    await write(2, info.csv);
    await close();
    for (const i of [0,1]) {
      await inspect(i, bytesEach, async read => {
        need(await verifyPng({W,H,read,rawSha256:raw[i]}));
      });
    }
    await inspect(2, info.csv.length, async read => {
      need((await read(info.csv.length)).equals(info.csv));
    });
    for (let i=0; i<3; i++) {
      live();
      await fs.rename(parts[i],path.join(temp,names[i]));
    }
    const remaining = new Set(names);
    for await (const entry of await fs.opendir(temp)) {
      need(entry.isFile() && remaining.delete(entry.name));
    }
    need(remaining.size === 0);
    live();
    sealed = true;
    return ready;
  }

  // No await between the last guard and the directory rename.
  function commit() {
    need(sealed && !native.lstatSync(ready,{throwIfNoEntry:false}));
    live();
    native.renameSync(temp,ready);
    sealed = false;
  }
  return {start, write, seal, commit, close};
}

module.exports = {staging};
