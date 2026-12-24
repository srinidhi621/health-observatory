import {DatabaseSync} from 'node:sqlite'
import {gzipSync} from 'node:zlib'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import assert from 'node:assert/strict'
import fs from 'node:fs'
const folder=fileURLToPath(new URL('../personal-data/state/cloud-migration/',import.meta.url))
export function prepare(){
 const dirs=fs.readdirSync(folder).filter(n=>n.startsWith('restored-')&&fs.existsSync(folder+n+'/verified'))
 assert.equal(dirs.length,1)
 const db=new DatabaseSync('file:'+folder+dirs[0]+'/db/observatory.sqlite?immutable=1&mode=ro',{readOnly:true})
 db.exec('PRAGMA temp_store=MEMORY')
 const entries=new Map(), days=new Map(),index=new Map()
 const info=day=>{if(!days.has(day))days.set(day,{day,daily:{},activities:[],notes:[],sessions:[]});return days.get(day)}
 const date="date(at,'+330 minutes')"
 for(const item of db.prepare("SELECT coalesce(json_extract(extra,'$.calendar_date'),"+date+") day,kind,metric,at,until,value,unit,activity FROM observations WHERE kind IN ('daily','activity') ORDER BY at,ingested").iterate()){
  const o=info(item.day)
  if(item.kind==='daily')o.daily[item.metric]={value:item.value,unit:item.unit}
  else o.activities.push({name:item.metric,start:item.at,end:item.until,activity:item.activity})
 }
 const records=db.prepare("SELECT id,kind,session,revision,payload,"+date+" day FROM records").all()
 const items=new Map()
 for(const r of records){
  if(!['exercise','set','bookends'].includes(r.kind))continue
  if(!items.has(r.session))items.set(r.session,[])
  items.get(r.session).push({id:r.id,kind:r.kind,...JSON.parse(r.payload)})
 }
 for(const r of records){
  if(r.kind==='workout_note'){
   const note=JSON.parse(r.payload)
   info(note.day||r.day).notes.push({id:r.id,revision:r.revision,...note})
  }
  if(r.kind==='session')info(r.day).sessions.push({id:r.id,...JSON.parse(r.payload),items:items.get(r.id)||[]})
 }
 for(const [d,o] of days)entries.set('day/'+d,JSON.stringify(o))
 let chunk=[],group='',part=0,count=0
 const flush=()=>{
  if(!chunk.length)return
  const k='block/'+group+'/'+part++
  entries.set(k,gzipSync(JSON.stringify(chunk)).toString('base64'))
  const day=group.slice(0,10),metric=group.slice(11)
  if(!index.has(day))index.set(day,new Map())
  const counts=index.get(day)
  counts.set(metric,(counts.get(metric)||0)+chunk.length)
  count+=chunk.length;chunk=[]
 }
 for(const row of db.prepare("SELECT "+date+" d,* FROM observations ORDER BY d,kind,metric,at,id").iterate()){
  const next=[row.d,row.kind,row.metric].join('/')
  if(next!==group){flush();group=next;part=0}
  chunk.push(row);if(chunk.length===256)flush()
 }
 flush()
 assert.equal(count,db.prepare('SELECT count(*) n FROM observations').get().n)
 // Include days that have only samples, so read_day can locate their history pages.
 for(const d of new Set([...days.keys(),...index.keys()])){
  entries.set('index/'+d,JSON.stringify(Array.from(index.get(d)||[])))
 }
 db.close()
 const packets=[]
 let list=[],size=0
 for(const [k,body] of entries){
  const row=[k,body,createHash('sha256').update(body).digest('hex')]
  const bytes=Buffer.byteLength(JSON.stringify(row))
  assert(bytes<200000)
  if(size+bytes>105000||list.length>=30){packets.push(JSON.stringify(list));list=[];size=0}
  size+=bytes;list.push(row)
 }
 if(list.length)packets.push(JSON.stringify(list))
 console.log({count,records:records.length,days:days.size,entries:entries.size,packets:packets.length})
 return packets
}
