import {Miniflare} from '../cloud-preflight/node_modules/miniflare/dist/src/index.js'
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
import {randomBytes,createHash} from 'node:crypto'
const base='https://observatory-daily.example.invalid',resource=base+'/mcp'
const mf=new Miniflare({host:'127.0.0.1',port:0,workers:[{name:'preflight',modules:true,scriptPath:'dist/worker.js',compatibilityDate:'2026-08-01',kvNamespaces:['OAUTH_KV'],d1Databases:['DB'],outboundService:()=>new Response(null,{status:403})}]})
try{
const db=await mf.getD1Database('DB')
for(const f of ['schema.sql'])for(const s of readFileSync(f,'utf8').split(';'))if(s.trim())await db.prepare(s).run()
const call=(path,opts)=>mf.dispatchFetch(base+path,{redirect:'manual',...opts})
const post=(body,token)=>({method:'POST',headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:JSON.stringify(body)})
assert.equal((await call('/mcp',post({}))).status,401)
assert.equal((await call('/mcp',post({},'bad'))).status,401)
const callback='https://chatgpt.com/connector_platform_oauth_redirect'
const reg=url=>call('/register',post({client_name:'Test',redirect_uris:[url],token_endpoint_auth_method:'none',grant_types:['authorization_code','refresh_token'],response_types:['code']}))
assert.equal((await reg('https://example.invalid/')).status,400)
const {client_id}=await (await reg(callback)).json()
assert(client_id)
const verifier=randomBytes(48).toString('base64url')
const params=new URLSearchParams({response_type:'code',client_id,redirect_uri:callback,scope:'observatory offline_access',state:'test',resource,code_challenge_method:'S256',code_challenge:createHash('sha256').update(verifier).digest('base64url')})
const path='/authorize?'+params
const page=await call(path)
assert.equal(page.status,200)
const digest=(await page.text()).match(/<code>([a-f0-9]{64})<\/code>/)[1]
const approve=(origin=base)=>call(path,{method:'POST',headers:{origin}})
assert.equal((await approve()).status,403)
await db.prepare('INSERT INTO owner_approval(digest) VALUES(?)').bind(digest).run()
assert.equal((await approve('https://example.invalid')).status,403)
const approved=await approve()
assert.equal(approved.status,302)
assert.equal((await approve()).status,403)
const code=new URL(approved.headers.get('location')).searchParams.get('code')
const token=args=>call('/token',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({client_id,resource,...args}).toString()})
const exchange=()=>token({grant_type:'authorization_code',code,code_verifier:verifier,redirect_uri:callback})
const {access_token,refresh_token}=await (await exchange()).json()
assert(access_token&&refresh_token)
const rpc=async(t,name,args={})=>{
 const r=await call('/mcp',post({jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}},t))
 assert.equal(r.status,200)
 return JSON.parse((await r.json()).result.content[0].text)
}
assert.equal((await rpc(access_token,'test_read')).data.tests.length,0)
assert((await rpc(access_token,'test_write',{client:'dot'})).data.created)
const fresh=await (await token({grant_type:'refresh_token',refresh_token})).json()
assert(fresh.access_token)
assert.equal((await rpc(fresh.access_token,'test_read')).data.tests.length,1)
assert.equal((await rpc(fresh.access_token,'read_day',{day:'2030-01-01'})).data.historical.day,'2030-01-01')
assert.equal((await exchange()).status,400)
console.log('OAuth approval, isolation, token exchange, read/write, refresh and replay tests passed')
}finally{await mf.dispose()}
