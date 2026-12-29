// SPDX-License-Identifier: MIT
// Independent check for the generated example only. The flat grid hits integer voxels.

function valueAt(x, y, z) {
  if (x >= 64 && y >= 64) return 0
  if ((x - 38) ** 2 + (y - 40) ** 2 <= 81) return 0
  if (54 <= x && x <= 62 && 38 <= y && y <= 46) return z === 38 ? 212 : 0
  const left = 50 + z
  const right = left + (y >= 48 ? 11 : 2)
  if (26 <= y && y <= 50 && left <= x && x <= right) return 255
  return 16 + x + (y >> 1) + (z >> 1)
}

function crc32(bytes) {
  let r = 0xffffffff
  for (let i = 0; i < bytes.length; ++i) {
    if (28 <= i && i < 32) continue
    r ^= bytes[i]
    for (let bit = 0; bit < 8; ++bit) r = (r >>> 1) ^ (r & 1 ? 0xedb88320 : 0)
  }
  return ~r >>> 0
}

export function verifyDeck(bytes) {
  const width = 103, height = 67, sites = width * height
  if (!(bytes instanceof Uint8Array) || bytes.length !== 32 + 18 * sites)
    throw new Error('Unexpected example deck length or type')
  const h = new DataView(bytes.buffer, bytes.byteOffset, 32)
  if (String.fromCharCode(...bytes.subarray(0, 4)) !== 'ITD1' ||
      h.getUint32(4, true) !== width || h.getUint32(8, true) !== height ||
      h.getUint32(12, true) !== 9 || h.getUint32(16, true) !== 11 ||
      bytes[20] !== 1 || bytes[21] !== 0 || bytes[22] !== 17 || bytes[23] !== 0)
    throw new Error('Unexpected example deck registration or layout')
  if (h.getUint32(28, true) !== crc32(bytes)) throw new Error('Example deck checksum mismatch')

  // Parent (9,11) maps to (17,19). Plane zero is Z=24 and plane 16 is Z=40.
  let supported = 0
  for (let i = 0; i < sites; ++i) {
    const x = 17 + i % width, y = 19 + Math.floor(i / width)
    let mask = 0
    for (let d = 0; d < 17; ++d) {
      const expected = valueAt(x, y, 24 + d)
      if (bytes[32 + (d + 1) * sites + i] !== expected)
        throw new Error(`Example intensity mismatch at site ${i}, plane ${d}`)
      if (expected !== 0) mask = 1
    }
    if (bytes[32 + i] !== mask) throw new Error(`Example support mismatch at site ${i}`)
    supported += mask
  }
  // The fill covers 56 by 22 sites. The separate radius-nine disk covers 253.
  if (supported !== 5416 || h.getUint32(24, true) !== supported)
    throw new Error('Unexpected example support count')
  return {supported, bytes: bytes.length}
}
