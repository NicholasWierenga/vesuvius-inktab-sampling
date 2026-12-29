// SPDX-License-Identifier: MIT
// Read back the command's completed files. No renderer or CT reader is used here.
import {readdirSync} from 'node:fs'
import {join} from 'node:path'
import {read} from '../desktop/io.mjs'
import {verifyDeck} from './expect.mjs'

function requireValue(ok) { if (!ok) throw Error('Example differs') }
function check(root,planning,rendering) {
  requireValue(process.argv.length === 5)
  function output(folder,name,cap) {
    const dir = join(root,folder)
    requireValue(readdirSync(dir).join() === name)
    return read(join(dir,name),cap)
  }
  const bytes = output('request','request.json',4096)
  const request = JSON.parse(new TextDecoder('utf8',{fatal:true}).decode(bytes))
  const same = (a,b) => JSON.stringify(a) === JSON.stringify(b)
  requireValue(request.format === 'ITD1-request-1' && request.sign === 1 &&
    request.shift === 0 && request.depth === 17 && request.block === 64 &&
    request.geometry === 6901 && same(request.shape,[64,128,128]) &&
    same(request.parent,{w:16,h:12,W:121,H:89,step:8}) &&
    same(request.target,{x:9,y:11,width:103,height:67}) &&
    same(request.keys,[[0,0,0],[0,0,1],[0,1,0],[0,1,1]]) &&
    same(request.depthMask,[131071,131071,131071,131071]))
  const {supported,bytes:size} = verifyDeck(output('result','deck.itd',124250))
  requireValue(planning === JSON.stringify({ok:true,mode:'plan',keys:4,sites:6901,
    geometry:6901,bytes:bytes.length}))
  requireValue(rendering === JSON.stringify({ok:true,mode:'render',keys:4,sites:6901,
    geometry:6901,supported,loads:4,bytes:size}))
  return {ok:true,keys:4,stored:3,fill:1,layers:17,sites:6901,supported,bytes:size}
}

try { console.log(JSON.stringify(check(...process.argv.slice(2)))) }
catch { console.error('Generated example verification failed.'); process.exitCode = 2 }
