// SPDX-License-Identifier: MIT
// Trusted, stationary local files in private directories on Linux.
import {Buffer} from 'node:buffer'
import {closeSync, constants, fstatSync, lstatSync, mkdirSync, openSync,
        readSync, realpathSync, renameSync, writeSync} from 'node:fs'
import {dirname, isAbsolute, join, resolve} from 'node:path'

const statOptions = {bigint:true}
const chunk = 1024 * 1024

function requireIO(ok, message) {
  if (!ok) throw Error('Deck I/O: ' + message)
}

function absolute(file) {
  requireIO(typeof file === 'string' && isAbsolute(file) &&
    resolve(file) === file && dirname(file) !== file, 'expected absolute file path')
}

// A change detector for a trusted source, not a content digest.
function key(s) {
  requireIO(s.isFile() && s.nlink === 1n, 'expected single-link regular file')
  return [s.dev, s.ino, s.size, s.mtimeNs, s.ctimeNs].join(':')
}

export function stamp(file, cap, exact = false) {
  absolute(file)
  requireIO(Number.isSafeInteger(cap) && cap > 0, 'invalid byte limit')
  const s = lstatSync(file, statOptions)
  requireIO(s.size > 0n && (exact ? s.size === BigInt(cap) : s.size <= BigInt(cap)),
    'unexpected file size')
  requireIO(realpathSync.native(file) === file, 'expected canonical path')
  return key(s)
}

// Allocate the result once for a source, or just one comparison buffer for readback.
function transfer(file, cap, expected, compare) {
  const before = stamp(file, cap, compare !== undefined)
  requireIO(expected === undefined || before === expected, 'input changed')
  const fd = openSync(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  let bytes
  try {
    const start = fstatSync(fd, statOptions)
    requireIO(key(start) === before, 'opened file changed')
    const size = Number(start.size)
    bytes = new Uint8Array(compare ? Math.min(size, chunk) : size)
    for (let offset = 0; offset < size;) {
      const n = readSync(fd, bytes, compare ? 0 : offset, Math.min(chunk, size - offset), offset)
      requireIO(n > 0, 'short read')
      if (compare) requireIO(Buffer.compare(bytes.subarray(0, n),
        compare.subarray(offset, offset + n)) === 0, 'readback differs')
      offset += n
    }
    requireIO(key(fstatSync(fd, statOptions)) === before, 'changed during read')
  } finally {
    closeSync(fd)
  }
  requireIO(stamp(file, cap) === before, 'changed after read')
  return bytes
}

export function read(file, cap, expected = undefined) {
  return transfer(file, cap, expected)
}

function directoryKey(dir) {
  const s = lstatSync(dir, statOptions)
  requireIO(s.isDirectory() && realpathSync.native(dir) === dir,
    'expected canonical output directory')
  return [s.dev, s.ino].join(':')
}

// The caller owns the parent exclusively and keeps the output outside its inputs.
// confirm() must throw on a source change and return nothing on success.
// Only the final rename publishes a file. No durability or hostile-writer guarantee.
export function publish(dir, name, bytes, confirm = undefined) {
  absolute(dir)
  requireIO(name === 'request.json' || name === 'deck.itd', 'invalid output name')
  requireIO(confirm === undefined || typeof confirm === 'function', 'invalid confirmation')
  requireIO(bytes instanceof Uint8Array && bytes.length > 0 &&
    bytes.buffer instanceof ArrayBuffer && !bytes.buffer.resizable, 'expected fixed local bytes')
  directoryKey(dirname(dir))
  mkdirSync(dir, {mode:0o700})
  const created = directoryKey(dir)
  const file = join(dir, name)
  const part = file + '.partial'
  const fd = openSync(part, 'wx', 0o400)
  let written
  try {
    for (let offset = 0; offset < bytes.length;) {
      const n = writeSync(fd, bytes, offset, Math.min(chunk, bytes.length - offset), offset)
      requireIO(n > 0, 'short write')
      offset += n
    }
    written = key(fstatSync(fd, statOptions))
  } finally {
    closeSync(fd)
  }
  transfer(part, bytes.length, written, bytes)
  if (confirm !== undefined) requireIO(confirm() === undefined, 'confirmation must return nothing')
  requireIO(directoryKey(dir) === created, 'output directory changed')
  requireIO(stamp(part, bytes.length, true) === written, 'staging file changed')
  requireIO(lstatSync(file, {throwIfNoEntry:false}) === undefined, 'output already exists')
  renameSync(part, file)
}
