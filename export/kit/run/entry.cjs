'use strict';

// Local Node 26 host. The parent owns the session. Stdout carries only INQ1/INF1.
const fs = require('node:fs');
const path = require('node:path');
const {createHash, randomBytes} = require('node:crypto');
const {compileFunction} = require('node:vm');
const {runPipe} = require('./predict.cjs');
const {loadMesh, checkDirectory} = require('../stream/command/mesh.cjs');
const {openBlocks} = require('../stream/command/blocks.cjs');
const {evidence} = require('../stream/command/evidence.cjs');
const bridge = require('../stream/command/bridge/bridge.cjs');
const writer = require('../output/output.cjs');
const model = 'argus-v3';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const encode = value => Buffer.from(JSON.stringify(value) + '\n');
const decode = bytes => JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(bytes));
const hex = /^[0-9a-f]{64}$/;
const PIN = 'b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af';
const check = (ok, reason) => { if (!ok) throw new Error(reason); };

function local(p) {
  check(typeof p === 'string' && path.isAbsolute(p) && !/^[/\\]{2}/.test(p) &&
        !/[\0\r\n*,?]/.test(p) && p === path.resolve(p) && p.length <= 4096 && path.dirname(p) !== p,
        'Use canonical absolute local paths');
  if (process.platform === 'win32')
    check(/^[A-Za-z]:\\/.test(p) && !/[<>:"|]/.test(p.slice(2)) && !/[ .](\\|$)/.test(p),
          'Use canonical local drive names');
  return p;
}

function directory(p) {
  check(fs.lstatSync(local(p)).isDirectory() && fs.realpathSync.native(p) === p,
        'Expected direct local directory');
}

// Bound the read even if the source grows. Only verified bytes are compiled.
function read(p, limit) {
  const opts = {bigint:true};
  const a = fs.lstatSync(local(p), opts);
  check(a.isFile() && a.nlink === 1n && a.size > 0n && a.size <= BigInt(limit) &&
        fs.realpathSync.native(p) === p, 'Invalid local input');
  const same = b => check(b.isFile() && b.nlink === 1n &&
    ['dev','ino','size','mtimeNs','ctimeNs'].every(k => a[k] === b[k]), 'Changed input');
  const bytes = Buffer.alloc(Number(a.size));
  const fd = fs.openSync(p, fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0));
  try {
    same(fs.fstatSync(fd, opts));
    for (let pos = 0; pos < bytes.length;) {
      const n = fs.readSync(fd, bytes, pos, bytes.length - pos, pos);
      check(n > 0, 'Short input');
      pos += n;
    }
    same(fs.fstatSync(fd, opts));
    same(fs.lstatSync(p, opts));
  } finally { fs.closeSync(fd); }
  return bytes;
}

function bind(file) {
  check(process.versions.node === '26.13.1' && process.permission &&
        ['net','child','worker','addons'].every(p => !process.permission.has(p)),
        'Restricted Node 26.13.1 required');
  const bytes = read(file, 45632);
  check(bytes.length === 45632 && digest(bytes) === PIN,
        'Unsupported stock core');
  // Same-realm typed arrays. A private namespace, not a sandbox. The exact
  // trusted core is the only source compiled here. Do not import the app.
  const namespace = Object.create(null);
  compileFunction(bytes.toString('utf8'), ['window','fetch','navigator'])(namespace);
  const {tifxyz, Sheet, _normalise, TILE} = namespace.InkCore;
  check(TILE === 256 && [tifxyz, Sheet, _normalise].every(f => typeof f === 'function'),
        'Missing ordinary bindings');
  return {tifxyz, Sheet, _normalise};
}

function contains(dir, p) {
  const rel = path.relative(dir, p);
  return !path.isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + path.sep);
}


function contents(job, names) {
  const left = new Set(names), dir = fs.opendirSync(job);
  try {
    for (let e; (e = dir.readSync());) check(left.delete(e.name), 'Unexpected job member');
    check(!left.size, 'Missing job member');
  } finally { dir.closeSync(); }
}

function save(file, bytes) {
  check(bytes.length <= 262144, 'Oversized sidecar');
  fs.writeFileSync(file, bytes, {flag:'wx', mode:0o600});
  check(bytes.equals(read(file,bytes.length)), 'Sidecar readback failed');
}

// Bind original on-disk containers. The decoder may see a single-strip copy.
// The owner must maintain a stationary, separately trusted block mount.
async function prepare(core, mesh, blocks, volume, k, job) {
  const C = bind(core), raw = read(volume,2097152), p = decode(raw);
  check(p && Object.keys(p).every(key => ['name','shape','emptyRuns'].includes(key)) &&
        typeof p.name === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,255}$/.test(p.name),
        'Invalid volume profile');
  const V = await openBlocks({root:blocks,name:p.name,shape:p.shape,emptyRuns:p.emptyRuns,maxBlocks:128});
  const names = ['x.tif','y.tif','z.tif','meta.json'];
  const fingerprint = (profile, parts) =>
    digest(encode([1,model,k,job,core,PIN,mesh,blocks,volume,digest(profile),parts]));
  let inputsSha256;
  const sheet = await loadMesh({tifxyz(files, originalFiles) {
    inputsSha256 = fingerprint(raw, names.map(n => digest(new Uint8Array(originalFiles[n]))));
    return C.tifxyz(files);
  }},mesh);
  const {W,H} = sheet;
  check(sheet instanceof C.Sheet && sheet.tile === C.Sheet.prototype.tile &&
        sheet.sign === 1 && W*H <= 134217728 && inputsSha256, 'Invalid sheet');
  const total = Math.max(1, Math.ceil(W/128)-1) * Math.max(1, Math.ceil(H/128)-1);
  function confirm() {
    checkDirectory(mesh);
    const parts = names.map(n => digest(read(path.join(mesh,n),n === 'meta.json' ? 65536 : 4259840)));
    check(digest(read(core,45632)) === PIN &&
          fingerprint(read(volume,2097152),parts) === inputsSha256, 'Changed inputs');
  }
  return {sheet, V, normalise:C._normalise, inputsSha256, W,H,total,maxCalls:2*k*total,confirm};
}

let stage = 'arguments';
async function main(args) {
  const [mode, core, mesh, blocks, volume, preset, job, expected] = args;
  const plan = mode === 'plan';
  check((plan ? args.length === 7 : mode === 'run' && args.length === 8 && hex.test(expected)) &&
        ['1','5','7'].includes(preset), 'Bad invocation');
  const k = Number(preset);
  for (const p of [mesh,blocks,job]) directory(p);
  check(!contains(mesh,blocks) && !contains(blocks,mesh) &&
        !contains(mesh,job) && !contains(blocks,job) &&
        [core,mesh,blocks,volume].every(p => !contains(job,local(p))), 'Overlapping roots');
  const setup = path.join(job,'setup.json'), dest = path.join(job,'out');
  contents(job,plan ? [] : ['setup.json']);
  let jobId;
  if (plan) jobId = randomBytes(16).toString('hex');
  else {
    const prior = read(setup,4096);
    check(digest(prior) === expected, 'Setup digest mismatch');
    jobId = decode(prior).jobId;
    check(typeof jobId === 'string' && /^[a-f0-9]{32}$/.test(jobId), 'Invalid job identity');
  }

  stage = 'inputs';
  const {W,H,total,maxCalls,inputsSha256,sheet,V,normalise,confirm} =
    await prepare(core,mesh,blocks,volume,k,job);
  const record = encode({version:1,model,W,H,k,total,maxCalls,jobId,coreSha256:PIN,inputsSha256});
  if (plan) {
    confirm();
    save(setup,record);
    return;
  }
  const setupSha256 = digest(record);
  check(expected === setupSha256 && record.equals(read(setup,4096)), 'Different plan');
  contents(job,['setup.json']);
  fs.mkdirSync(dest,{mode:0o700});
  stage = 'service';
  const output = evidence(writer);
  const id = sheet.id, mean = Array.from(sheet.mean);
  const terminal = path.join(job,'terminal.json');
  let terminalHash;
  function verifyTerminal() {
    check(terminalHash && digest(read(terminal,17408)) === terminalHash &&
          record.equals(read(setup,4096)), 'Changed exchange evidence');
  }
  function beforeAck(fields) {
    check(!terminalHash, 'Repeated terminal receipt');
    const bytes = encode({version:1,jobId,setupSha256,...fields});
    check(bytes.length <= 17408, 'Oversized terminal');
    contents(job,['setup.json','out']);
    save(terminal,bytes);
    terminalHash = digest(bytes);
    verifyTerminal();
    return verifyTerminal;
  }
  const {service,files,result} = await runPipe({
    bridge,output,beforeAck,sheet,V,normalise,k,model,id,volume:V.name,mean,dest
  },{maxCalls,timeoutMs:90000});

  stage = 'handoff';
  confirm();
  verifyTerminal();
  contents(job,['setup.json','out','terminal.json']);
  contents(dest,['receipt.json','pins.json',path.basename(path.dirname(files.directory))]);
  const proof = read(path.join(dest,'pins.json'),4096);
  const receipt = read(path.join(dest,'receipt.json'),262144);
  const pinsSha256 = output.pinsHash(), receiptSha256 = digest(receipt);
  const capture = {id,model,volume:V.name,mean,sign:1,slot:1};
  check(digest(proof) === pinsSha256 && decode(proof).receipt === receiptSha256 &&
        receipt.equals(encode({files,result,capture,spec:{W,H,k}})) &&
        service.acknowledged && service.replyEOF && hex.test(service.transcript) &&
        service.calls === 2*result.windows && service.windows === result.windows &&
        files.pngNames[result.choice] === files.primaryName, 'Unconfirmed job');
  save(path.join(job,'result.json'), encode({version:1,complete:true,jobId,setupSha256,
    coreSha256:PIN,inputsSha256,model,service,files,result,pinsSha256,receiptSha256}));
}

process.exitCode = 2;
main(process.argv.slice(2)).then(() => { process.exitCode = 0; }, () => {
  process.stderr.write('InkTab local export refused during ' + stage + '.\n');
});
