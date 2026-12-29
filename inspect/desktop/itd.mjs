// SPDX-License-Identifier: MIT
// ITD1 for complete, centered, positive-normal rectangles. The caller checks
// the parent extent, source availability and sampling order before encoding.
import { Buffer } from 'node:buffer'
import { crc32 } from 'node:zlib'

function requireBytes(a, length) {
  if (!(a instanceof Uint8Array) || a.length !== length ||
      !(a.buffer instanceof ArrayBuffer) || a.buffer.resizable)
    throw Error('ITD1 byte layout')
}

function inspect({ x, y, width, height }, planes, support) {
  if (![x, y, width, height].every(Number.isSafeInteger) ||
      width < 1 || width > 2048 || height < 1 || height > 2048 ||
      x < 0 || y < 0 || x + width > 0x7fffffff || y + height > 0x7fffffff)
    throw Error('ITD1 rectangle')
  const n = width * height
  requireBytes(planes, 17 * n)
  requireBytes(support, n)
  let count = 0
  for (let i = 0; i < n; ++i) {
    let p = i
    while (p < planes.length && planes[p] === 0) p += n
    const bit = Number(p < planes.length)
    if (support[i] !== bit) throw Error('ITD1 inconsistent support')
    count += bit
  }
  return { x, y, width, height, n, count }
}

function checksum(bytes) {
  return crc32(bytes.subarray(32), crc32(bytes.subarray(0, 28)))
}

export function encode(target, planes, support) {
  const { x, y, width, height, n, count } = inspect(target, planes, support)
  const bytes = new Uint8Array(32 + 18 * n)
  const h = new DataView(bytes.buffer, 0, 32)
  bytes.set([73, 84, 68, 49])
  h.setUint32(4, width, true)
  h.setUint32(8, height, true)
  h.setUint32(12, x, true)
  h.setUint32(16, y, true)
  bytes.set([1, 0, 17, 0], 20)
  h.setUint32(24, count, true)
  bytes.set(support, 32)
  bytes.set(planes, 32 + n)
  h.setUint32(28, checksum(bytes), true)
  return bytes
}

// Check a reopened file against the original arrays without a second encoding.
// A return value of zero is a valid, entirely unsupported rectangle.
export function verify(bytes, target, planes, support) {
  const { x, y, width, height, n, count } = inspect(target, planes, support)
  requireBytes(bytes, 32 + 18 * n)
  const h = new DataView(bytes.buffer, bytes.byteOffset, 32)
  if (h.getUint32(0) !== 0x49544431 ||
      h.getUint32(4, true) !== width || h.getUint32(8, true) !== height ||
      h.getUint32(12, true) !== x || h.getUint32(16, true) !== y ||
      bytes[20] !== 1 || bytes[21] !== 0 || bytes[22] !== 17 || bytes[23] !== 0 ||
      h.getUint32(24, true) !== count) throw Error('ITD1 header mismatch')
  if (h.getUint32(28, true) !== checksum(bytes)) throw Error('ITD1 checksum mismatch')
  if (Buffer.compare(bytes.subarray(32, 32 + n), support) ||
      Buffer.compare(bytes.subarray(32 + n), planes)) throw Error('ITD1 payload mismatch')
  return count
}
