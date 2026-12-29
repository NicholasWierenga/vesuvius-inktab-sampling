'use strict';

// One stationary, preverified local source. Stock Sheet.tile issues its
// chunk requests together before awaiting them. Await one tile at a time.
// No cross-tile cache. Each returned block is borrowed read-only.
const fs = require('node:fs');
const path = require('node:path');
const SIZE = 64 ** 3;
const stat = {bigint: true};

function need(ok, why) {
  if (!ok) throw new Error(why);
}

function canonical(root) {
  need(typeof root === 'string' && !root.includes('\0'), 'Invalid block root');
  if (process.platform === 'win32') {
    root = root.replaceAll('/', '\\');
    need(/^[A-Za-z]:\\/.test(root) && !/[<>:"|?*]/.test(root.slice(2)) &&
      !/[ .](?:\\|$)/.test(root), 'Use a local drive path');
  }
  need(path.isAbsolute(root) && !/^[/\\]{2}/.test(root) &&
    root !== path.parse(root).root && path.resolve(root) === root, 'Use an absolute block directory');
  return root;
}

function identity(file, directory, previous) {
  const info = fs.lstatSync(file, stat);
  need(fs.realpathSync.native(file) === file && (directory ? info.isDirectory() :
    info.isFile() && info.nlink === 1n && info.size === BigInt(SIZE)), 'Indirect or invalid block source');
  same(info, previous);
  return info;
}

function same(info, previous) {
  need(info.ino !== 0n && (!previous || ['dev','ino','size','mtimeNs','ctimeNs','nlink']
    .every(k => info[k] === previous[k])), 'Block source changed');
}

// Sorted [first,count] intervals use dense X-fast grid ordinals.
function declarations(runs, count) {
  need(Array.isArray(runs) && runs.length <= 65536, 'Invalid empty-run table');
  const pairs = [];
  let end = 0;
  for (const pair of runs) {
    need(Array.isArray(pair) && pair.length === 2, 'Expected [first,count]');
    const [start, n] = pair;
    need(Number.isSafeInteger(start) && start >= end && Number.isSafeInteger(n) &&
      n > 0 && n <= count - start, 'Invalid empty-run range');
    end = start + n;
    pairs.push([start,end]);
  }
  return key => {
    let lo = 0, hi = pairs.length;
    while (lo < hi) {
      const m = (lo + hi) >>> 1;
      if (pairs[m][0] > key) hi = m;
      else lo = m + 1;
    }
    return lo > 0 && key < pairs[lo-1][1];
  };
}

function materialize(root, shape, item, empty) {
  const {z,y,x} = item;
  const file = path.join(root, z + '.' + y + '.' + x + '.raw');
  if (empty) {
    try { fs.lstatSync(file, stat); }
    catch (err) { if (err.code === 'ENOENT') return null; throw err; }
    throw new Error('Declared empty block has a file');
  }
  const before = identity(file, false);
  const flags = fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0) |
                (fs.constants.O_NONBLOCK || 0);
  const data = new Uint8Array(SIZE);
  const fd = fs.openSync(file, flags);
  try {
    same(fs.fstatSync(fd, stat), before);
    for (let p = 0; p < SIZE;) {
      const n = fs.readSync(fd, data, p, SIZE - p, p);
      need(n > 0, 'Short block');
      p += n;
    }
    same(fs.fstatSync(fd, stat), before);
    identity(file, false, before);
  } finally {
    fs.closeSync(fd);
  }
  const Z = shape[0] - 64*z, Y = shape[1] - 64*y, X = shape[2] - 64*x;
  if (Math.min(X,Y,Z) < 64) for (let i = 0; i < SIZE; ++i)
    if (data[i] && ((i >>> 12) >= Z || ((i >>> 6) & 63) >= Y || (i & 63) >= X))
      throw new Error('Nonzero block padding');
  return data;
}

async function openBlocks({ root, name, shape, emptyRuns = [], maxBlocks = 128 }) {
  root = canonical(root);
  need(typeof name === 'string' && name.trim() && !name.includes('\0'), 'Missing volume name');
  need(Array.isArray(shape) && shape.length === 3, 'Expected ZYX shape');
  shape = Object.freeze([...shape]);
  need(shape.every(n => Number.isSafeInteger(n) && n > 0 && n <= 262144), 'Invalid ZYX shape');
  need(Number.isSafeInteger(maxBlocks) && maxBlocks > 0 && maxBlocks <= 256, 'Invalid tile allowance');
  const [nz,ny,nx] = shape.map(n => Math.ceil(n/64));
  const empty = declarations(emptyRuns, nz*ny*nx);
  let mounted;
  try { mounted = identity(root, true); }
  catch { throw new Error('Cannot bind local block directory'); }

  let batch = null, failure = null;
  const totals = {batches:0, calls:0, reads:0, empty:0, outside:0, peakBlocks:0};
  function makeBatch() {
    const items = new Map();
    ++totals.batches;
    // Defer all reads until this synchronous request burst has passed
    // admission. In-grid reads resolve together or fail together.
    const done = Promise.resolve().then(() => {
      try {
        if (failure) return;
        identity(root, true, mounted);
        for (const [id,item] of items) {
          item.data = materialize(root, shape, item, empty(id));
          if (item.data === null) totals.empty++;
          else totals.reads++;
        }
        identity(root, true, mounted);
      } catch (e) {
        failure = e.code === 'ENOENT' ? new Error('Undeclared missing block or directory') :
          e.code ? new Error('Local block access failed') : e;
      } finally {
        items.clear();
        batch = null;
      }
    });
    return {items,done};
  }

  function chunk(z,y,x) {
    if (failure) return Promise.reject(failure);
    ++totals.calls;
    if (![z,y,x].every(Number.isSafeInteger))
      return Promise.reject(failure = new Error('Expected integer block address'));
    if (z < 0 || y < 0 || x < 0 || z >= nz || y >= ny || x >= nx) {
      ++totals.outside;
      return Promise.resolve(null);
    }
    const id = (z*ny + y)*nx + x;
    if (!batch) batch = makeBatch();
    const {items,done} = batch;
    if (items.has(id)) return items.get(id).reply;
    if (items.size >= maxBlocks)
      return Promise.reject(failure = new Error('Tile block allowance exceeded'));
    const item = {z,y,x};
    item.reply = done.then(() => {
      if (failure) throw failure;
      return item.data;
    });
    items.set(id,item);
    totals.peakBlocks = Math.max(totals.peakBlocks, items.size);
    return item.reply;
  }

  // Settlement barrier only. Read failures are reported on chunk promises.
  return Object.freeze({name, shape, chunk,
    async drain() { if (batch) await batch.done; },
    get stats() { return Object.freeze({...totals, failed:failure !== null}); }
  });
}

module.exports = {openBlocks};
