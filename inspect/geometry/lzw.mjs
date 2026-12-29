// SPDX-License-Identifier: MIT
// One TIFF Compression=5 strip or padded tile, before predictor reversal.
const limit = 8 * 1024 * 1024

export function decodeLzw(bytes, expected) {
  if (!(bytes instanceof Uint8Array) || !ArrayBuffer.isView(bytes) ||
      !(bytes.buffer instanceof ArrayBuffer) || bytes.buffer.resizable ||
      bytes.length < 1 || bytes.length > limit)
    throw new TypeError('TIFXYZ: invalid LZW byte buffer')
  if (!Number.isSafeInteger(expected) || expected < 1 || expected > limit)
    throw new RangeError('TIFXYZ: invalid LZW decoded size')

  const out = new Uint8Array(expected)
  // Each phrase is already contiguous in the output. Its dictionary entry
  // needs just the previous phrase's position and its length plus one.
  const start = new Uint32Array(4096)
  const span = new Uint16Array(4096)
  let cursor = 0, bits = 0, pending = 0, used = 0
  let width = 9, next = 258, previous = -1, cleared = false
  for (;;) {
    // TIFF packs the high bit first even in a little-endian file.
    while (bits < width) {
      if (cursor === bytes.length) throw new Error('TIFXYZ: missing LZW end code')
      pending = (pending << 8) | bytes[cursor++]
      bits += 8
    }
    bits -= width
    const code = pending >>> bits
    pending &= (1 << bits) - 1

    if (code === 256) {
      cleared = true
      width = 9
      next = 258
      previous = -1
      continue
    }
    if (!cleared) throw new Error('TIFXYZ: missing initial LZW clear code')
    if (code === 257) {
      // Unused low bits of this last byte are padding. No extra bytes.
      if (cursor !== bytes.length || used !== expected)
        throw new Error('TIFXYZ: trailing LZW data or short output')
      return out
    }
    if (code > next || (code === next && previous < 0))
      throw new Error('TIFXYZ: undefined LZW code')

    if (previous >= 0 && next < 4096) {
      start[next] = previous
      span[next] = used - previous + 1
      next++
      // TIFF early change. Keep a full table frozen until the next clear.
      if (width < 12 && next === (1 << width) - 1) width++
    }

    previous = used
    if (code < 256) {
      if (used === expected) throw new Error('TIFXYZ: excess LZW output')
      out[used++] = code
    } else {
      const end = used + span[code]
      if (end > expected) throw new Error('TIFXYZ: excess LZW output')
      // A reference to the entry just installed overlaps by one byte.
      // A forward loop reads the byte we just produced for that last copy.
      let from = start[code]
      while (used < end) out[used++] = out[from++]
    }
  }
}
