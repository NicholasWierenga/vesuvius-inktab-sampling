// SPDX-License-Identifier: MIT
// A small mathematical field. The empty lower-right cube is certified by construction.
import {Buffer} from 'node:buffer'
import {mkdirSync, readdirSync, realpathSync, writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {read} from '../desktop/io.mjs'
import {plane} from './plane.mjs'

function cube(by,bx) {
  const bytes = new Uint8Array(64**3)
  if (by && bx) return bytes
  for (let z=0; z<64; ++z) {
    for (let j=0; j<64; ++j) for (let i=0; i<64; ++i) {
      const x = bx*64+i, y = by*64+j, p = 4096*z+64*j+i
      bytes[p] = 16 + x + Math.floor(y/2) + Math.floor(z/2)
      const q = x - 82 - (z - 32)
      if (q >= 0 && ((q <= 2 && y >= 26 && y <= 50) ||
                     (q <= 11 && y >= 48 && y <= 50))) bytes[p] = 255
      if (x >= 54 && x <= 62 && y >= 38 && y <= 46) bytes[p] = z === 38 ? 212 : 0
      if ((x-38)*(x-38)+(y-40)*(y-40) <= 81) bytes[p] = 0
    }
  }
  return bytes
}

function generate(dir) {
  if (process.argv.length !== 3 || realpathSync.native(dir) !== dir ||
      dir === '/' || readdirSync(dir).length !== 0) throw Error('Expected a fresh directory')
  const mesh = join(dir,'mesh'), cubes = join(dir,'cubes')
  for (const name of [mesh,cubes]) mkdirSync(name,{mode:0o700})
  function save(root,name,bytes) {
    const file = join(root,name)
    writeFileSync(file,bytes,{flag:'wx',mode:0o400})
    if (Buffer.compare(read(file,bytes.length),bytes) !== 0) throw Error('Readback')
  }
  save(mesh,'meta.json',Buffer.from('{"scale":0.125}\n'))
  for (const [axis,file] of ['x.tif','y.tif','z.tif'].entries()) save(mesh,file,plane(axis))

  let list = ''
  for (let y=0; y<2; ++y) for (let x=0; x<2; ++x) {
    const body = cube(y,x)
    const name = y && x ? '-' : '0.'+y+'.'+x+'.raw'
    if (name === '-') {
      if (body.some(Boolean)) throw Error('Fill conflict')
    } else save(cubes,name,body)
    list += '0 '+y+' '+x+' '+name+'\n'
  }
  save(cubes,'cubes.txt',Buffer.from(list))
}

try { generate(process.argv[2]) }
catch { console.error('Could not prepare the generated example.'); process.exitCode = 2 }
