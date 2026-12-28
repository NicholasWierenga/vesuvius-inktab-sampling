'use strict';
const fs = require('node:fs'), path = require('node:path');
const { O_RDONLY, O_NOFOLLOW = 0, O_NONBLOCK = 0 } = fs.constants;
function need(ok) { if (!ok) throw Error('Expected a stable, ordinary app/core source pair'); }
function stamp(s, file) {
  need(s.ino !== 0n && (file ? s.isFile() && s.nlink === 1n && s.size > 0n && s.size <= 1048576n : s.isDirectory()));
  return [s.dev, s.ino, s.size, s.mtimeNs, s.ctimeNs].join('/');
}
function pair(root) {
  need(typeof root === 'string' && root.trim() && !root.split(/[\\/]/).includes('..'));
  if (process.platform === 'win32') need(!/^(?:[\\/]{2}|[A-Za-z]:(?![\\/]))/.test(root) && !root.slice(path.parse(root).root.length).includes(':'));
  const base = path.resolve(root), js = path.join(base, 'js');
  const files = [base, js, path.join(js, 'app.js'), path.join(js, 'core.js')];
  const snapshot = () => files.map((p, i) => {
    const id = stamp(fs.lstatSync(p, {bigint:true}), i > 1);
    need(path.relative(p, fs.realpathSync.native(p)) === '');
    return id;
  });
  const before = snapshot(), decoder = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true});
  function read(i) {
    const fd = fs.openSync(files[i], O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    try {
      const s = fs.fstatSync(fd, {bigint:true});
      need(stamp(s, true) === before[i]);
      const buf = Buffer.alloc(Number(s.size) + 1);
      const n = fs.readSync(fd, buf, 0, buf.length, 0);
      need(n === buf.length - 1 && stamp(fs.fstatSync(fd, {bigint:true}), true) === before[i]);
      const text = decoder.decode(buf.subarray(0, n)).replace(/\r\n/g, '\n');
      need(!/^\uFEFF|[\0\r]/.test(text));
      return text;
    } finally { fs.closeSync(fd); }
  }
  const app = read(2), core = read(3);
  need(snapshot().every((id, i) => id === before[i]));
  need(/\bwindow\.InkTab\s*=/.test(app) && /\bwindow\.InkCore\s*=/.test(core));
  return {app, core};
}
module.exports = {pair};
