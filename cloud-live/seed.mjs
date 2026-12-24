import {webcrypto as c} from 'node:crypto'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import {bundle} from './build.mjs'
import {prepare} from './prepare.mjs'
process.umask(0o077)
const packets=prepare()
const keys=await c.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},false,['sign','verify'])
fs.mkdirSync('dist',{recursive:true})
fs.writeFileSync('dist/key.mjs',"export const pub='"+Buffer.from(await c.subtle.exportKey('spki',keys.publicKey)).toString('base64')+"'")
await bundle()
console.log('Built import Worker')
const wait=ms=>new Promise(r=>setTimeout(r,ms))
async function call(p,b){
 const t=String(Date.now())
 const sig=await c.subtle.sign({name:'ECDSA',hash:'SHA-256'},keys.privateKey,Buffer.from(p+'|'+t+'|'+b))
 const r=await fetch('https://observatory-daily.example.invalid'+p,{method:'POST',body:b,headers:{'x-time':t,'x-proof':Buffer.from(sig).toString('base64')},redirect:'error',signal:AbortSignal.timeout(40000)})
 if(!r.ok)throw Error('HTTP '+r.status)
 return r.text()
}
let ready=false
for(let j=0;j<500;j++){
 try{if(await call('/ready','')==='ready'){ready=true;break}}catch(e){if(j%25===0)console.log('Awaiting deployment',e.message.slice(0,25))}
 await wait(5000)
}
assert(ready)
let next=0,done=0
async function run(){
 while(next<packets.length){
 const b=packets[next++],expected=JSON.parse(b)
 for(let i=0;;i++){
 try{
  assert(await call('/seed',b)==='saved')
  const rows=JSON.parse(await call('/check',JSON.stringify(expected.map(x=>x[0]))))
  const map=new Map(rows.map(r=>[r.k,r.body]))
  assert(map.size===expected.length&&expected.every(([k,v])=>map.get(k)===v))
  break
 }catch(e){if(i===5)throw Error('Unable to verify packet');await wait(800*2**i)}
 }
 if(++done%100===0||done===1||done===packets.length)console.log('Verified',done,packets.length)
 }
}
await Promise.all(Array.from({length:8},run))
