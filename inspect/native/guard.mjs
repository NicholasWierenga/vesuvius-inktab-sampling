// SPDX-License-Identifier: MIT
// Read-only check. The caller independently trusts the list and all fill declarations.
import {createHash, hash} from 'node:crypto'
import {join} from 'node:path'
import {compileFunction} from 'node:vm'
import {openTifxyz} from '../geometry/tifxyz.mjs'
import {region} from '../registration/rays.mjs'
import {openCubes} from '../desktop/blocks.mjs'
import {read} from '../desktop/io.mjs'
import {pack} from './streamfast/pack.mjs'

const sha = bytes => hash('sha256', bytes, 'hex')
function need(ok) { if (!ok) throw Error('unsupported input') }

function inspect(core, mesh, list, ...box) {
  need(process.versions.node === '26.13.1' && process.permission &&
    ['addons','child','worker','net'].every(k => !process.permission.has(k)))
  const src = read(core, 45632)
  need(src.length === 45632 &&
    sha(src) === 'b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af')
  const host = Object.create(null)
  compileFunction(new TextDecoder().decode(src), ['window','fetch','navigator'])(host)
  need(box.length === 7 && box.every(s => /^(0|[1-9][0-9]{0,7})$/.test(s)))
  const [z,yDim,xDim,x,y,width,height] = box.map(Number)
  const shape = [z,yDim,xDim], target = {x,y,width,height}
  need(width <= 1536 && height <= 1536)
  const cap = 96 * 1024 * 1024, sha256 = {}
  let sourceBytes = 0
  for (const file of ['meta.json','x.tif','y.tif','z.tif']) {
    const bytes = read(join(mesh,file), file === 'meta.json' ? 65536 : cap-sourceBytes)
    sha256[file] = sha(bytes)
    sourceBytes += bytes.length
  }

  // Check the full-extent declaration and the exact knots that contribute
  // to this rectangle. The separate full-file packer must agree byte for byte.
  const source = openTifxyz(mesh)
  let request, gridSha256
  try {
    const {w,h,step} = source
    need(step === 20 && 12*w*h <= cap)
    request = {kind:'mesh', w,h,step,sign:1, ...target, sha256}
    const extent = region({...source,sign:1},target)
    const {left,top,cropW,cropH} = extent
    const xyz = source.readKnotRectangle(left,top,cropW,cropH)
    gridSha256 = sha(pack(host.InkCore,{...request,left,top,cropW,cropH,xyz}))
  } finally { source.close() }

  // Decode no URLs or paths from the mesh. Start from the operator's list.
  const bytes = read(list,137*6144)
  const rows = new TextDecoder('utf8',{fatal:true,ignoreBOM:true}).decode(bytes)
  const keys = /^\r?\n$/.test(rows) ? [] : rows.replace(/\r?\n$/, '').split(/\r?\n/,6145).map(line => {
    const m = /^(\d{1,4}) (\d{1,4}) (\d{1,4}) /.exec(line)
    need(m)
    return m.slice(1).map(Number)
  })
  need(keys.length <= 6144)
  keys.sort((a,b) => a[0]-b[0] || a[1]-b[1] || a[2]-b[2])
  const inventory = openCubes(list,shape,keys)
  const digest = createHash('sha256').update(sha(bytes))
  let stored = 0
  for (const key of keys) {
    const cube = inventory.chunk(...key)
    digest.update(cube ? '1' : '0')
    if (cube) { digest.update(cube); stored++ }
  }
  inventory.confirm()
  need(sha(read(list,137*6144)) === sha(bytes))
  return {shape,request,sourceBytes,gridSha256,blocks:keys.length,stored,
    listSha256:sha(bytes),inventorySha256:digest.digest('hex')}
}

try {
  process.stdout.write(JSON.stringify(inspect(...process.argv.slice(2)))+'\n')
} catch {
  process.stderr.write('Check reader, pitch, sheet, rectangle and cube inventory.\n')
  process.exitCode = 2
}
