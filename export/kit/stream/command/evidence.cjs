'use strict';

// Single owner, fresh private job, no concurrent access. Keep the pins or
// their digest separately before handing the completed job to a reviewer.
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');

function check(ok) { if (!ok) throw Error('Invalid evidence handoff'); }
const sha = () => createHash('sha256');
const digest = data => sha().update(data).digest('hex');

function directory(dir) {
  check(path.isAbsolute(dir) && path.resolve(dir) === dir &&
        fs.realpathSync.native(dir) === dir && fs.lstatSync(dir).isDirectory());
}
function emptyJob(dir) {
  directory(dir);
  const it = fs.opendirSync(dir);
  try { check(it.readSync() === null); } finally { it.closeSync(); }
}
function same(a, b) {
  return b.isFile() && b.nlink === 1n &&
    ['dev','ino','size','mtimeNs','ctimeNs'].every(k => a[k] === b[k]);
}

// Read only the three writer-selected members during original finish.
// Never reconstruct a missing record from a directory supplied for review.
function wire(file, length, limit, scratch) {
  check(Number.isSafeInteger(length) && length > 0 && length <= limit);
  const opts = { bigint: true };
  const before = fs.lstatSync(file, opts);
  check(before.isFile() && before.nlink === 1n && before.size === BigInt(length));
  const fd = fs.openSync(file, 'r');
  try {
    check(same(before, fs.fstatSync(fd, opts)));
    const hash = sha();
    for (let left = Number(before.size); left > 0;) {
      const n = fs.readSync(fd, scratch, 0, Math.min(scratch.length, left), null);
      check(n > 0);
      hash.update(scratch.subarray(0, n));
      left -= n;
    }
    check(same(before, fs.fstatSync(fd, opts)) && same(before, fs.lstatSync(file, opts)));
    return hash.digest('hex');
  } finally { fs.closeSync(fd); }
}

function save(job, name, value, limit, scratch) {
  const bytes = Buffer.from(JSON.stringify(value) + '\n', 'utf8');
  check(bytes.length <= limit);
  const file = path.join(job, name), hash = digest(bytes);
  fs.writeFileSync(file, bytes, { flag: 'wx', mode: 0o600 });
  check(wire(file, bytes.length, limit, scratch) === hash);
  return hash;
}

function evidence(writer) {
  let used = false, seal;
  function create(spec, capture, dest) {
    check(!used);
    used = true;
    emptyJob(dest);
    const { W, H } = spec;
    check([W,H].every(n => Number.isInteger(n) && n > 0 && n <= 65536));
    check(Array.isArray(capture.mean) && capture.mean.length === 3 &&
          capture.mean.every(v => Number.isFinite(v) && Math.abs(v) < 2 ** 53));
    const hashes = [sha(), sha(), sha()];
    const bytes = Buffer.alloc(3 * W);
    const hits = [0, 0];
    let supported = 0, next = 0, committed = false;
    const out = writer.create(spec, capture, dest);

    async function row(frame) {
      const { y, wt, sum } = frame;
      check(y === next && y < H);
      // Bind the two display planes and common alpha before compression.
      // Keep division and threshold comparisons in Number precision.
      for (let x = 0; x < W; ++x) {
        const w = wt[x];
        if (w > 0) ++supported;
        bytes[2 * W + x] = w > 0 ? 255 : 0;
        for (let d = 0; d < 2; ++d) {
          const p = w > 0 ? sum[d][x] / w : 0;
          if (p > 0.7) ++hits[d];
          bytes[d * W + x] = !w || p >= 0.8 ? 0 :
            p <= 0.25 ? 235 : Math.trunc(235 - 235 * ((p - 0.25) / 0.55));
        }
      }
      for (let i = 0; i < 3; ++i) hashes[i].update(bytes.subarray(i * W, (i + 1) * W));
      await out.row(frame);
      ++next;
    }

    async function finish(result) {
      check(next === H && supported === result.pixels &&
            hits.every((n, i) => n === result.hits[i]));
      const files = await out.finish(result);
      committed = true; // A sidecar failure cannot revoke the committed writer.
      const { directory: dir, pngNames, primaryName, csvName } = files;
      const stage = path.dirname(dir);
      check(path.dirname(stage) === dest && path.basename(dir) === 'ready');
      directory(dest);
      directory(stage);
      directory(dir);
      check(Array.isArray(pngNames) && pngNames.length === 2 &&
            pngNames[result.choice] === primaryName);
      const names = [...pngNames, csvName];
      check(new Set(names).size === 3 && names.every(name =>
        typeof name === 'string' && name !== '.' && name !== '..' &&
        name.length > 0 && !/[\\/:\x00]/.test(name)));
      const scratch = Buffer.alloc(65536);
      const raw = H * (2 * W + 1);
      const limit = raw + Math.max(65536, Math.floor(raw / 8)) + 64 * H + 4096;
      const [png0, png1, csv] = names.map((name, i) =>
        wire(path.join(dir, name), i === 2 ? files.csvBytes : files.pngBytesEach,
             i === 2 ? 65535 : limit, scratch));
      const [gray0, gray1, alpha] = hashes.map(h => h.digest('hex'));
      const receipt = save(dest, 'receipt.json', { files, result, capture, spec }, 262144, scratch);
      seal = save(dest, 'pins.json',
        { receipt, supported, hits, gray0, gray1, alpha, png0, png1, csv }, 4096, scratch);
      return files;
    }

    async function abort() { if (!committed) await out.abort(); }
    return Object.freeze({ row, finish, abort });
  }
  function pinsHash() { check(seal !== undefined); return seal; }
  return Object.freeze({ create, pinsHash });
}

module.exports = { evidence };
