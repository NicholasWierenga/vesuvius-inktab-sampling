// SPDX-License-Identifier: MIT

/** Undo TIFF Predictor 3 in an owned, fully inflated, padded single-channel
 *  Float32 tile. Return the same view with little-endian sample bytes. */
export function restoreFloat32(bytes, width, height) {
  if (!(bytes instanceof Uint8Array) || !(bytes.buffer instanceof ArrayBuffer) ||
      bytes.buffer.resizable) {
    throw new TypeError('TIFXYZ: expected a fixed, unshared Uint8Array')
  }
  if (!Number.isSafeInteger(width) || width < 1 ||
      !Number.isSafeInteger(height) || height < 1 ||
      width * height > 2097152 || bytes.length !== 4 * width * height) {
    throw new RangeError('TIFXYZ: invalid Float32 tile shape, length or 8 MiB budget')
  }

  const stride = 4 * width
  const row = new Uint8Array(stride)
  for (let start = 0; start < bytes.length; start += stride) {
    let src = start, value = 0
    // The delta chain continues across all four significance planes.
    // A stored row starts with the most significant bytes of its samples.
    for (let lane = 3; lane >= 0; lane--) {
      for (let dst = lane; dst < stride; dst += 4) {
        value = (value + bytes[src++]) & 255
        row[dst] = value
      }
    }
    bytes.set(row, start)
  }
  return bytes
}