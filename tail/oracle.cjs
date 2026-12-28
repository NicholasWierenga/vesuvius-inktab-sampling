'use strict';

// Direct, generated-volume oracle. No chunk plan, window union or reuse.
const {types} = require('node:util');
const layers = 17, bound = 2 ** 30;

function need(test, message) {
  if (!test) throw new Error(message);
}

// At each output site combine corners in row order. Even a zero-weight
// corner participates in IEEE arithmetic. Store the signed ray at float32.
function project(sheet, x, y, ray) {
  const {P, N, w, h, W, H, step, sign} = sheet;
  if (x < 0 || y < 0 || x >= W || y >= H) return false;
  const u = x / step, v = y / step;
  const col = Math.min(Math.floor(u), w - 2);
  const row = Math.min(Math.floor(v), h - 2);
  const dx = u - col, dy = v - row;
  for (let k = 0; k < 6; k++) {
    const values = k < 3 ? P[k] : N[k - 3];
    let sum;
    for (let corner = 0; corner < 4; corner++) {
      const east = corner % 2, south = corner >= 2 ? 1 : 0;
      const weight = (east ? dx : 1 - dx) * (south ? dy : 1 - dy);
      const term = weight * values[(row + south) * w + col + east];
      sum = corner === 0 ? term : sum + term;
    }
    if (k === 0 && Number.isNaN(sum)) return false;
    ray[k] = k < 3 ? sum : sign * sum;
  }
  return true;
}

// Source values are supplied directly by a synchronous integer-coordinate
// field in ZYX order. Explicit absent blocks and clipped neighbors contribute 0.
function makeSampler([depth, height, width], voxel) {
  function value(z, y, x) {
    if (x < 0 || x >= width || y < 0 || y >= height || z < 0 || z >= depth) return 0;
    const v = voxel(z, y, x);
    if (v === null) return 0;
    need(Number.isInteger(v) && v >= 0 && v <= 255, 'Expected a byte or explicit fill');
    return v;
  }
  const mix = (a, b, t) => a * (1 - t) + b * t;
  function line(z, y, x, dx) {
    const a = value(z, y, x);
    return dx === 0 ? a : mix(a, value(z, y, x + 1), dx);
  }
  function plane(z, y, x, dy, dx) {
    const a = line(z, y, x, dx);
    return dy === 0 ? a : mix(a, line(z, y + 1, x, dx), dy);
  }
  return function sample(x, y, z) {
    if (x <= -1 || x >= width || y <= -1 || y >= height || z <= -1 || z >= depth) return 0;
    const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z);
    const a = plane(k, j, i, y - j, x - i);
    const result = z === k ? a : mix(a, plane(k + 1, j, i, y - j, x - i), z - k);
    return Math.round(result);
  };
}

function reference({sheet, shape, voxel, x0 = 0, y0 = 0, S = 256, shifts, allWindows = false}) {
  const {P, N, w, h, W, H, step, sign} = sheet;
  need([w, h, W, H, x0, y0, S].every(Number.isSafeInteger) &&
    Math.min(w, h) >= 2 && W > 0 && H > 0 && S >= 1 && S <= 256 &&
    Number.isFinite(step) && step > 0 && (sign === 1 || sign === -1), 'Invalid grid');
  for (const fields of [P, N]) {
    need(fields.length === 3, 'Expected XYZ fields');
    for (const p of fields) need(p.length === w * h, 'Invalid field extent');
  }
  need(shape.length === 3 && Array.from(shape).every(n =>
    Number.isInteger(n) && n > 0 && n <= 262144), 'Invalid ZYX shape');
  need(typeof voxel === 'function' && typeof allWindows === 'boolean', 'Invalid settings');
  const schedule = Array.from(shifts);
  need(schedule.length && schedule.every(t => Number.isFinite(t) && Math.abs(t) <= bound),
    'Invalid shifts');
  const samples = makeSampler(shape, voxel), out = [], ray = new Float32Array(6);
  const area = S * S;
  for (const shift of schedule) {
    const mask = new Uint8Array(area);
    let vol = null, n = 0;
    for (let i = 0; i < area; i++) {
      if (!project(sheet, x0 + i % S, y0 + Math.floor(i / S), ray)) continue;
      // Nonfinite normals survive geometric selection but yield only zero bytes.
      if (vol === null) vol = new Uint8Array(layers * area);
      if (!ray.every(Number.isFinite)) continue;
      need(ray.every(v => Math.abs(v) <= bound), 'Ray outside planner range');
      for (let d = 0; d < layers; d++) {
        const t = (d - 8) + shift;
        const byte = samples(ray[0] + ray[3] * t, ray[1] + ray[4] * t, ray[2] + ray[5] * t);
        vol[i + area * d] = byte;
        if (byte !== 0) mask[i] = 1;
      }
      n += mask[i];
    }
    out.push({shift, n, mask, vol});
    if (!allWindows && n === 0) break;
  }
  return out;
}

function compare(expected, actual) {
  need(Array.isArray(expected) && Array.isArray(actual) && expected.length > 0 &&
    actual.length === expected.length, 'Wrong window count');
  const totals = {windows: expected.length, blank: 0, supported: 0, maskBytes: 0, volumeBytes: 0};
  for (let i = 0; i < expected.length; i++) {
    const ref = expected[i], got = actual[i];
    need(got && ref && got.shift === ref.shift && got.n === ref.n, 'Window order or count at ' + i);
    for (const field of ['mask', 'vol']) {
      const a = ref[field], b = got[field];
      if (field === 'vol' && a === null) {
        need(b === null, 'Expected null volume at ' + i);
        continue;
      }
      need(types.isUint8Array(a) && types.isUint8Array(b) && a.length === b.length,
        'Wrong ' + field + ' extent or type at ' + i);
      for (let j = 0; j < a.length; j++) {
        if (a[j] !== b[j]) throw Error('Mismatch at window ' + i + ', ' + field + ' byte ' + j);
      }
      if (field === 'vol') totals.volumeBytes += a.length;
      else totals.maskBytes += a.length;
    }
    totals.blank += Number(ref.n === 0);
    totals.supported += ref.n;
  }
  return totals;
}

module.exports = {reference, compare};
