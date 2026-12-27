// Straightforward reference. Each neighbor block with positive weight is visited.
export function planChunks({pt, mask, S, D, shift, shape}) {
  const keys = new Map();
  let invalid = 0;
  for (let i = 0, end = S * S; i < end; i++) {
    if (!mask[i]) continue;
    const b = 6 * i;
    if (!Number.isFinite(pt[b] + pt[b + 1] + pt[b + 2] + pt[b + 3] + pt[b + 4] + pt[b + 5])) {
      invalid++;
      continue;
    }
    for (let plane = 0; plane < D; plane++) {
      const t = plane - (D - 1) / 2 + shift;
      const x = pt[b] + t * pt[b + 3];
      const y = pt[b + 1] + t * pt[b + 4];
      const z = pt[b + 2] + t * pt[b + 5];
      if (x <= -1 || y <= -1 || z <= -1 ||
          x >= shape[2] || y >= shape[1] || z >= shape[0]) continue;
      const lastX = Math.min(shape[2] - 1, Math.ceil(x)) >> 6;
      const lastY = Math.min(shape[1] - 1, Math.ceil(y)) >> 6;
      const lastZ = Math.min(shape[0] - 1, Math.ceil(z)) >> 6;
      for (let iz = Math.max(0, Math.floor(z / 64)); iz <= lastZ; iz++)
        for (let iy = Math.max(0, Math.floor(y / 64)); iy <= lastY; iy++)
          for (let ix = Math.max(0, Math.floor(x / 64)); ix <= lastX; ix++) {
            const index = (iz * 4096 + iy) * 4096 + ix;
            if (!keys.has(index)) keys.set(index, [iz, iy, ix]);
          }
    }
  }
  return {keys, invalid};
}
