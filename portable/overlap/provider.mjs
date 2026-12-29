// SPDX-License-Identifier: MIT
// Private adapter for one serial sampler. Only its interpolation code sees
// the returned map. Its block values may also belong to this call's LRU.
const SIDE = 64, SIZE = SIDE ** 3
const typed = Object.getPrototypeOf(Uint8Array.prototype)
const lengthOf = Object.getOwnPropertyDescriptor(typed, 'length').get
const backing = Object.getOwnPropertyDescriptor(typed, 'buffer').get

function snapshot(value, depth, height, width) {
  if (value === null) return null  // Supplier explicitly certifies fill.
  if (!(value instanceof Uint8Array) || lengthOf.call(value) !== SIZE)
    throw new TypeError('Expected a complete byte block')
  const storage = backing.call(value)
  if (!(storage instanceof ArrayBuffer) || storage.resizable)
    throw new TypeError('Expected a fixed, unshared 64-cubed byte block')
  const bytes = new Uint8Array(value)
  if (Math.min(depth, height, width) < SIDE) {
    // Keep the physical stride even where only a prefix of a row is real.
    for (let z = 0; z < SIDE; z++) {
      for (let y = 0; y < SIDE; y++) {
        const start = (z * SIDE + y) * SIDE
        const used = z < depth && y < height ? Math.min(width, SIDE) : 0
        for (let i = start + used; i < start + SIDE; i++)
          if (bytes[i]) throw new Error('Nonzero padding outside volume')
      }
    }
  }
  return bytes
}

function checkAbort(signal) {
  if (signal?.aborted) throw signal.reason ?? new Error('Aborted')
}

export function provider(shape, read, cap, stats, signal) {
  const [D, H, W] = shape
  if (typeof read !== 'function' || !Number.isInteger(cap) || cap < 0 || cap > 384)
    throw new TypeError('Invalid block source or capacity')
  const cache = new Map()

  return async keys => {
    checkAbort(signal)
    if (!Array.isArray(keys) || keys.length > 128) throw new RangeError('Block burst')
    // Snapshot the complete order before the first callback. Updating an
    // existing Map entry keeps its position, even for out-of-order replies.
    const cells = new Map()
    for (const address of keys) {
      if (!Array.isArray(address) || address.length !== 3) throw new TypeError('Expected ZYX')
      const [z, y, x] = address, key = [z, y, x]
      const id = (z * 4096 + y) * 4096 + x
      if (!key.every(Number.isSafeInteger) || z < 0 || y < 0 || x < 0 ||
          z * SIDE >= D || y * SIDE >= H || x * SIDE >= W || cells.has(id))
        throw new RangeError('Invalid or duplicate block address')
      cells.set(id, key)
    }

    try {
      for (const [id, [z, y, x]] of cells) {
        checkAbort(signal)
        if (cache.has(id)) {
          stats.hits++
          cells.set(id, cache.get(id))
        } else {
          stats.blocks++
          const result = read(z, y, x)
          const copy = v => snapshot(v, D - z * SIDE, H - y * SIDE, W - x * SIDE)
          // A direct result may alias scratch recycled by the next read.
          cells.set(id, typeof result?.then === 'function'
            ? Promise.resolve(result).then(copy) : copy(result))
        }
      }
      const settled = await Promise.all(cells.values())
      checkAbort(signal)
      let i = 0
      for (const id of cells.keys()) {
        const body = settled[i++]
        if (!cache.has(id)) {
          if (body === null) stats.providersEmpty++
          else stats.providersStored++
        }
        cells.set(id, body)
      }
    } catch (reason) {
      await Promise.allSettled(cells.values())
      throw reason
    }

    // Count all hits against the pre-burst cache. A hit can be evicted
    // by an earlier key before its own turn to become most recent.
    if (cap) {
      for (const [id, body] of cells) {
        cache.delete(id)
        if (cache.size === cap) {
          cache.delete(cache.keys().next().value)
          stats.evictions++
        }
        cache.set(id, body)
      }
      stats.peak = Math.max(stats.peak, cache.size)
    }
    return cells
  }
}
