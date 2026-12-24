import {trial,compact,chunkTrial} from './archive-trial.mjs'
import {OAuthProvider} from '@cloudflare/workers-oauth-provider'
import demo from '../cloud-synthetic/worker.mjs'
import {bench} from './ingest.mjs'
const origin='https://observatory-preflight.example.invalid'
const resource=origin+'/mcp'
const callback=u=>typeof u==='string'&&/^https:\/\/chatgpt\.com\/(connector_platform_oauth_redirect|connector\/oauth\/[a-zA-Z0-9_-]+)$/.test(u)
const deny=(status=403)=>new Response(null,{status})
const headers={'cache-control':'no-store','referrer-policy':'same-origin','content-security-policy':"default-src 'none'; frame-ancestors 'none'; form-action 'self' https://chatgpt.com/connector_platform_oauth_redirect https://chatgpt.com/connector/oauth/; base-uri 'none'",'content-type':'text/html;charset=utf-8'}
const provider=new OAuthProvider({
 apiRoute:'/mcp',authorizeEndpoint:'/authorize',tokenEndpoint:'/token',clientRegistrationEndpoint:'/register',
 scopesSupported:['synthetic','offline_access'],requiredScopes:['synthetic'],accessTokenTTL:900,refreshTokenTTL:86400,
 resourceMetadata:{resource,authorization_servers:[origin]},
 clientRegistrationCallback({clientMetadata:m}){
  if(!Array.isArray(m.redirect_uris)||!m.redirect_uris.length||!m.redirect_uris.every(callback))return {code:'invalid_redirect_uri',description:'ChatGPT callbacks only'}
 },
 apiHandler:{async fetch(req,env,ctx){
  if(ctx.props.owner!=='dashboard-approved'||new URL(req.url).pathname!=='/mcp')return deny()
  const h=new Headers(req.headers);h.delete('authorization')
  return demo.fetch(new Request('https://observatory-synthetic-bench.example.invalid/mcp',{method:req.method,headers:h,body:req.body}),env)
 }},
 defaultHandler:{async fetch(req,env){
  const u=new URL(req.url)
  if(u.pathname!=='/authorize'||!['GET','POST'].includes(req.method))return deny(404)
  const helper=env.OAUTH_PROVIDER
  const auth=await helper.parseAuthRequest(new Request(req.url))
  if(!callback(auth.redirectUri)||auth.responseType!=='code'||auth.codeChallengeMethod!=='S256'||!auth.codeChallenge||!auth.scope.includes('synthetic')||auth.scope.some(s=>!['offline_access','synthetic'].includes(s))||auth.resource!==resource)return deny()
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(req.url))),b=>b.toString(16).padStart(2,'0')).join('')
  if(req.method==='GET')return new Response('<h1>Connect ChatGPT to synthetic data</h1><p>Only approve a request you started. This grants access to generated readings and two fixed workout writes for up to one day. No Garmin data.</p><p>Ask the owner to approve this request in the test D1 database.</p><code>'+digest+'</code><form method="post"><button>Allow synthetic access</button></form>',{headers})
  if(req.headers.get('Origin')!==origin)return deny()
  const permit=await env.SYNTHETIC_DB.prepare('DELETE FROM owner_approval WHERE digest=? AND expires>unixepoch() RETURNING digest').bind(digest).first()
  if(!permit)return deny()
  const {redirectTo}=await helper.completeAuthorization({request:auth,userId:'dashboard-owner',scope:auth.scope,metadata:{type:'synthetic'},props:{owner:'dashboard-approved'},revokeExistingGrants:false})
  return new Response(null,{status:302,headers:{...headers,location:redirectTo}})
 }}
})
export default {async fetch(req,env,ctx){
 const url=new URL(req.url)
 if(url.origin!==origin)return deny(404)
 if(req.method==='GET'&&['/bench/json','/bench/fit','/bench/archive','/bench/compact','/bench/chunk'].includes(url.pathname)){
  const kind=url.pathname.split('/').pop()
  const allowed=await env.SYNTHETIC_DB.prepare('UPDATE bench_budget SET remaining=remaining-1 WHERE kind=? AND remaining>0 RETURNING remaining').bind(kind).first()
  if(!allowed)return deny(429)
  return Response.json({synthetic:true,...allowed,...(kind==='chunk'?await chunkTrial(env.SYNTHETIC_DB,allowed.remaining):kind==='compact'?await compact(env.SYNTHETIC_DB,allowed.remaining):kind==='archive'?await trial(env.SYNTHETIC_DB,allowed.remaining):bench(kind))},{headers:{'cache-control':'no-store'}})
 }
 return provider.fetch(req,env,ctx)
}}
