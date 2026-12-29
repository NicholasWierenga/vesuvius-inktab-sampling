// SPDX-License-Identifier: MIT
// Pure dispatch predicate shared by the sampler and its external verifier.
// It never calls a provider, constructs a Sheet or projects future origins.
import {region} from '../panel.mjs'

export function selected(spec, xyz, capacity) {
  if (!(xyz instanceof Uint8Array) || !Number.isInteger(capacity) ||
      capacity < 1 || capacity > 384 || spec?.k !== 5 ||
      !Array.isArray(spec.origins) || spec.origins.length !== 25) return null
  const first = spec.origins[0]
  if (!Array.isArray(first)) return null
  const [x, y] = first
  if (!Number.isSafeInteger(x) || !Number.isSafeInteger(y) ||
      x < 0 || y < 0 || x % 128 || y % 128) return null
  for (let i = 0; i < 25; ++i) {
    const q = spec.origins[i]
    if (!Array.isArray(q) || q.length !== 2 ||
        q[0] !== x + (i % 5) * 128 || q[1] !== y + Math.floor(i / 5) * 128) return null
  }
  // A legal explicit subset may not be the complete roster for this
  // rectangle. Keep any such case, including extra clamps, on the base.
  if (!Number.isSafeInteger(spec.w) || !Number.isSafeInteger(spec.h) ||
      !Number.isSafeInteger(spec.step) || spec.step < 1 || spec.step > 64 ||
      x + 768 > 1 + (spec.w - 1) * spec.step ||
      y + 768 > 1 + (spec.h - 1) * spec.step) return null
  const s = region(spec, {x:x+128, y:y+128, width:512, height:512})
  if (s.origins.length !== 25 || s.left !== spec.left || s.top !== spec.top ||
      s.cropW !== spec.cropW || s.cropH !== spec.cropH) return null
  for (let i = 0; i < 25; ++i)
    if (s.origins[i][0] !== spec.origins[i][0] || s.origins[i][1] !== spec.origins[i][1])
      return null
  return s
}
