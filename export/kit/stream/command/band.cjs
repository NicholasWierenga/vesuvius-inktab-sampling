'use strict';

// Serial ordinary InkTab reduction. A single synchronous or async consumer
// borrows one row until it returns or its Promise settles.
const { types } = require('node:util');
const SIDE = 256, STRIDE = 128;
const taper = new Float32Array(SIDE);
for (let p = 0; p < SIDE; ++p) {
  const angle = 2 * Math.PI * p / (SIDE - 1);
  taper[p] = Math.max(0.03, (1 - Math.cos(angle)) / 2);
}

function check(condition, message) {
  if (!condition) throw new Error(message);
}

function plane(data, test) {
  check(test(data) && data.length === SIDE * SIDE &&
        !types.isSharedArrayBuffer(data.buffer) && !data.buffer.resizable,
        'Expected a fixed, unshared 256-square plane');
}

function create({ W, H, k }, emit) {
  for (const d of [W, H])
    check(Number.isInteger(d) && d >= 1 && d <= 65536, 'Invalid sheet size');
  check([1, 5, 7].includes(k) && typeof emit === 'function', 'Invalid preset or sink');

  const lastX = Math.max(0, W - SIDE), lastY = Math.max(0, H - SIDE);
  const total = (1 + Math.ceil(lastX / STRIDE)) * (1 + Math.ceil(lastY / STRIDE));
  const rows = Math.min(H, SIDE);
  const allocate = () => new Float32Array(rows * W);
  let first = allocate(), second = allocate(), weight = allocate();
  const offset = y => (y % rows) * W;
  let x = 0, y = 0, j = 0, sent = 0, done = 0, windows = 0, blanks = 0;
  let pixels = 0, a = 0, b = 0, state = 'open';

  function accept(t) {
    check(done < total && t.x === x && t.y === y && t.shift === 2 * j + 1 - k,
          'Unexpected origin or shift');
    const { mask, forward, reverse } = t;
    plane(mask, types.isUint8Array);
    const blank = forward === null && reverse === null;
    if (!blank) {
      plane(forward, types.isFloat32Array);
      plane(reverse, types.isFloat32Array);
    }
    let any = 0;
    for (let i = 0; i < mask.length; i++) {
      if (mask[i] > 1) throw new Error('Nonbinary mask');
      any |= mask[i];
      if (!blank && !(Number.isFinite(forward[i]) && Number.isFinite(reverse[i])))
        throw new Error('Nonfinite logit');
    }
    check(blank === (any === 0), 'Blank and logits disagree');
    if (blank) {
      blanks++;
    } else {
      // Keep the tap product and each quotient in Number. Only each
      // per-contribution accumulation rounds back to Float32.
      const nx = Math.min(SIDE, W - x), ny = Math.min(SIDE, H - y);
      for (let v = 0; v < ny; v++) {
        let dst = offset(y + v) + x;
        let src = SIDE * v;
        for (let u = 0; u < nx; ++u, ++src, ++dst) {
          if (mask[src] === 0) continue;
          const w = taper[v] * taper[u];
          first[dst] += w / (1 + Math.exp(-forward[src]));
          second[dst] += w / (1 + Math.exp(-reverse[src]));
          weight[dst] += w;
        }
      }
      windows++;
      if (++j < k) return;
    }

    j = 0;
    done++;
    if (x < lastX) x = Math.min(x + STRIDE, lastX);
    else if (y < lastY) {
      x = 0;
      y = Math.min(y + STRIDE, lastY);
    }
    // On the last origin keep y fixed. Only finish may release its band.
  }

  function active() {
    check(state === 'busy', 'Overlapping or failed reduction');
  }

  async function flush(boundary) {
    // All future origins start at or below boundary in screen order.
    while (sent < boundary) {
      const lo = offset(sent), hi = lo + W;
      const wt = weight.subarray(lo, hi);
      const f = first.subarray(lo, hi), r = second.subarray(lo, hi);
      for (let i = 0; i < W; ++i) {
        if (wt[i] === 0) continue;
        pixels++;
        if (f[i] / wt[i] > 0.7) ++a;
        if (r[i] / wt[i] > 0.7) ++b;
      }
      await emit({ y: sent, wt, sum: [f, r] });
      active();
      wt.fill(0);
      f.fill(0);
      r.fill(0);
      sent++;
    }
  }

  function release() {
    first = second = weight = emit = null;
  }

  // Start eagerly, preserving exactly when rows become available. The internal
  // promise always fulfills with an outcome, even for a discarded ticket.
  async function work(final, event) {
    try {
      if (final) check(done === total, 'Incomplete raster');
      else accept(event);
      event = undefined;
      active();
      await flush(final ? H : y);
      active();
      state = 'ready';
      if (!final) return { ok: true };
      release();
      return { ok: true, value: {
        W, H, k, total, done, attempts: windows + blanks, windows, blanks,
        pixels, hits: [a, b], score: pixels ? [a / pixels, b / pixels] : [0, 0],
        choice: Number(b > a)
      } };
    } catch (error) {
      state = 'failed';
      // Only the owner releases a loan after the outstanding sink settles.
      release();
      return { ok: false, error };
    }
  }

  function step(final, event) {
    if (state !== 'open') {
      if (state === 'ready') release();
      state = 'failed';
      return ticket(Promise.resolve(refusal()));
    }
    state = 'busy';
    const pending = work(final, event);
    event = undefined;
    return ticket(pending, outcome => {
      if (!outcome.ok) return outcome;
      if (state !== 'ready') return refusal();
      state = final ? 'finished' : 'open';
      return outcome;
    });
  }

  return Object.freeze({ push: event => step(false, event), finish: () => step(true) });
}

function refusal() {
  return { ok: false, error: new Error('Overlapping, unacknowledged or closed reduction') };
}

// Admission opens on delivery to the first observer, not on work settlement.
// Cache the decision so repeated observers never touch a newer operation.
function ticket(pending, acknowledge) {
  let delivered;
  function then(success, failure) {
    return pending.then(outcome => {
      if (!delivered) {
        delivered = acknowledge ? acknowledge(outcome) : outcome;
        acknowledge = null;
      }
      if (delivered.ok)
        return typeof success === 'function' ? success(delivered.value) : delivered.value;
      if (typeof failure === 'function') return failure(delivered.error);
      throw delivered.error;
    });
  }
  return Object.freeze({
    then,
    catch: failure => then(undefined, failure),
    finally: callback => then().finally(callback)
  });
}

module.exports = { create };
