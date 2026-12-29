'use strict';

// In-memory export for one completed ordinary sheet. The caller owns the
// association between the captured selection and the supplied hit counts.
const stems = new WeakMap();
const models = new Set(['argus-v3', 'reader-v3', 'reader-v4', 'ink-9um']);
const header = 'id,model,volume,x,y,z,ink_fraction,reversed_fraction,shifts,done,total,' +
  'supported_pixels,sheet_index,run_state,completed_sheets,total_sheets,' +
  'interrupted_sheets,failed_sheets,orientation_swapped';

function check(condition, message) {
  if (!condition) throw new RangeError(message);
}

function vector(input, length) {
  check((Array.isArray(input) || ArrayBuffer.isView(input)) && input.length === length,
        'Unexpected vector shape');
  return Array.from({length}, (_, i) => input[i]);
}

function capture(metadata) {
  const {id, volume, model, mean, sign = 1, slot = 1, shifts = [-4,-2,0,2,4]} = metadata;
  check(sign === 1 && slot === 1 && models.has(model), 'Unsupported sheet selection');
  for (const value of [id, volume]) {
    check(typeof value === 'string' && value.length <= 4096 && value.trim() !== '' &&
          value.isWellFormed() && !value.includes('\x00'), 'Invalid sheet or volume text');
  }
  const xyz = vector(mean, 3);
  check(xyz.every(Number.isFinite), 'Invalid coordinate mean');
  const k = shifts?.length;
  check(k === 1 || k === 5 || k === 7, 'Unsupported shift count');
  const sequence = vector(shifts, k);
  check(sequence.every((v, i) => v === 2*i - (k-1)), 'Expected centered shifts');

  // Sanitize only for the PNG name. Refuse ambiguous or reserved stems
  // instead of changing them a second time. Names may collide across runs.
  const stem = id.replace(/[^a-z0-9_.-]+/gi, '_').substring(0, 96);
  check(!stem.startsWith('.') && !stem.includes('..') &&
        !/^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)/i.test(stem),
        'Unsafe image name');
  const cap = Object.freeze({id, volume, model, sign, slot,
    mean: Object.freeze(xyz), shifts: Object.freeze(sequence)});
  stems.set(cap, stem);
  return cap;
}

function cell(value) {
  const text = String(value);
  return /[\r\n",]/.test(text) ? '"' + text.replaceAll('"', '""') + '"' : text;
}

function summarize(cap, {W, H, done, total, pixels, hits}) {
  check(stems.has(cap), 'Expected an original capture');
  // A fully supported 65536-square sheet has one more pixel than uint32 can hold.
  check([W,H].every(v => Number.isInteger(v) && v >= 1 && v <= 65536),
        'Invalid sheet dimensions');
  const across = v => Math.max(1, Math.ceil(v/128) - 1);
  check(done === total && total === across(W)*across(H),
        'Incomplete or inconsistent origin count');
  const count = (v, max) => Number.isSafeInteger(v) && v >= 0 && v <= max && !Object.is(v, -0);
  const pair = vector(hits, 2);
  check(count(pixels, W*H) && pair.every(v => count(v, pixels)), 'Invalid support or hit count');

  // Empty support prints zero scores. The mesh tie fallback is not evidence.
  const score = Object.freeze(pair.map(h => pixels === 0 ? 0 : h / pixels));
  const choice = score[1] > score[0] ? 1 : 0;
  const {id, model, volume, mean, shifts} = cap;
  const run = model + '_z' + shifts.join('_');
  const orders = ['mesh-order', 'flipped'];
  const prefix = stems.get(cap) + '_sheet1_' + run + '_';
  const pngNames = Object.freeze(orders.map(side => prefix + side + '.png'));
  const csvName = 'inktab-scores_' + run + '_complete_1of1.csv';
  const row = [id, model, volume, ...mean.map(Math.round), ...score.map(s => s.toFixed(5)),
    shifts.join('|'), done, total, pixels, 1, 'complete', 1, 1, 0, 0, 0];
  const csv = new TextEncoder().encode(header + '\r\n' + row.map(cell).join(','));
  return Object.freeze({score, choice, order: orders[choice], pngNames,
    primaryName: pngNames[choice], csvName, csv});
}

module.exports = Object.freeze({capture, summarize});
