// Optional strict profile. This helper contains no provider or transport.
const inkStrict = (() => {
  const bodySize = 64 ** 3;
  const entryCount = 16 ** 3;
  const tableSize = entryCount * 16;
  const absent = (1n << 64n) - 1n;
  const maxAddress = BigInt(Number.MAX_SAFE_INTEGER);
  const counts = {
    invalidTiles: 0, invalidRays: 0, invalidNormals: 0, invalidOrigins: 0,
    rejectedIndices: 0, rejectedBlocks: 0, emptyEntries: 0
  };

  function requireValue(ok, reason) {
    if (!ok) throw new Error("Strict source: " + reason);
  }
  function bytes(value, length, what) {
    requireValue(value instanceof Uint8Array && value.byteLength === length, what);
    return value;
  }
  function layout(meta) {
    const dims = (a, n) => Array.isArray(a) && a.length === 3 && a.every(v => v === n);
    const layout = meta?.codecs?.[0]?.configuration;
    const ix = layout?.index_codecs;
    requireValue(meta?.data_type === "uint8" && meta.fill_value === 0 &&
      Array.isArray(meta.shape) && meta.shape.length === 3 &&
      meta.shape.every(n => Number.isInteger(n) && n > 0 && n <= 262144) &&
      dims(meta.chunk_grid?.configuration?.chunk_shape, 1024) &&
      meta.codecs.length === 1 && meta.codecs[0].name === "sharding_indexed" &&
      dims(layout?.chunk_shape, 64) && layout.index_location === "end" &&
      Array.isArray(ix) && ix.length === 2 && ix[0]?.name === "bytes" &&
      ix[0]?.configuration?.endian === "little" && ix[1]?.name === "crc32c",
      "need a declared zero-fill uint8 grid with a little-endian CRC32C end index");
  }

  // Reflected Castagnoli CRC for the index, excluding the four-byte trailer.
  const table = Uint32Array.from({length: 256}, (_, seed) => {
    let bits = seed;
    for (let j = 0; j !== 8; ++j)
      bits = (bits >>> 1) ^ ((bits & 1) ? 0x82f63b78 : 0);
    return bits;
  });
  function parseIndex(raw) {
    requireValue(raw != null, "shard unavailable, absence is unverified");
    bytes(raw, tableSize + 4, "expected exactly 65,540 index bytes");
    const copy = new Uint8Array(raw);
    const view = new DataView(copy.buffer);
    let crc = -1;
    for (let i = 0; i !== tableSize; ++i)
      crc = (crc >>> 8) ^ table[(crc ^ copy[i]) & 255];
    requireValue((~crc >>> 0) === view.getUint32(tableSize, true), "index checksum mismatch");
    for (let p = 0; p < tableSize; p += 16) {
      const start = view.getBigUint64(p, true);
      const size = view.getBigUint64(p + 8, true);
      if (start === absent && size === absent) continue;
      requireValue(size > 0n && size <= 2147483647n && start + size <= maxAddress,
        "invalid shard entry or incomplete absence marker");
    }
    return view;
  }

  function drop(store, key, expected) {
    if (store.get(key) === expected) store.delete(key);
  }

  // Each new index has one deadline and one promise shared by all waiters.
  // A late failure cannot evict a newer attempt at the same key.
  function index(store, key, readSuffix, deadlineMs = 60000) {
    if (store.has(key)) return store.get(key);
    let timer;
    const expired = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("Strict source: shard index timed out")), deadlineMs);
    });
    const job = Promise.race([Promise.resolve().then(readSuffix), expired])
      .then(parseIndex).finally(() => clearTimeout(timer));
    store.set(key, job);
    job.catch(() => { counts.rejectedIndices++; drop(store, key, job); });
    return job;
  }

  async function block(volume, zyx, decoderPromise) {
    const [z, y, x] = zyx;
    requireValue(zyx.every((v, i) => Number.isInteger(v) && v >= 0 && v*64 < volume.shape[i]),
      "outside the chunk grid");
    const shardId = zyx.map(v => Math.floor(v / 16)).join("/");
    const view = await volume.shard(shardId);
    requireValue(view instanceof DataView && view.byteLength === tableSize + 4, "unreadable index");
    const ordinal = ((z % 16) * 16 + (y % 16)) * 16 + (x % 16);
    const position = view.getBigUint64(16 * ordinal, true);
    const length = view.getBigUint64(16 * ordinal + 8, true);
    if (position === absent && length === absent) {
      counts.emptyEntries++;
      return null;
    }
    requireValue(length > 0n && length <= 2147483647n && position + length <= maxAddress,
      "invalid address");
    const n = Number(length);
    const [expand, raw] = await Promise.all([
      decoderPromise(), volume.read(shardId, Number(position), n)
    ]);
    bytes(raw, n, "missing or truncated listed body");
    return bytes(expand(raw), bodySize, "decoded block must contain exactly 262,144 bytes");
  }

  // Guard both allocations, reported output size, decoder return and cleanup.
  function decode(api, input) {
    let src = 0, dst = 0;
    try {
      src = api.malloc(input.byteLength);
      requireValue(src !== 0, "decoder input allocation failed");
      new Uint8Array(api.memory.buffer, src, input.byteLength).set(input);
      const advertised = api.vc_delta3d_decoded_size(src, input.byteLength);
      requireValue(advertised === bodySize, "wrong decoded size");
      dst = api.malloc(bodySize);
      requireValue(dst !== 0, "decoder output allocation failed");
      const status = api.vc_delta3d_decompress(src, input.byteLength, dst, bodySize);
      requireValue(status === 0, "decompression failed");
      return new Uint8Array(new Uint8Array(api.memory.buffer, dst, bodySize));
    } finally {
      if (dst) api.free(dst);
      if (src) api.free(src);
    }
  }

  function hit(store, key, entry) {
    store.delete(key);
    store.set(key, entry);
    return Promise.resolve(entry.p).then(value => {
      if (value === null) return null;
      return bytes(value, bodySize, "malformed cached output");
    }).catch(error => {
      drop(store, key, entry);
      throw error;
    });
  }

  function observe(samples, selected, invalid) {
    if (invalid === 0) return;
    requireValue(Number.isSafeInteger(invalid) && invalid > 0, "invalid ray accounting");
    let normals = 0, origins = 0, union = 0;
    for (let i = 0; i < selected.length; ++i) {
      if (!selected[i]) continue;
      const first = 6 * i;
      let p = true, n = true;
      for (let a = first; a < first + 3; ++a) {
        p = p && Number.isFinite(samples[a]);
        n = n && Number.isFinite(samples[a + 3]);
      }
      if (!p) origins++;
      if (!n) normals++;
      if (!p || !n) union++;
    }
    requireValue(invalid === union, "planner invalid-ray count disagrees with geometry");
    counts.invalidTiles++;
    counts.invalidRays += union;
    counts.invalidNormals += normals;
    counts.invalidOrigins += origins;
  }

  return Object.freeze({layout, index, block, decode, drop, hit, observe, counts});
})();
