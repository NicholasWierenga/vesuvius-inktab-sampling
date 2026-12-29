// SPDX-License-Identifier: MIT
// Trusted Linux caller. No discovery, inferred fills, downloads or retries.
import {endianness} from 'node:os'
import {isAbsolute,resolve} from 'node:path'
import {register} from './registration.mjs'
import {plan,render} from './sample.mjs'
import {openCubes} from './blocks.mjs'
import {encode,verify} from './itd.mjs'
import {dimensions,loadRequest,serialize} from './request.mjs'
import {publish} from './io.mjs'

const usage = [
  'plan   CORE MESH Z Y X x y width height NEW_REQUEST_DIR',
  'render CORE MESH REQUEST_JSON LIST NEW_DECK_DIR',
  'make   CORE MESH Z Y X x y width height LIST NEW_DECK_DIR'
].join('\n')
let phase = 'arguments'
function requireValue(value) {
  if (!value) throw Error('Deck refused')
}

function integer(token) {
  requireValue(/^(0|[1-9][0-9]{0,9})$/.test(token))
  return Number(token)
}

function direct(p) {
  requireValue(isAbsolute(p) && p !== '/' && p === resolve(p) &&
    !/[\x00-\x1f*,?]/.test(p))
}

function run([mode,core,mesh,...args]) {
  const fromFile = mode === 'render', planning = mode === 'plan'
  requireValue((fromFile || planning || mode === 'make') &&
    args.length === (fromFile ? 3 : planning ? 8 : 9))
  const out = args.pop()
  const list = planning ? undefined : args.pop()
  for (const p of [core,mesh,out,list,fromFile ? args[0] : undefined])
    if (p !== undefined) direct(p)
  requireValue(out !== mesh && !out.startsWith(mesh+'/'))
  phase = 'runtime'
  requireValue(process.platform === 'linux' && endianness() === 'LE' &&
    process.versions.node === '26.13.1' && process.permission &&
    ['net','worker','child','addons'].every(s => !process.permission.has(s)))

  phase = 'request'
  const saved = fromFile ? loadRequest(args[0]) : undefined
  const [Z,Y,X,x,y,width,height] = fromFile ? [] : args.map(integer)
  const {shape,target} = saved ?? dimensions([Z,Y,X],{x,y,width,height})
  phase = 'registration'
  const registration = register(core,mesh,shape,target)
  const context = {shape,target,rays:registration.rays}
  phase = 'planning'
  const planned = plan(context)
  const request = serialize(context,registration.identity,planned)
  if (saved) {
    phase = 'request agreement'
    saved.match(request)
  }

  let output = request, source
  const result = {ok:true,mode,keys:planned.keys.length,sites:planned.sites,geometry:planned.geometry}
  if (!planning) {
    phase = 'cube list'
    source = openCubes(list,shape,planned.keys)
    phase = 'sampling'
    const {planes,support,supported,loads} = render(context,planned,source.chunk)
    phase = 'encoding'
    output = encode(target,planes,support)
    requireValue(verify(output,target,planes,support) === supported)
    Object.assign(result,{supported,loads})
  }
  const report = JSON.stringify({...result,bytes:output.length})
  phase = 'commit'
  publish(out,planning ? 'request.json' : 'deck.itd',output,() => {
    phase = 'source confirmation'
    saved?.confirm()
    source?.confirm()
    registration.confirm()
    phase = 'commit'
  })
  return report
}

const args = process.argv.slice(2)
if (args.length === 1 && args[0] === '--help') console.log(usage)
else {
  try { console.log(run(args)) }
  catch {
    process.exitCode = 2
    console.error(JSON.stringify({ok:false,phase}))
  }
}
