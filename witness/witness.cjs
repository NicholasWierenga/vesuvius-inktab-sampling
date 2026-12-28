'use strict';
// Offline UI witness. The caller supplies two trusted checkouts. Never fetch or render.
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const {createHash} = require('node:crypto');
const {pair} = require('./cli_input.cjs');
const dom = require('./mini_dom.cjs');
const hash = body => createHash('sha256').update(body).digest('hex');
const tick = () => new Promise(resolve => setImmediate(resolve));

function sources(stock, updated, pin) {
  assert.match(pin || '', /^[0-9a-f]{64}$/i, 'Supply STOCK UPDATED VERIFIED_SELECTION_SHA256');
  const inputs = [pair(stock), pair(updated)];
  const receipt = path.join(updated, 'selection.json');
  const s = fs.lstatSync(receipt);
  assert(s.isFile() && s.nlink === 1 && s.size <= 65536);
  const raw = fs.readFileSync(receipt);
  assert(hash(raw) === pin.toLowerCase(), 'Wrong build receipt');
  const r = JSON.parse(raw);
  assert(r.upstream === '3d55d7247aa55248738a15c35e01be9cd0f0383a' && r.planner === 'exact');
  assert(r.strict_index === false && r.controls.profile === 'ordinary');
  assert(r.controls.stop_export === true && r.controls.superseded_guard === true);
  for (const key of ['app', 'core']) {
    const file = 'js/' + key + '.js';
    assert(hash(inputs[0][key]) === r.normalized_input_sha256[file], 'Wrong stock script');
    assert(hash(inputs[1][key]) === r.created_sha256[file], 'Wrong updated script');
    assert(inputs[0][key] !== inputs[1][key]);
  }
  return inputs;
}

function choose(element, value) {
  assert(!element.disabled && !element.hidden, 'Control unavailable');
  element.value = value;
  assert.equal(element.value, value);
  assert(!element.options[element.selectedIndex]?.disabled && element.selectedIndex >= 0);
  element.onchange?.();
}
function label(select) { return select.options[select.selectedIndex].textContent; }

async function trial({app,core}, name, stock) {
  const old = Promise.withResolvers(), load = Promise.withResolvers(), tiles = Promise.withResolvers();
  const d = dom(), g = d.window, calls = [], requests = [], errors = [];
  const count = name === 'late' ? 8 : 9;
  let opened, directions = 0, waiting = false;
  g.console = {error: () => errors.push('app error')};
  g.fetch = () => { errors.push('unexpected fetch'); throw Error('offline'); };
  g.mockLoad = () => { waiting = true; return load.promise; };
  g.mockScore = (id, data) => {
    assert.equal(id, 'argus-v3');
    directions++;
    const scores = new Float32Array(256 * 256);
    scores[0] = data[0] ? 2 : -2;
    return scores;
  };
  const ctx = vm.createContext(g, {codeGeneration:{strings:false, wasm:false}});
  const run = code => vm.runInContext(code, ctx, {timeout:2000});
  // Substitute only the two lexical model dependencies at the export boundary.
  const anchor = 'window.InkCore =';
  assert.equal(core.split(anchor).length, 2);
  run(core.replace(anchor, 'loadModel=mockLoad; runTile=mockScore; ' + anchor));
  const C = g.InkCore;
  C.Atlas.prototype.index = async function () { return this.rows = []; };
  C.published.scrolls = async () => [['A',2],['B',2]];
  C.published.segments = async scroll => {
    requests.push(scroll);
    if (requests.length === 1 && ['before','during'].includes(name)) await old.promise;
    return ['first','chosen'].map(id => ({id,mesh:scroll+'/'+id,maps:{}}));
  };
  C.Volume.open = async () => ({name:'mock'});
  C.tifxyzFromUrl = async mesh => {
    assert(!opened);
    opened = mesh;
    return {meta:{}, mean:[1,1,1], W:256+128*(count-1), H:2, sign:1,
      async tile(_,x,y,side,depth) {
        assert.deepEqual([y,side,depth],[0,256,17]);
        calls.push(x);
        await tiles.promise;
        const mask = new Uint8Array(side*side), vol = new Uint8Array(mask.length*depth);
        mask[0] = 1;
        vol[0] = Number(x < 8*128); // Last tile differs. Reverse always starts at zero.
        return {n:1,mask,vol};
      }};
  };
  run(app);
  const tab = g.InkTab, u = tab.ui;
  await tick();
  choose(u.src,'seg'); await tick();
  choose(u.ss,'B'); await tick();
  choose(u.ss,'A'); await tick();
  assert.deepEqual(requests, ['A','B','A']);
  assert(!u.lSeg.hidden && !u.lSs.hidden);
  choose(u.seg,'1');
  assert.equal(label(u.seg),'chosen');
  const selected = u.seg.options[u.seg.selectedIndex];
  async function deliverOld() {
    old.resolve(); await tick();
    assert.equal(selected.parentNode === u.seg, !stock);
    assert.equal(label(u.seg), stock ? 'first' : 'chosen');
  }
  if (name === 'before') await deliverOld();
  const click = label(u.seg);
  assert(!u.go.disabled && !u.go.hidden);
  const done = u.go.click();
  assert(typeof done?.then === 'function' && waiting && u.go.disabled && !opened);
  if (name === 'during') await deliverOld();
  if (name === 'switch') choose(u.seg,'0');
  load.resolve(); await tick();
  assert.equal(calls.length, 8);
  assert.equal(directions, 0);
  if (name === 'stop' || name === 'late') {
    assert(!u.stop.disabled);
    u.stop.click();
    assert(u.go.disabled);
  }
  tiles.resolve();
  await done;
  assert(!u.go.disabled && u.stop.disabled && !errors.length);
  const n = name === 'stop' ? 8 : count;
  assert.deepEqual(calls, Array.from({length:n}, (_,i) => i*128));
  assert.equal(directions, 2*n);
  const result = tab.results[0];
  assert.equal(tab.results.length, +!!result);
  assert.equal(u.csv.disabled, !result);
  if (name === 'switch') choose(u.model,'reader-v3');
  if (!u.csv.disabled) u.csv.click();
  assert.equal(d.downloads.length, +!!result);
  let saved = '-', model = '-';
  if (result) {
    const [header,row,...extra] = d.downloads[0].text.trim().split(/\r?\n/);
    const keys = header.split(','), values = row.split(',');
    assert.equal(keys.length,stock ? 8 : 19);
    assert.equal(new Set(keys).size,keys.length);
    assert.equal(values.length,keys.length);
    const fields = Object.fromEntries(keys.map((k,i) => [k,values[i]]));
    saved = fields.id;
    model = fields.model;
    assert.equal(extra.length,0);
    assert.equal(saved,result.id);
    assert.equal(opened,'A/'+saved);
    assert.deepEqual([result.done,result.total,result.pixels],[n,count,n]);
    assert.equal(fields.ink_fraction,(8/n).toFixed(5));
    assert.equal(fields.reversed_fraction,'0.00000');
    if (!stock) {
      assert.equal(fields.run_state, name === 'late' ? 'stopped' : 'complete');
      assert.deepEqual([fields.done, fields.total, fields.supported_pixels],Array(3).fill(String(n)));
      assert.deepEqual([fields.sheet_index,fields.completed_sheets,fields.total_sheets],['1','1','1']);
      assert.deepEqual([fields.shifts,fields.interrupted_sheets,fields.failed_sheets,fields.orientation_swapped],['0','0','0','0']);
    }
  } else assert(u.png.hidden);
  return {click, opened, tiles:n+'/'+count, saved, model};
}

async function main(args) {
  assert.equal(args.length,3,'Usage: witness.cjs STOCK UPDATED VERIFIED_SELECTION_SHA256');
  assert(process.permission && ['net','fs.write','child','worker','addons'].every(k=>!process.permission.has(k)),
         'Use Node 26 --permission --no-addons with read access only');
  const [before,after] = sources(...args);
  const out = [];
  for (const name of ['clean','before','during','switch','stop','late']) {
    for (const [build, source] of [['stock',before],['updated',after]]) {
      const stock = build === 'stock';
      const obs = await trial(source, name, stock);
      const id = stock && ['before','during','switch'].includes(name) ? 'first' : 'chosen';
      const withheld = name === 'stop' && !stock;
      assert.equal(obs.click,stock && name === 'before' ? 'first' : 'chosen');
      assert.equal(obs.opened,'A/'+id);
      assert.equal(obs.saved,withheld ? '-' : id);
      assert.equal(obs.model,withheld ? '-' : stock && name === 'switch' ? 'reader-v3' : 'argus-v3');
      out.push({name,build,...obs});
    }
  }
  console.log('Generated A-B-A lists. Last explicit choice: chosen. A dash means no CSV row.');
  console.table(out);
  console.log('PASS: pinned handlers, simulated clicks and exports. No browser, network or model.');
  return out;
}

if (require.main === module) {
  process.exitCode = 1;
  const timer = setTimeout(() => { console.error('Stopped: handler did not settle'); process.exit(1); }, 15000);
  main(process.argv.slice(2)).then(() => { process.exitCode = 0; }, () => {
    console.error('FAIL: check runtime permissions, stock and verified ordinary build, then handler behavior.');
  }).finally(() => clearTimeout(timer));
}
module.exports = {main, trial, sources};
