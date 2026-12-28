'use strict';

// Direct generated cursor checks. The caller provides both instrumented realms.
const assert = require('node:assert/strict');
const {Buffer} = require('node:buffer');
const {types} = require('node:util');
const profile = require('./profile.cjs');

function compare(actual, expected, shift) {
  assert.equal(actual.shift, shift);
  assert.equal(actual.n, expected.n);
  assert(actual.n > 0, 'This profile should consume every window');
  for (const key of ['mask','vol']) {
    const a = actual[key], b = expected[key];
    assert(types.isUint8Array(a) && types.isUint8Array(b));
    assert(Buffer.from(a.buffer, a.byteOffset, a.byteLength).equals(
      Buffer.from(b.buffer, b.byteOffset, b.byteLength)), 'Mismatched generated ' + key);
  }
}

async function check(make) {
  const {C, hooks} = make('tail');
  const ordinary = make('ordinary').C;
  const counts = {presets:0, checkedWindows:0, interleavings:0, snapshots:0,
    refusedWithoutReads:0, sourceErrors:0, heldViews:0};

  for (const n of [5,7]) {
    const f = profile.make(C,n), ref = profile.make(ordinary,n);
    const {sheet,x0,y0,S,D,shifts} = f;
    const unlock = Promise.withResolvers();
    const fault = new Error('Generated rejection on a later pair');
    let calls = 0, waiting = false, failNext = false;
    const V = {shape:f.V.shape, async chunk(...args) {
      if (++calls === 1) {
        waiting = true;
        await unlock.promise;
        waiting = false;
      }
      if (failNext) { failNext = false; throw fault; }
      return f.V.chunk(...args);
    }};
    function open(x, order) {
      const before = calls;
      const next = hooks.open(sheet,V,x,y0,S,D,order,'argus-v3');
      assert.equal(typeof next,'function');
      assert.equal(calls,before,'Reading before the first request');
      return next;
    }
    async function refuse(next, shift) {
      const before = calls;
      await assert.rejects(next(shift), e => e?.message ===
        'Failed, concurrent, exhausted or out-of-order tile cursor');
      assert.equal(calls,before,'Rejected call touched the source');
      counts.refusedWithoutReads++;
    }
    async function inspect(t, x, j) {
      const expected = await ref.sheet.tile(ref.V,x,y0,S,D,shifts[j]);
      compare(t, expected, shifts[j]);
      counts.checkedWindows++;
      return expected;
    }

    const mutable = Array.from(shifts);
    const a = open(x0,mutable), b = open(x0+1,shifts);
    await refuse(a,shifts[1]);
    const pending = a(shifts[0]);
    let a0, b0, savedB;
    try {
      await Promise.resolve();
      assert(waiting, 'First cursor did not reach the held read');
      mutable.splice(0,mutable.length,1234);
      // Same shift is still in order, but the first call has not settled.
      await refuse(a,shifts[0]);
      b0 = await b(shifts[0]);
      savedB = await inspect(b0,x0+1,0);
      assert(waiting, 'Second cursor did not advance independently');
      counts.interleavings++;
    } finally {
      unlock.resolve();
      a0 = await pending;
    }
    const savedA = await inspect(a0,x0,0);
    assert.notStrictEqual(a0.vol.buffer,b0.vol.buffer);
    assert.notStrictEqual(a0.mask.buffer,b0.mask.buffer);
    assert(!savedA.vol.every((v,i) => v === savedB.vol[i]), 'Indistinct origins');
    await refuse(a,shifts[0]);
    await refuse(a,shifts[2]);
    for (let j=1; j<n; j++) {
      const [ta,tb] = await Promise.all([a(shifts[j]),b(shifts[j])]);
      await inspect(ta,x0,j);
      await inspect(tb,x0+1,j);
    }
    counts.snapshots++;
    await refuse(a,shifts[n-1]);
    await refuse(b,undefined);
    compare(a0,savedA,shifts[0]);
    compare(b0,savedB,shifts[0]);
    counts.heldViews += 2;

    const c = open(x0,shifts);
    const c0 = await c(shifts[0]);
    await inspect(c0,x0,0);
    failNext = true;
    await assert.rejects(c(shifts[1]), e => e === fault);
    assert.equal(failNext,false,'The source rejection was not exercised');
    counts.sourceErrors++;
    // The source would now succeed. Neither retry nor skip may re-enter it.
    await refuse(c,shifts[1]);
    await refuse(c,shifts[2]);
    compare(c0,savedA,shifts[0]);
    counts.heldViews++;
    counts.presets++;
  }
  return counts;
}

module.exports = {check};
