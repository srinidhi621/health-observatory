import {pub} from './dist/key.mjs'
const decode=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0))
const enc=new TextEncoder()
export async function admin(req,db){
 const fail=()=>new Response(null,{status:403})
 const p=new URL(req.url).pathname,t=req.headers.get('x-time'),proof=req.headers.get('x-proof')
 if(!proof||!t||!Number.isFinite(+t)||Math.abs(Date.now()-Number(t))>90000||req.method!=='POST'||req.headers.has('origin')||!['/seed','/check','/ready'].includes(p)||!(+req.headers.get('content-length')<=240000))return fail()
 try{
 const k=await crypto.subtle.importKey('spki',decode(pub),{name:'ECDSA',namedCurve:'P-256'},false,['verify'])
 const b=await req.text()
 if(!await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},k,decode(proof),enc.encode(p+'|'+t+'|'+b)))return fail()
 if(await db.prepare("SELECT 1 FROM config WHERE k='sealed'").first())return fail()
 if(p==='/ready')return new Response('ready')
 const entries=JSON.parse(b)
 if(p==='/seed'){
 await db.batch(entries.map(([key,body,hash])=>db.prepare('INSERT OR IGNORE INTO history(k,body,digest) VALUES(?,?,?)').bind(key,body,hash)))
 return new Response('saved')
 }
 const result=await db.prepare('SELECT k,body FROM history WHERE k IN ('+entries.map(()=>'?').join(',')+')').bind(...entries).all()
 return Response.json(result.results,{headers:{'cache-control':'no-store'}})
 }catch{return fail()}
}
