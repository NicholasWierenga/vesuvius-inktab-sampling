'use strict';
// SPDX-License-Identifier: MIT
// One IDAT per stored block, with one zlib stream across all chunks.
const {Buffer} = require('node:buffer');
const {createHash} = require('node:crypto');
const {crc32} = require('node:zlib');

function requireValid(ok) {
  if (!ok) throw Error('PNG verification failed');
}

async function verifyPng(spec) {
  try {
    const {W,H,read,rawSha256} = spec;
    requireValid(Number.isSafeInteger(W) && W > 0 && W <= 65536 &&
      Number.isSafeInteger(H) && H > 0 && H <= 65536);
    requireValid(typeof read === 'function' && typeof rawSha256 === 'string' &&
      rawSha256.length === 64 && /^[a-f0-9]{64}$/i.test(rawSha256));
    const stride = 2*W + 1, rawBytes = H*stride;

    async function take(n) {
      requireValid(n > 0 && n <= 65535);
      const b = await read(n);
      requireValid(Buffer.isBuffer(b) && b.length === n &&
        b.buffer instanceof ArrayBuffer && !b.buffer.resizable);
      return b;
    }

    const head = await take(33);
    requireValid(head.toString('hex',0,8) === '89504e470d0a1a0a' &&
      head.readUInt32BE(8) === 13 && head.readUInt32BE(12) === 0x49484452 &&
      head.readUInt32BE(16) === W && head.readUInt32BE(20) === H &&
      head[24] === 8 && head[25] === 4 && head[26] === 0 && head[27] === 0 && head[28] === 0 &&
      head.readUInt32BE(29) === crc32(head.subarray(12,29)));
    let a = 1, b = 0, column = 0, gray = 0;
    const hash = createHash('sha256');
    for (let left = rawBytes; left > 0;) {
      const length = Math.min(left,65535);
      const first = left === rawBytes, last = left === length;
      const start = first ? 10 : 8;
      const frame = await take(start+5);
      requireValid(frame.readUInt32BE(0) === length+5+(first ? 2 : 0)+(last ? 4 : 0) &&
        frame.readUInt32BE(4) === 0x49444154 &&
        (!first || frame.readUInt16BE(8) === 0x7801) &&
        frame[start] === Number(last) &&
        frame.readUInt16LE(start+1) === length && frame.readUInt16LE(start+3) === 65535-length);
      let crc = crc32(frame.subarray(4));
      const data = await take(length);
      crc = crc32(data,crc);
      hash.update(data);
      // A block can end after a filter or between a gray byte and its alpha.
      for (let i = 0; i < length; i++) {
        const v = data[i];
        a += v;
        b += a;
        if (column === 0) requireValid(v === 0);
        else if (column % 2 === 1) gray = v;
        else requireValid(v === 255 || (v === 0 && gray === 0));
        if (++column === stride) column = 0;
      }
      // At most 65,535 bytes between reductions. Both sums remain exact.
      a %= 65521;
      b %= 65521;
      const tail = await take(last ? 8 : 4);
      if (last) {
        requireValid(tail.readUInt32BE(0) === b*65536+a);
        crc = crc32(tail.subarray(0,4),crc);
      }
      requireValid(tail.readUInt32BE(last ? 4 : 0) === crc);
      left -= length;
    }
    const end = await take(12);
    requireValid(column === 0 && end.toString('hex') === '0000000049454e44ae426082' &&
      hash.digest('hex') === rawSha256.toLowerCase());
    return true;
  } catch {
    throw Error('PNG verification failed');
  }
}

module.exports = {verifyPng};
