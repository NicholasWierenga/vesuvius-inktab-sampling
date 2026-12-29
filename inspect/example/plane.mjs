// SPDX-License-Identifier: MIT

// A single synthetic 16 × 12 knot plane in a padded 16 × 16 BigTIFF tile.
export function plane(axis) {
  if (![0, 1, 2].includes(axis)) throw new RangeError('Expected axis 0, 1 or 2')

  // Each row starts with a clear code and 64 literal bytes. This keeps
  // every TIFF LZW code nine bits wide, including the final end code.
  const tile = new Uint8Array(Math.ceil((16 * 65 + 1) * 9 / 8))
  let bit = 0
  function code(n) {
    for (let shift = 8; shift >= 0; shift--, bit++) {
      tile[bit >> 3] |= ((n >> shift) & 1) << (7 - (bit & 7))
    }
  }
  const row = new DataView(new ArrayBuffer(64))
  for (let r = 0; r < 16; r++) {
    for (let c = 0; c < 16; c++) {
      const xyz = [8 + 8 * c, 8 + 8 * r, 32]
      row.setFloat32(4 * c, r < 12 ? xyz[axis] : 0, false)
    }
    // Predictor 3 takes the high bytes first. Its differences continue
    // across byte lanes, restarting only at each stored row.
    code(256)
    let last = 0
    for (let lane = 0; lane < 4; lane++) {
      for (let c = 0; c < 16; c++) {
        const next = row.getUint8(4 * c + lane)
        code((next - last) & 255)
        last = next
      }
    }
  }
  code(257)

  // One inline value per tag. Put the directory on an eight-byte boundary
  // after the tile. The unused bytes and the next-directory link stay zero.
  const short = 3, long = 4, rational = 5, long8 = 16
  const unit = 0x100000001n // little-endian RATIONAL 1/1
  const tags = [
    [256, long, 16], [257, long, 12], [258, short, 32], [259, short, 5],
    [262, short, 1], [266, short, 1], [274, short, 1], [277, short, 1],
    [282, rational, unit], [283, rational, unit], [284, short, 1],
    [296, short, 1], [317, short, 3], [322, long, 16], [323, long, 16],
    [324, long8, 16], [325, long8, tile.length], [339, short, 3]
  ]
  const directory = 16 + 8 * Math.ceil(tile.length / 8)
  const file = new Uint8Array(directory + 8 + 20 * tags.length + 8)
  const view = new DataView(file.buffer)
  file.set([0x49, 0x49, 43, 0, 8, 0, 0, 0])
  view.setBigUint64(8, BigInt(directory), true)
  file.set(tile, 16)
  view.setBigUint64(directory, BigInt(tags.length), true)
  let p = directory + 8
  for (const [tag, type, value] of tags) {
    view.setUint16(p, tag, true)
    view.setUint16(p + 2, type, true)
    view.setBigUint64(p + 4, 1n, true)
    view.setBigUint64(p + 12, BigInt(value), true)
    p += 20
  }
  return file
}
