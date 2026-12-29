'use strict';

const { types } = require('node:util');
const band = require('../band.cjs');
const SIDE = 256, PIXELS = SIDE * SIDE, DEPTH = 17, SIZE = PIXELS * DEPTH;

function requireInput(ok, reason) {
  if (!ok) throw new TypeError(reason);
}

function typed(a, kind, length) {
  requireInput(kind(a) && a.length === length && !types.isSharedArrayBuffer(a.buffer)
    && !a.buffer.resizable, 'Wrong plane type, backing or size');
}

function floats(a, length) {
  typed(a, types.isFloat32Array, length);
  for (let i = 0; i < length; ++i) {
    if (!Number.isFinite(a[i])) throw new RangeError('Nonfinite model input or reply');
  }
}

function sample({ n, mask, vol }, width, height) {
  typed(mask, types.isUint8Array, PIXELS);
  if (vol !== null) typed(vol, types.isUint8Array, SIZE);
  let count = 0;
  for (let i = 0; i < PIXELS; i++) {
    let present = 0;
    if (vol !== null) {
      for (let at = i; at < SIZE; at += PIXELS) {
        if (vol[at]) { present = 1; break; }
      }
    }
    if (present !== mask[i]) throw new Error('Sample support mismatch');
    if (present && (i % SIDE >= width || Math.floor(i / SIDE) >= height))
      throw new Error('Nonzero sample outside sheet');
    count += present;
  }
  requireInput(n === count, 'Sample count mismatch');
  return { mask, vol, n };
}

function opposite(raw) {
  const out = new Uint8Array(SIZE);
  for (let from = 0; from < SIZE; from += PIXELS)
    out.set(raw.subarray(from, from + PIXELS), SIZE - PIXELS - from);
  return out;
}

// Normalization is synchronous. The predictor releases the input on
// settlement and lends its reply through the immediate validation and copy.
async function infer(raw, normalise, predict, context, unchanged) {
  const input = normalise(raw);
  floats(input, SIZE);
  unchanged();
  const reply = await predict(input, Object.freeze(context));
  floats(reply, PIXELS);
  return new Float32Array(reply);
}

async function runToDisk({ sheet, V, normalise, predict, k, id, model, volume, mean,
                           dest, output, signal, onAttempt }) {
  const { w, h, W, H, step, tile } = sheet;
  requireInput([w, h].every(d => Number.isSafeInteger(d) && d >= 2) &&
    Number.isFinite(step) && step > 0 &&
    Math.round((w - 1) * step) + 1 === W && Math.round((h - 1) * step) + 1 === H,
    'Invalid sheet dimensions');
  requireInput([tile, normalise, predict, V.chunk, output.create].every(f => typeof f === 'function'),
               'Missing local binding');
  requireInput(['argus-v3', 'reader-v3', 'reader-v4', 'ink-9um'].includes(model),
               'Expected an ordinary 17-plane model');
  requireInput([id, volume].every(v => typeof v === 'string' && v.trim().length > 0) &&
               mean?.length === 3 && [mean[0], mean[1], mean[2]].every(Number.isFinite),
               'Invalid sheet capture');
  const spec = Object.freeze({ W, H, k });
  const center = Object.freeze([mean[0], mean[1], mean[2]]);
  const capture = Object.freeze({ id, model, volume, mean: center, sign: 1, slot: 1 });
  const sourceName = V.name, chunk = V.chunk, drain = V.drain;
  const { volume: placed, P, N } = sheet;
  const placedName = placed?.name;
  requireInput(drain == null || typeof drain === 'function', 'Invalid provider drain');
  const shape = V.shape == null ? null : [V.shape[0], V.shape[1], V.shape[2]];
  if (shape) requireInput(shape.every(d => Number.isSafeInteger(d) && d > 0 && d <= 262144),
                          'Invalid local volume dimensions');

  function unchanged() {
    requireInput(sheet.sign === 1 && sheet.id === id && sheet.tile === tile &&
      sheet.W === W && sheet.H === H && sheet.w === w && sheet.h === h && sheet.step === step &&
      sheet.mean?.length === 3 && center.every((v, i) => sheet.mean[i] === v) &&
      sheet.P === P && sheet.N === N && sheet.volume === placed &&
      placed?.name === placedName && (placedName == null || placedName === volume) &&
      (shape ? V.shape?.length === 3 && shape.every((v, i) => V.shape[i] === v) : V.shape == null) &&
      V.chunk === chunk && V.name === sourceName && (sourceName == null || sourceName === volume),
      'Sheet or volume binding mismatch');
  }
  function admit() {
    unchanged();
    if (signal?.aborted) {
      const stopped = new Error('Stopped before completing the sheet');
      stopped.code = 'INKTAB_STOP';
      throw stopped;
    }
  }

  admit();
  let out;
  const job = band.create(spec, row => {
    unchanged();
    return out.row(row);
  });
  const stopX = Math.max(W - SIDE, 0), stopY = Math.max(H - SIDE, 0);
  const starts = function* (last) {
    for (let p = 0; p < last; p += 128) yield p;
    yield last;
  };

  // Every sampled window is consumed exactly once. A signal closes admission
  // at the next origin. A reached blank still goes to the reducer.
  async function visit(x, y, shift) {
    unchanged();
    const t = await sheet.tile(V, x, y, SIDE, DEPTH, shift);
    const { n, mask, vol } = sample(t, W - x, H - y);
    unchanged();
    let forward = null, reverse = null;
    if (n) {
      const context = { x, y, shift, model };
      forward = await infer(vol, normalise, predict,
                            { ...context, direction: 'forward' }, unchanged);
      unchanged();
      reverse = await infer(opposite(vol), normalise, predict,
                            { ...context, direction: 'reverse' }, unchanged);
      unchanged();
    }
    await job.push({ x, y, shift, mask, forward, reverse });
    // Count actual accepted blank events too. No guessed or padded prefixes.
    if (onAttempt) await onAttempt(x, y, shift, n);
    return n;
  }

  out = await output.create(spec, capture, dest);
  try {
    requireInput([out.row, out.finish, out.abort].every(f => typeof f === 'function'),
                 'Incomplete writer interface');
    for (const y of starts(stopY)) {
      for (const x of starts(stopX)) {
        admit();
        for (let j = 0; j < k; j++) {
          if (!(await visit(x, y, 2 * j + 1 - k))) break;
        }
      }
    }
    unchanged();
    const result = await job.finish();
    unchanged();
    const files = await out.finish(result);
    return { result, files };
  } catch (cause) {
    const errors = [cause];
    // A rejected Sheet.tile may still have siblings inside its provider.
    // Without drain, only a resident provider with no outstanding work fits.
    if (drain) {
      try { await drain.call(V); } catch (error) { errors.push(error); }
    }
    try { await out.abort(); } catch (error) { errors.push(error); }
    if (errors.length > 1) throw new AggregateError(errors, 'Bridge and cleanup failed');
    throw cause;
  }
}

module.exports = { runToDisk };
