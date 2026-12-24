import {webcrypto as c,createHash} from 'node:crypto'
import fs from 'node:fs'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
process.umask(0o077)
const stage=fileURLToPath(new URL('../personal-data/state/cloud-migration/',import.meta.url))
const keys=await c.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},false,['sign','verify'])
console.log('Public verification key',Buffer.from(await c.subtle.exportKey('spki',keys.publicKey)).toString('base64'))
const base='https://observatory-vault.example.invalid'
const wait=ms=>new Promise(r=>setTimeout(r,ms))
const hash=x=>createHash('sha256').update(x).digest('hex')
const bytes=fs.readFileSync(stage+'source.hobs')
assert(bytes.subarray(0,6).equals(Buffer.from('HOBS1\0')))
const step=120*1024, count=Math.ceil(bytes.length/step)
console.log('Parts',count)
async function request(method,index,payload){
 const raw=payload?.toString('base64')
 const digest=hash(raw||''),ts=String(Date.now()),path='/v1/'+index
 const mac=await c.subtle.sign({name:'ECDSA',hash:'SHA-256'},keys.privateKey,Buffer.from([method,path,ts,digest].join('|')))
 const r=await fetch(base+path,{method,body:raw,headers:{'x-time':ts,'x-proof':Buffer.from(mac).toString('base64'),'x-digest':digest,'cache-control':'no-cache'},redirect:'error',signal:AbortSignal.timeout(45000)})
 if(!r.ok)throw Error('HTTP '+r.status)
 const text=await r.text()
 if(method==='PUT')assert(text===digest)
 return text
}
let ready=false
for(let i=0;i<360;i++){
 try{if(await request('GET','ready')==='vault-1'){ready=true;break}}catch(e){if(i%12===0)console.log('Waiting for vault',e.message.slice(0,35))}
 await wait(5000)
}
assert(ready)
const archiveHash=hash(bytes)
async function run(method){
 let next=0,done=0,failed=0
 const dest=method==='GET'?Buffer.alloc(bytes.length):null
 async function job(){
  while(next<count){
   const i=next++,off=i*step,src=bytes.subarray(off,off+step)
   for(let tries=0;;tries++){
    try{
     const data=await request(method,i,dest?undefined:src)
     if(dest){
      const part=Buffer.from(data,'base64')
      assert(part.equals(src))
      part.copy(dest,off)
     }
     break
    }catch(e){
     if(tries>=6)throw e
     if(++failed<5)console.log('Retry',method,i,e.message.slice(0,35))
     await wait(600*2**tries+Math.random()*400)
    }
   }
   if(++done%200===0||done===1||done===count)console.log(method,done,count,'retries',failed)
  }
 }
 await Promise.all(Array.from({length:12},job))
 if(dest){assert(hash(dest)===archiveHash);fs.writeFileSync(stage+'returned.hobs',dest,{flag:'wx'})}
}
if(!process.argv.includes('--read-only'))await run('PUT')
await run('GET')
console.log('Cloud download matches source')
