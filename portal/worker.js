// The deployer injects PAGE and CONFIG (token fingerprints only).
const headers = {
  'Cache-Control':'private, no-store',
  'Referrer-Policy':'no-referrer',
  'X-Content-Type-Options':'nosniff',
  'Content-Security-Policy':"default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'"
}
const respond=(body,status=200,type='text/plain')=>new Response(body,{status,headers:{...headers,'Content-Type':type+'; charset=utf-8'}})
async function hash(text) {
  const result=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))
  return Array.from(new Uint8Array(result),x=>x.toString(16).padStart(2,'0')).join('')
}
export default {
  async fetch(request,env){
    try {
      const url=new URL(request.url), path=url.pathname, method=request.method
      if(url.origin!=='https://health.srinidhi.dev') return respond('Unknown host',403)
      if(path==='/' && method==='GET') return respond(PAGE,200,'text/html')
      if(!path.startsWith('/api/')) return respond('Missing',404)
      const token=request.headers.get('Authorization')||''
      if(!/^Bearer [a-f0-9]{64}$/.test(token)) return respond('Locked',401)
      const auth=await hash(token.slice(7)), mac=auth===CONFIG.publisher
      if(!mac && auth!==CONFIG.reader) return respond('Locked',401)
      const kv=env.SEALED, prefix=CONFIG.synthetic?'demo/':'live/'
      if(method==='GET' && path==='/api/progress'){
        const text=await kv.get(prefix+'progress')
        return text?respond(text):respond('Awaiting first sync',404)
      }
      if(mac && method==='GET' && path==='/api/inbox'){
        const p=prefix+'notes/',list=await kv.list({prefix:p,limit:50})
        const state=await kv.getWithMetadata(prefix+'progress')
        return respond(JSON.stringify({synthetic:CONFIG.synthetic,digest:state.metadata?.digest,
          events:list.keys.map(k=>k.name.slice(p.length))}),200,'application/json')
      }
      const note=/^\/api\/notes\/([a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})$/.exec(path)
      const key=prefix+(note?'notes/'+note[1]:'progress')
      if(mac && note && method==='GET'){
        const body=await kv.get(key)
        return body?respond(body):respond('Missing',404)
      }
      if(mac && note && method==='DELETE'){
        await kv.delete(key)
        return respond('Imported')
      }
      if(method==='PUT' && ((mac && path==='/api/progress') || (!mac && note))){
        const limit=note?48000:850000
        if(Number(request.headers.get('content-length'))>limit) return respond('Too large',413)
        const body=await request.text()
        if(body.length>limit||body.length<40||!/^[a-zA-Z0-9+/]+={0,2}$/.test(body))return respond('Invalid envelope',400)
        if(note){
          const prev=await kv.get(key)
          if(prev)return prev===body?respond('Queued'):respond('Conflict',409)
        }
        await kv.put(key,body,{metadata:{digest:await hash(body)}})
        return respond('Saved',201)
      }
      return respond('Not allowed',403)
    } catch {return respond('Service unavailable',503)}
  }
}
