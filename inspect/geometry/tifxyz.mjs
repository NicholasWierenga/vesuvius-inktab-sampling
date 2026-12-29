// SPDX-License-Identifier: MIT
// Synchronous local directory adapter for a complete, trusted unmasked mesh.
import {closeSync, constants, fstatSync, lstatSync, openSync, opendirSync,
        readSync, realpathSync} from 'node:fs'
import {isAbsolute, join, resolve} from 'node:path'
import {createKnotReader} from './tiff.mjs'

const leaves = ['meta.json','x.tif','y.tif','z.tif']
const options = {bigint:true}
function requireFile(ok, reason) {
  if (!ok) throw Error('TIFXYZ: '+reason)
}
function identity(a,b) {
  requireFile(a.dev === b.dev && a.ino === b.ino && a.size === b.size &&
    a.mtimeNs === b.mtimeNs && a.ctimeNs === b.ctimeNs && a.nlink === b.nlink,
    'input changed')
}
function inspectDirectory(root) {
  const status = lstatSync(root,options)
  requireFile(status.isDirectory() && realpathSync.native(root) === root,
    'expected canonical directory')
  const missing = new Set(leaves)
  const directory = opendirSync(root,{bufferSize:5})
  try {
    for (let item; (item = directory.readSync()) !== null;) {
      requireFile(item.isFile() && missing.delete(item.name), 'unexpected member or sidecar')
    }
    requireFile(missing.size === 0, 'incomplete XYZ directory')
  } finally {
    directory.closeSync()
  }
  return status
}

function openMember(file,opened) {
  const initial = lstatSync(file,options)
  requireFile(initial.isFile() && initial.nlink === 1n && initial.size > 0n &&
    initial.size <= 9007199254740991n && realpathSync.native(file) === file,
    'expected an ordinary local file')
  const fd = openSync(file,constants.O_RDONLY | (constants.O_NOFOLLOW || 0) |
    (constants.O_NONBLOCK || 0))
  opened.push(fd)
  function check() {
    identity(initial,fstatSync(fd,options))
    identity(initial,lstatSync(file,options))
  }
  check()
  const size = Number(initial.size)
  function read(offset,length) {
    requireFile(Number.isSafeInteger(offset) && Number.isSafeInteger(length) &&
      offset >= 0 && length >= 1 && length <= 65536 && offset <= size-length,
      'read range')
    const result = new Uint8Array(length)
    let done = 0
    while (done < length) {
      const got = readSync(fd,result,done,length-done,offset+done)
      requireFile(got > 0, 'unexpected end of file')
      done += got
    }
    return result
  }
  return {read,check,size}
}

/** Keep the complete source stationary until close(). Call close in finally. */
export function openTifxyz(root) {
  requireFile(typeof root === 'string' && isAbsolute(root) && resolve(root) === root &&
    !/^[/\\]{2}/.test(root), 'expected an absolute local directory')
  const original = inspectDirectory(root)
  const opened = []
  let closed = false
  function close() {
    if (closed) return
    closed = true
    let failure
    while (opened.length) {
      try { closeSync(opened.pop()) } catch (error) { failure ??= error }
    }
    if (failure) throw failure
  }
  try {
    const members = leaves.map(leaf => openMember(join(root,leaf),opened))
    function verify() {
      identity(original,inspectDirectory(root))
      for (const member of members) member.check()
    }
    const [meta,...planes] = members
    const mesh = createKnotReader(planes,meta.read(0,meta.size))
    verify()
    function readKnotRectangle(left,top,width,height) {
      requireFile(!closed, 'reader closed')
      try {
        verify()
        const result = mesh.readKnotRectangle(left,top,width,height)
        verify()
        return result
      } catch (error) {
        close()
        throw error
      }
    }
    return Object.freeze({...mesh,readKnotRectangle,close})
  } catch (error) {
    close()
    throw error
  }
}
