const str={type:'string'},day=str,client={...str,enum:['chatgpt','dot']}
const tools=[
 ['read_day','Read one IST day (YYYY-MM-DD) of Garmin summaries, workouts, pending notes and source times.',{day}],
 ['read_history','Read a page of original historical observations. Get kind/metric and counts from read_day. Each page holds 256 observations.',{day,kind:str,metric:str,page:{type:'integer'}}],
 ['read_stream','Read one daily Garmin API stream from the nightly import.',{day,stream:str}],
 ['sync_status','Read the status of recent nightly syncs.',{}],
 ['save_workout_note','Save a new note for review only on explicit request. Reuse idempotency_key on retries. Never confirms or modifies a workout.',{day,client,text:str,idempotency_key:str}],
 ['test_write','Insert a fixed connectivity check, isolated from workout history. Retry safely.',{client}],
 ['test_read','Read connectivity test receipts only.',{}]
].map(([name,description,properties])=>({name,description,inputSchema:{type:'object',properties,required:Object.keys(properties),additionalProperties:false},annotations:{readOnlyHint:!['save_workout_note','test_write'].includes(name),destructiveHint:false,idempotentHint:true,openWorldHint:false}}))
async function execute(db,name,a){
 const tool=tools.find(t=>t.name===name)
 if(!tool||!a||Object.keys(a).length!==tool.inputSchema.required.length||!tool.inputSchema.required.every(k=>Object.hasOwn(a,k)&&(k==='page'?Number.isSafeInteger(a[k])&&a[k]>=0:typeof a[k]==='string'&&a[k].trim()&&a[k].length<=4000)))throw Error()
 if(a.day&&(!/^\d{4}-\d\d-\d\d$/.test(a.day)||new Date(a.day).toISOString().slice(0,10)!==a.day))throw Error()
 if(a.client&&!client.enum.includes(a.client))throw Error()
 const many=async(sql,...args)=>(await db.prepare(sql).bind(...args).all()).results
 const get=k=>db.prepare('SELECT body FROM history WHERE k=?').bind(k).first('body')
 if(name==='sync_status')return {runs:await many('SELECT * FROM runs ORDER BY started DESC LIMIT 20')}
 if(name==='test_read')return {tests:await many('SELECT id,source,received FROM notes WHERE test=1 ORDER BY source')}
 if(name==='save_workout_note'||name==='test_write'){
  const test=name==='test_write'
  if(!test&&!/^[A-Za-z0-9_-]{8,100}$/.test(a.idempotency_key))throw Error()
  const id=test?'check-'+a.client:'note-'+a.client+'-'+a.idempotency_key
  const body=test?'Connectivity check':a.text,d=test?'test':a.day
  const [write,read]=await db.batch([db.prepare('INSERT OR IGNORE INTO notes(id,day,source,body,test,received) VALUES(?,?,?,?,?,?)').bind(id,d,a.client,body,+test,new Date().toISOString()),db.prepare('SELECT * FROM notes WHERE id=?').bind(id)])
  const r=read.results[0]
  if(!r||r.day!==d||r.body!==body)throw Error()
  return {created:write.meta.changes===1,id,received:r.received,status:r.status,revision:r.revision,test}
 }
 if(name==='read_history'){
  if(![a.kind,a.metric].every(x=>/^[a-zA-Z0-9_-]{1,80}$/.test(x)))throw Error()
  const b=await get(['block',a.day,a.kind,a.metric,a.page].join('/'))
  if(!b)return []
  const raw=Uint8Array.from(atob(b),c=>c.charCodeAt(0))
  const rows=await new Response(new Response(raw).body.pipeThrough(new DecompressionStream('gzip'))).json()
  return rows.map(({at,until,kind,metric,value,unit,activity})=>({at,until,kind,metric,value,unit,activity}))
 }
 if(name==='read_stream'){
  const row=await db.prepare('SELECT body,updated FROM feed WHERE day=? AND stream=?').bind(a.day,a.stream).first()
  return row?{updated:row.updated,data:JSON.parse(row.body)}:{missing:true}
 }
 if(name!=='read_day')throw Error()
 return readDay(db,a.day)
}

async function readDay(db,day){
 // One D1 round trip. Leave large raw streams in D1 until a caller asks for one.
 const [history,feed,notes]=await db.batch([
  db.prepare('SELECT k,body FROM history WHERE k IN (?,?)').bind('day/'+day,'index/'+day),
  db.prepare(`SELECT stream,updated,
      CASE WHEN stream IN ('daily','sleep','activities') THEN body END body
      FROM feed WHERE day=?`).bind(day),
  db.prepare('SELECT id,source,body,revision,status FROM notes WHERE day=? AND test=0').bind(day)
 ])
 const records=new Map(history.results.map(row=>[row.k,JSON.parse(row.body)]))
 const recent={}
 for(const row of feed.results){
  if(!row.body)continue
  const src=JSON.parse(row.body)
  if(row.stream==='daily')recent.daily=Object.fromEntries(Object.entries(src).filter(([k,v])=>typeof v==='number'))
  if(row.stream==='sleep'){const d=src.dailySleepDTO||src;recent.sleep={seconds:d.sleepTimeSeconds,score:d.sleepScores?.overall?.value,deep:d.deepSleepSeconds,rem:d.remSleepSeconds,light:d.lightSleepSeconds}}
  if(row.stream==='activities'&&Array.isArray(src))recent.activities=src.map(x=>({id:x.activityId,startGMT:x.startTimeGMT,name:x.activityType?.typeKey||x.activityName,duration:x.duration}))
 }
 return {
  historical:records.get('day/'+day)??{day},
  index:records.get('index/'+day)??[],
  recent,
  streams:feed.results.map(({stream,updated})=>({stream,updated})),
  pending:notes.results
 }
}
export async function mcp(req,env){
 if(req.method!=='POST')return new Response(null,{status:405})
 if(req.headers.has('origin')||!req.headers.get('content-type')?.startsWith('application/json'))return new Response(null,{status:403})
 const r=await req.json().catch(()=>null)
 const error=(code,message)=>Response.json({jsonrpc:'2.0',id:r?.id??null,error:{code,message}})
 if(r?.jsonrpc!=='2.0')return error(-32600,'Invalid request')
 const reply=result=>Response.json({jsonrpc:'2.0',id:r?.id??null,result},{headers:{'cache-control':'private,no-store'}})
 if(r?.method==='initialize')return reply({protocolVersion:['2025-03-26','2025-06-18','2025-11-25'].includes(r.params?.protocolVersion)?r.params.protocolVersion:'2025-06-18',capabilities:{tools:{}},serverInfo:{name:'observatory-daily',version:'1.0.0'}})
 if(r?.method==='notifications/initialized')return new Response(null,{status:202})
 if(r?.method==='ping')return reply({})
 if(r?.method==='tools/list')return reply({tools})
 try{
  if(r?.method!=='tools/call')return error(-32601,'Unknown method')
  const data=await execute(env.DB,r.params.name,r.params.arguments||{})
  return reply({content:[{type:'text',text:JSON.stringify({source:'observatory-daily',synthetic:false,data})}]})
 }catch{return reply({isError:true,content:[{type:'text',text:'Invalid request, conflicting note ID or unavailable data.'}]})}
}
