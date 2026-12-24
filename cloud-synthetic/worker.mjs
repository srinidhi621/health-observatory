// Synthetic demo only. No free-form input, personal data or Garmin access.
const fixtures = {chatgpt:['Cable row',2,8],dot:['Dumbbell press',3,6]}
const tools = ['read_fixture','save_fixture'].map(name=>({
  name, description:name==='read_fixture'?'Read synthetic sleep, sample count and test notes.':'Insert the selected fixed synthetic exercise once.',
  annotations:{readOnlyHint:name==='read_fixture',destructiveHint:false,idempotentHint:true,openWorldHint:false},
  inputSchema:{type:'object',properties:name==='read_fixture'?{}:{client:{type:'string',enum:Object.keys(fixtures)}},
    required:name==='read_fixture'?[]:['client'],additionalProperties:false}
}))
export default {async fetch(req, env){
  const url=new URL(req.url)
  if(url.pathname!='/mcp'||url.hostname!=='observatory-synthetic-bench.example.invalid') return new Response(null,{status:404})
  if(req.method!=='POST') return new Response(null,{status:405})
  if(req.headers.has('origin')||!req.headers.get('content-type')?.startsWith('application/json')) return new Response(null,{status:403})
  if(Number(req.headers.get('content-length'))>8192) return new Response(null,{status:413})
  const rpc=await req.json().catch(()=>null)
  const id=rpc?.id??null
  const reply=result=>Response.json({jsonrpc:'2.0',id,result})
  const error=(code,message)=>Response.json({jsonrpc:'2.0',id,error:{code,message}})
  if(rpc?.jsonrpc!=='2.0') return error(-32600,'Invalid request')
  const {method,params:p}=rpc
  if(method==='initialize') return reply({protocolVersion:['2025-03-26','2025-06-18','2025-11-25'].includes(p?.protocolVersion)?p.protocolVersion:'2025-06-18',capabilities:{tools:{}},serverInfo:{name:'observatory-cloud-synthetic',version:'1.0.0'}})
  if(method==='notifications/initialized') return new Response(null,{status:202})
  if(method==='ping') return reply({})
  if(method==='tools/list') return reply({tools})
  if(method!=='tools/call') return error(-32601,'Unknown method')
  const args=p?.arguments??{}
  const data=value=>reply({content:[{type:'text',text:JSON.stringify({synthetic:true,source:'cloud-fixture-v1',...value})}]})
  const db=env.SYNTHETIC_DB
  try{
    if(p?.name==='read_fixture'&&Object.keys(args).length===0){
      const [day,notes]=await db.batch([
        db.prepare("SELECT kind,n,json_extract(payload,'$[0][2]') AS first_value FROM blocks WHERE day='2030-01-02' AND kind IN ('sample','sleep')"),
        db.prepare('SELECT * FROM notes ORDER BY client')])
      return data({day:'2030-01-02',metrics:day.results,notes:notes.results})
    }
    if(p?.name==='save_fixture'&&Object.keys(args).length===1&&typeof args.client==='string'&&Object.hasOwn(fixtures,args.client)){
      const c=args.client
      const [insert,note]=await db.batch([
        db.prepare('INSERT INTO notes(client,exercise,sets,reps) VALUES(?,?,?,?) ON CONFLICT(client) DO NOTHING').bind(c,...fixtures[c]),
        db.prepare('SELECT * FROM notes WHERE client=?').bind(c)])
      return data({created:insert.meta.changes===1,note:note.results[0]})
    }
    return error(-32602,'Only fixed synthetic fixtures are allowed')
  }catch{return error(-32603,'Synthetic database unavailable')}
}}
