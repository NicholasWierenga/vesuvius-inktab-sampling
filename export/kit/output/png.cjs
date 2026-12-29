'use strict';
// SPDX-License-Identifier: MIT
// Two grayscale-alpha streams. The sink owns each fresh chunk. Await every
// operation and discard both streams if any push, write or finish fails.
const {isUint8Array, isArrayBuffer} = require('node:util').types;
const {crc32} = require('node:zlib');
const BLOCK = 65535;
const typed = Object.getPrototypeOf(Uint8Array.prototype);
const lengthOf = Object.getOwnPropertyDescriptor(typed, 'length').get;
const bufferOf = Object.getOwnPropertyDescriptor(typed, 'buffer').get;
const resizable = Object.getOwnPropertyDescriptor(ArrayBuffer.prototype, 'resizable').get;

function checkRow(view, width) {
  if (!isUint8Array(view) || lengthOf.call(view) !== width)
    throw TypeError('Expected a full unsigned byte row');
  const backing = bufferOf.call(view);
  if (!isArrayBuffer(backing) || resizable.call(backing))
    throw TypeError('Expected fixed private row storage');
}

function pair(size) {
  return [Buffer.alloc(size), Buffer.alloc(size)];
}

function bookend(W, H, last) {
  const chunks = pair(last ? 12 : 33);
  for (const out of chunks) {
    if (last) {
      out.write('IEND', 4, 'ascii');
      out.writeUInt32BE(crc32(out.subarray(4,8)), 8);
    } else {
      out.set([137,80,78,71,13,10,26,10]);
      out.writeUInt32BE(13, 8);
      out.write('IHDR', 12, 'ascii');
      out.writeUInt32BE(W, 16);
      out.writeUInt32BE(H, 20);
      out.set([8,4], 24);
      out.writeUInt32BE(crc32(out.subarray(12,29)), 29);
    }
  }
  return chunks;
}

// Both rows are captured before the first call into the sink. The initial
// zero in each scanline is the PNG filter byte, also covered by Adler-32.
function snapshot(W, gray0, gray1, alpha) {
  for (const view of [gray0,gray1,alpha]) checkRow(view, W);
  const rows = pair(1 + 2*W);
  for (let x=0, p=1; x<W; ++x, p+=2) {
    const a=alpha[x], m=gray0[x], f=gray1[x];
    if (a !== 255 && !(a === 0 && m === 0 && f === 0))
      throw RangeError('Expected binary alpha and transparent black');
    rows[0][p] = m;
    rows[1][p] = f;
    rows[0][p+1] = rows[1][p+1] = a;
  }
  return rows;
}

// One IDAT per stored deflate block. The zlib wrapper spans all IDATs.
function openBlock(offset, raw) {
  const count = Math.min(BLOCK, raw - offset);
  const last = offset + count === raw;
  const start = offset === 0 ? 15 : 13;
  const chunks = pair(start + count + (last ? 4 : 0) + 4);
  for (const out of chunks) {
    out.writeUInt32BE(out.length - 12, 0);
    out.write('IDAT', 4, 'ascii');
    if (!offset) out.set([0x78,0x01], 8);
    out[start-5] = Number(last);
    out.writeUInt16LE(count, start-4);
    out.writeUInt16LE(BLOCK-count, start-2);
  }
  return {chunks, start, count, last, used:0};
}

function createPngPair({W,H,write}) {
  if (![W,H].every(n => Number.isSafeInteger(n) && n>=1 && n<=65536))
    throw RangeError('Unsupported PNG dimensions');
  if (typeof write !== 'function') throw TypeError('Expected a PNG sink');
  const stride = 1 + 2*W, raw = stride * H;
  const bytesEach = 51 + raw + 17 * Math.ceil(raw / BLOCK);
  const sums = [{a:1,b:0},{a:1,b:0}];
  let phase='open', next=0, offset=0, emitted=0, block=null;

  function seal() {
    const {chunks,start,count,last,used} = block;
    if (used !== count) throw Error('Incomplete stored block');
    for (let j=0; j<2; ++j) {
      const out = chunks[j];
      let {a,b} = sums[j];
      // A block has at most 65535 bytes, so both integer sums remain exact.
      for (let p=start; p<start+count; ++p) {
        a += out[p];
        b += a;
      }
      sums[j].a = a % 65521;
      sums[j].b = b % 65521;
      if (last) out.writeUInt32BE(sums[j].b * 65536 + sums[j].a, start+count);
      out.writeUInt32BE(crc32(out.subarray(4,-4)), out.length-4);
    }
    offset += count;
    block = null;
    return chunks;
  }

  function* packets(rows) {
    if (!rows) {
      if (next !== H) throw Error('Incomplete PNG pair');
      if (block) yield seal();
      if (offset !== raw || emitted + 12 !== bytesEach) throw Error('PNG size mismatch');
      yield bookend(W,H,true);
      return;
    }
    if (next === 0) yield bookend(W,H,false);
    for (let pos=0; pos<stride;) {
      if (!block) block = openBlock(offset,raw);
      const n = Math.min(stride-pos, block.count-block.used);
      for (let j=0; j<2; ++j)
        rows[j].copy(block.chunks[j], block.start+block.used, pos, pos+n);
      pos += n;
      block.used += n;
      if (block.used === BLOCK) yield seal();
    }
    ++next;
  }

  async function advance(final, y, gray0, gray1, alpha) {
    try {
      if (phase !== 'open') throw Error('Closed or concurrent PNG operation');
      phase = 'writing';
      if (!final && (y !== next || next >= H)) throw RangeError('Unexpected PNG row');
      const rows = final ? null : snapshot(W,gray0,gray1,alpha);
      gray0 = gray1 = alpha = null;
      for (const chunks of packets(rows)) {
        const size = chunks[0].length;
        for (let j=0; j<2; ++j) {
          const accepted = await write(j, chunks[j]);
          if (phase !== 'writing' || accepted === false) throw Error('PNG sink refused');
        }
        emitted += size;
      }
      phase = final ? 'finished' : 'open';
    } catch (error) {
      phase = 'failed';
      block = null;
      throw error;
    }
  }

  return Object.freeze({
    bytesEach,
    push(y,gray0,gray1,alpha) { return advance(false,y,gray0,gray1,alpha); },
    finish() { return advance(true); }
  });
}

module.exports = Object.freeze({createPngPair});
