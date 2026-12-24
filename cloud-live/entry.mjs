import {admin} from './admin.mjs'
import {mcp} from './mcp.mjs'
import {scheduled} from './sync.mjs'
import {OAuthProvider} from '@cloudflare/workers-oauth-provider'
const origin='https://observatory-daily.example.invalid'
const resource=origin+'/mcp'
const callback=u=>typeof u==='string'&&/^https:\/\/chatgpt\.com\/(connector_platform_oauth_redirect|connector\/oauth\/[a-zA-Z0-9_-]+)$/.test(u)
const deny=(status=403)=>new Response(null,{status})
const headers={'cache-control':'no-store','referrer-policy':'same-origin','content-security-policy':"default-src 'none'; frame-ancestors 'none'; form-action 'self' https://chatgpt.com/connector_platform_oauth_redirect https://chatgpt.com/connector/oauth/; base-uri 'none'",'content-type':'text/html;charset=utf-8'}
const provider=new OAuthProvider({
 apiRoute:'/mcp',authorizeEndpoint:'/authorize',tokenEndpoint:'/token',clientRegistrationEndpoint:'/register',
 scopesSupported:['observatory','offline_access'],requiredScopes:['observatory'],accessTokenTTL:900,refreshTokenTTL:2592000,
 resourceMetadata:{resource,authorization_servers:[origin]},
 clientRegistrationCallback({clientMetadata:m}){
  if(!Array.isArray(m.redirect_uris)||!m.redirect_uris.length||!m.redirect_uris.every(callback))return {code:'invalid_redirect_uri',description:'ChatGPT callbacks only'}
 },
 apiHandler:{async fetch(req,env,ctx){
  if(ctx.props.owner!=='dashboard-approved'||new URL(req.url).pathname!=='/mcp')return deny()
  return mcp(req,env)
 }},
 defaultHandler:{async fetch(req,env){
  const u=new URL(req.url)
  if(u.pathname!=='/authorize'||!['GET','POST'].includes(req.method))return deny(404)
  const helper=env.OAUTH_PROVIDER
  const auth=await helper.parseAuthRequest(new Request(req.url))
  if(!callback(auth.redirectUri)||auth.responseType!=='code'||auth.codeChallengeMethod!=='S256'||!auth.codeChallenge||!auth.scope.includes('observatory')||auth.scope.some(s=>!['offline_access','observatory'].includes(s))||auth.resource!==resource)return deny()
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(req.url))),b=>b.toString(16).padStart(2,'0')).join('')
  if(req.method==='GET')return new Response('<h1>Connect to Health Observatory Daily</h1><p>Only approve a request you started. This grants access to private Garmin summaries, measurements, exercise history and pending workout notes for up to 30 days. ChatGPT and Dot can add notes for review.</p><p>Ask the owner to approve this request in the private D1 database.</p><code>'+digest+'</code><form method="post"><button>Allow Health Observatory access</button></form>',{headers})
  if(req.headers.get('Origin')!==origin)return deny()
  const permit=await env.DB.prepare('DELETE FROM owner_approval WHERE digest=? AND expires>unixepoch() RETURNING digest').bind(digest).first()
  if(!permit)return deny()
  const {redirectTo}=await helper.completeAuthorization({request:auth,userId:'dashboard-owner',scope:auth.scope,metadata:{type:'observatory'},props:{owner:'dashboard-approved'},revokeExistingGrants:false})
  return new Response(null,{status:302,headers:{...headers,location:redirectTo}})
 }}
})
export default {scheduled,async fetch(req,env,ctx){
 const url=new URL(req.url)
 if(url.origin!==origin)return deny(404)
 if(['/ready','/seed','/check'].includes(url.pathname))return admin(req,env.DB)
 if(url.pathname==='/register'&&await env.DB.prepare("SELECT 1 FROM config WHERE k='locked'").first())return deny()
 return provider.fetch(req,env,ctx)
}}