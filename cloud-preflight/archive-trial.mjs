import {zip} from './dist/fixtures.mjs'
import {bench} from './ingest.mjs'
export async function trial(db,slot){
 const b=Uint8Array.fromBase64?Uint8Array.fromBase64(zip):Uint8Array.from(atob(zip),x=>x.charCodeAt(0))
 const h=await crypto.subtle.digest('SHA-256',b)
 const q=await db.prepare('INSERT INTO archive_trial(slot,payload,digest) VALUES(?,?,?) RETURNING length(payload) AS size').bind(slot,b.buffer,h).first()
 return {...bench('json'),size:q.size}
}
export async function compact(db,slot){
 const binary=atob(zip),b=new Uint8Array(binary.length)
 for(let j=0;j<b.length;j++)b[j]=binary.charCodeAt(j)
 const h=await crypto.subtle.digest('SHA-256',b)
 let str=''
 for(let j=0;j<b.length;j+=4096)str+=String.fromCharCode(...b.subarray(j,j+4096))
 const encoded=btoa(str)
 const digest=Array.from(new Uint8Array(h),x=>x.toString(16).padStart(2,'0')).join('')
 const q=await db.prepare('INSERT INTO compact_trial(slot,encoded,digest) VALUES(?,?,?) RETURNING length(encoded) AS size').bind(slot,encoded,digest).first()
 return {size:q.size,verified:encoded===zip}
}
export async function chunkTrial(db,slot){
 const part=slot%4
 const chunk=zip.slice(part*20480,(part+1)*20480)
 const binary=atob(chunk)
 const bytes=new Uint8Array(binary.length)
 for(let j=0;j<bytes.length;j++)bytes[j]=binary.charCodeAt(j)
 const h=await crypto.subtle.digest('SHA-256',bytes)
 const encoded=btoa(binary)
 const q=await db.prepare('INSERT INTO chunk_trial(slot,part,encoded) VALUES(?,?,?) RETURNING length(encoded) AS size').bind(slot,part,encoded).first()
 return {part,size:q.size,verified:encoded===chunk&&h.byteLength===32}
}
