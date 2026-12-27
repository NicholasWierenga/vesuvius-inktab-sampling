// Run with node test.mjs. All coordinates and masks are generated in memory.
import assert from 'node:assert/strict';
import {planChunks as exact} from './planner.mjs';
import {planChunks as reference} from './reference.mjs';

const SEED = 0x751cc93d;
const FULL = 2 ** 18;
const LIMIT = 2 ** 30;
let state = SEED, checked = 0;

// Xorshift32 keeps the sequence deterministic without a test dependency.
function pick(size) {
  state ^= state << 13;
  state ^= state >>> 17;
  state ^= state << 5;
  return Math.floor(((state >>> 0) / 2 ** 32) * size);
}

function tile(rays, {shape = [151, 197, 233], D = 1, shift = 0, mask = []} = {}) {
  const S = Math.max(1, Math.ceil(Math.sqrt(rays.length)));
  const points = new Float32Array(6 * S * S).fill(NaN);
  const active = new Uint8Array(S * S);
  rays.forEach((ray, i) => {
    assert.equal(ray.length, 6);
    points.set(ray, 6 * i);
    active[i] = mask[i] ?? 1;
  });
  return {pt: points, mask: active, shape, S, D, shift};
}

// Independent scalar oracle. Walk the eight voxel donors for every sample,
// clipping individual donors to the volume before converting to chunk space.
// Subtract the integer base from the point for the upper weight. Testing
// each factor separately avoids losing a small positive weight in a product.
function oracle({pt, mask, D, shift, shape}) {
  const [nz, ny, nx] = shape;
  const addresses = new Set();
  let invalid = 0;
  for (let pixel = 0; pixel < mask.length; ++pixel) {
    if (mask[pixel] === 0) continue;
    const ray = pt.subarray(6 * pixel, 6 * pixel + 6);
    if (!ray.every(Number.isFinite)) {
      ++invalid;
      continue;
    }
    for (let sample = 0; sample < D; ++sample) {
      const t = (2 * sample + 1 - D) / 2 + shift;
      const x = ray[0] + ray[3] * t;
      const y = ray[1] + ray[4] * t;
      const z = ray[2] + ray[5] * t;
      const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z);
      for (let corner = 0; corner < 8; ++corner) {
        const dx = corner & 1, dy = (corner >> 1) & 1, dz = (corner >> 2) & 1;
        const u = i + dx, v = j + dy, w = k + dz;
        if (u < 0 || v < 0 || w < 0 || u >= nx || v >= ny || w >= nz) continue;
        const wx = dx ? x - i : (i + 1) - x;
        const wy = dy ? y - j : (j + 1) - y;
        const wz = dz ? z - k : (k + 1) - z;
        if (wx > 0 && wy > 0 && wz > 0) {
          addresses.add([w, v, u].map(n => Math.floor(n / 64)).join('/'));
        }
      }
    }
  }
  return {addresses, invalid};
}

// Chunk traversal order is not part of the API. Verify the address and
// packed key independently so a shared transposition cannot slip through.
function normalize(result, shape, label) {
  assert.ok(result.keys instanceof Map, label);
  const addresses = new Set();
  for (const [key, address] of result.keys) {
    assert.ok(Array.isArray(address) && address.length === 3, label);
    for (let a = 0; a < 3; ++a) {
      assert.ok(Number.isInteger(address[a]) && address[a] >= 0 &&
                address[a] * 64 < shape[a], label + ' out-of-volume chunk');
    }
    const [z, y, x] = address;
    assert.equal(key, z * 2 ** 24 + y * 2 ** 12 + x, label + ' key encoding');
    addresses.add(address.join('/'));
  }
  assert.equal(addresses.size, result.keys.size, label + ' duplicate chunk');
  return {addresses, invalid: result.invalid};
}

function bytes(a) {
  return new Uint8Array(a.buffer, a.byteOffset, a.byteLength).slice();
}

function check(name, input, known, expectedInvalid = 0) {
  const wanted = oracle(input);
  if (known !== undefined) {
    assert.deepEqual(wanted, {addresses: new Set(known), invalid: expectedInvalid},
                     name + ' hand-derived answer');
  }
  const points = bytes(input.pt), mask = bytes(input.mask), dims = [...input.shape];
  for (const plan of [exact, reference]) {
    const label = name + (plan === exact ? ' exact' : ' reference');
    const result = plan({...input});
    assert.deepEqual(normalize(result, dims, label), wanted, label);
    assert.deepEqual(bytes(input.pt), points, label + ' mutated points');
    assert.deepEqual(bytes(input.mask), mask, label + ' mutated mask');
    assert.deepEqual([...input.shape], dims, label + ' mutated shape');
  }
  ++checked;
  return wanted;
}

const fixed = (x, y = 0, z = 0) => [x, y, z, 0, 0, 0];
const low = ['0/0/0'], high = ['0/0/1'];
const both = [...low, ...high];
const ulpBelow64 = 2 ** -18;
const below64 = 64 - ulpBelow64;
assert.equal(Math.fround(below64), below64);

for (const [x, expected] of [
  [-1, []], [-1 + 2 ** -24, low], [-0.25, low], [-(2 ** -149), low],
  [-0, low], [0, low], [2 ** -149, low],
  [63 - ulpBelow64, low], [63, low], [63 + ulpBelow64, both],
  [63.5, both], [below64, both], [64, high], [64 + 2 ** -17, high],
]) {
  check('X boundary ' + x, tile([fixed(x)]), expected);
}
check('upper neighbor clipped', tile([fixed(below64)], {shape: [1, 1, 64]}), low);
check('all lower neighbors clipped', tile([fixed(-0.5, -0.75, -0.125)], {shape: [1, 1, 1]}), low);
check('last partial blocks', tile([fixed(192.5, 129.25, 64.75)], {shape: [65, 130, 193]}), ['1/2/3']);
check('outside at each upper edge', tile([fixed(193), fixed(0, 130), fixed(0, 0, 65)],
      {shape: [65, 130, 193]}), []);
check('outside diagonal ray', tile([[5, 5, -3, 1, 1, -1]], {D: 4}), []);
check('enters from negative X', tile([[-2, 0, 0, 1, 0, 0]], {D: 5}), low);

check('four seam blocks', tile([fixed(127.5, 191.5, 96)], {D: 17}),
      ['1/2/1', '1/2/2', '1/3/1', '1/3/2']);
check('eight seam blocks', tile([fixed(below64, below64, below64)]),
      ['0/0/0','0/0/1','0/1/0','0/1/1','1/0/0','1/0/1','1/1/0','1/1/1']);
check('two opposite samples, six unsupported corners',
      tile([[63.5, 63.5, 63.5, 1, -1, 1]], {D: 2}), ['0/1/0','1/0/1']);
check('jump across an untouched block', tile([[0, 1, 1, 128, 0, 0]], {D: 2, shift: 0.5}),
      ['0/0/0','0/0/2']);
check('translated to exact seam', tile([[63.5, 0, 0, -1, 0, 0]], {shift: -0.5}), high);
check('fractional negative translation', tile([[64, 0, 0, 1, 0, 0]], {shift: -0.125}), both);
// Points are stored in float32, but the translated positions can be much
// closer to a boundary. Rounding the latter to float32 loses a donor.
const fine = 2 ** -46;
check('just above 63 after translation', tile([[63, 0, 0, 1, 0, 0]], {shift:fine}), both);
check('just below 64 after translation', tile([[64, 0, 0, 1, 0, 0]], {shift:-fine}), both);
check('just inside negative boundary', tile([[-1, 0, 0, 1, 0, 0]], {shift:fine}), low);
check('zero weight on negative boundary', tile([[0, 0, 0, 1, 0, 0]], {shift:-1}), []);
check('positive tail at last partial voxel',
      tile([[65, 0, 0, 1, 0, 0]], {shift:-fine, shape:[1,1,65]}), high);
check('distinct keys past 32 bits', tile([fixed(0), fixed(0,0,16384), fixed(FULL-1,FULL-1,FULL-1)],
      {shape: [FULL,FULL,FULL]}), ['0/0/0','256/0/0','4095/4095/4095']);

check('no activity', tile([fixed(NaN), fixed(Infinity), fixed(3)], {mask:[0,0,0]}), []);
check('one invalid count per selected ray',
      tile([[NaN, Infinity, -Infinity, NaN, 0, 0]], {D: 17}), [], 1);
check('one active empty ray', tile([fixed(-7)]), []);
for (let field = 0; field < 6; ++field) {
  const rays = [NaN, Infinity, -Infinity, NaN].map(value => {
    const ray = fixed(63.5);
    ray[field] = value;
    return ray;
  });
  rays.push(fixed(64));
  check('nonfinite field ' + field, tile(rays, {D: 5, mask: [1,7,255,0,128]}), high, 3);
}

const diagonal = [
  [64.25, 67.5, 128.25, -0.375, 0.5, -0.625],
  [128.25, 63.5, -0.75, 0.125, -0.875, 0.5],
  [190.5, 129.25, 88.5, -0.3, -0.4, 0.8660254],
  [0, 0, 0, 0.75, -0.5, 0.375],
];
for (const shift of [-7.125, 0.25, 6.875]) {
  for (const D of [8, 17]) {
    const opts = {D, shift, shape: [129, 135, 195]};
    const forward = check('signed oblique', tile(diagonal, opts));
    const reversed = diagonal.map(ray => ray.map((v,i) => i < 3 ? v : -v)).reverse();
    const backward = check('opposite traversal', tile(reversed, {...opts, shift: -shift}));
    assert.deepEqual(forward, backward, 'ray reversal changed the donor set');
  }
}
check('already witnessed rectangle', tile([
  fixed(63.5,63.5,63.5), fixed(63.25,63.75,63.125), fixed(64), fixed(0), fixed(63.5)
]));
check('maximum depth with a stationary ray', tile([fixed(63)], {D: 4096}), low);

// Individual rays catch misses hidden by a different pixel in the same tile.
// Mixed tiles also challenge repeated chunks, memoization and mask handling.
const offsets = [-1, -0.875, -0.5, -0.125, -ulpBelow64, 0, 0.125, 0.5, 1];
const steps = [-129, -64, -1.5, -0.75, -0.125, 0, 0.125, 0.5, 1, 63, 128];
for (let n = 0; n < 256; ++n) {
  const dims = Array.from({length:3}, () => 1 + pick(321));
  const opts = {shape:dims, D:1+pick(23), shift:(pick(257)-128)/8};
  const rays = [], mask = [];
  for (let i = 0; i < 9; ++i) {
    const ray = [dims[2],dims[1],dims[0]].map(size => {
      const bases = [0, 64, 128, size-1, size, pick(size)];
      return bases[pick(bases.length)] + offsets[pick(offsets.length)];
    });
    for (let k = 0; k < 3; ++k)
      ray.push(pick(2) ? steps[pick(steps.length)] : (pick(2001)-1000)/1000);
    rays.push(ray);
    mask.push(pick(4) ? 1 + pick(255) : 0);
    if (i < 2) check('generated ' + n + ' ray ' + i, tile([ray], opts));
  }
  check('generated tile ' + n, tile(rays, {...opts, mask}));
}

// Defaults and malformed-input diagnostics belong to the optimized API.
const pt = new Float32Array(256*256*6), mask = new Uint8Array(256*256);
pt.set([63.5, 129, 67, 0, 0, -0.5], pt.length-6);
mask[mask.length-1] = 255;
const shape = [FULL,FULL,FULL];
assert.deepEqual(normalize(exact({pt,mask}),shape,'defaults'),
                 oracle({pt,mask,S:256,D:17,shift:0,shape}));
const valid = tile([fixed(1)]);
for (const patch of [{S:0},{S:1.5},{D:0},{D:4097},{D:1.5},{shift:NaN},{shift:LIMIT+1},
                     {shape:[0,1,1]},{shape:[1,FULL+1,1]},{shape:[1,1,1.5]}])
  assert.throws(() => exact({...valid,...patch}), RangeError);
for (const patch of [{shape:[1,1]},{mask:new Uint8Array(0)},{pt:new Float64Array(6)},
                     {mask:[1]},{pt:new Float32Array(5)}])
  assert.throws(() => exact({...valid,...patch}), TypeError);
assert.throws(() => exact(tile([fixed(LIMIT+128)])), RangeError);
assert.equal(exact(tile([fixed(LIMIT+128)], {mask:[0]})).invalid, 0);

console.log('PASS · ' + checked + ' generated fixtures checked against both planners');
console.log('Default options and rejection checks passed · seed 0x' + SEED.toString(16));
