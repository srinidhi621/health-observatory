import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
import worker from './worker.mjs'
const sql=name=>readFileSync(new URL(name+'.sql',import.meta.url),'utf8')
const db=new DatabaseSync(':memory:')
db.exec(sql('schema'))
const start=performance.now()
const seed=db.prepare(sql('seed'))
for(let i=0;i<222;i+=6)seed.run({'?1':i,'?2':i+6})
const counts=db.prepare('SELECT kind,sum(json_array_length(payload)) n FROM blocks GROUP BY kind').all()
assert.deepEqual(Object.fromEntries(counts.map(r=>[r.kind,r.n])),{sample:814181,activity:127,daily:4647,marker:49002,sleep:222,stage:3466})
console.log({counts,seedMs:performance.now()-start,...db.prepare('SELECT count(*) blocks,sum(n) observations,max(length(payload)) maxBytes FROM blocks').get()})
assert.equal(seed.run({'?1':0,'?2':1}).changes,0)
const env={SYNTHETIC_DB:{
  prepare:sql=>({sql,bind(...args){return {sql,args}}}),
  batch:queries=>queries.map(({sql,args=[]})=>{
    const s=db.prepare(sql)
    return sql.startsWith('SELECT')?{results:s.all(...args)}:{meta:s.run(...args)}
  })
}}
async function call(name,args={}){
 const request=new Request('https://observatory-synthetic-bench.example.invalid/mcp',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}})})
 const x=await (await worker.fetch(request,env)).json()
 if(x.error)return x.error
 const result=JSON.parse(x.result.content[0].text)
 assert.equal(result.synthetic,true)
 return result
}
assert.equal((await call('read_fixture')).notes.length,0)
assert.equal((await call('save_fixture',{client:'dot',text:'refuse'})).code,-32602)
for(const client of ['chatgpt','dot']){
 const saved=await call('save_fixture',{client})
 assert.equal(saved.created,true)
 const retry=await call('save_fixture',{client})
 assert.equal(retry.created,false)
 assert.deepEqual(saved.note,retry.note)
 assert.deepEqual((await call('read_fixture')).notes.find(n=>n.client===client),saved.note)
}
const result=await call('read_fixture')
assert.equal(result.notes.length,2)
assert.equal(result.metrics.find(m=>m.kind==='sleep').first_value,24031)
const times=[]
for(let i=0;i<200;i++){
 const t=performance.now()
 await call('read_fixture')
 times.push(performance.now()-t)
}
console.log(result,{localP95ms:times.sort((a,b)=>a-b)[189],bytes:db.prepare('SELECT page_count*page_size bytes FROM pragma_page_count,pragma_page_size').get().bytes})
db.exec(sql('poll'))
db.exec(sql('poll'))
assert.deepEqual({...db.prepare('SELECT count(*) slots,sum(json_array_length(samples)) samples FROM synthetic_polls').get()},{slots:48,samples:3668})
db.close()
console.log('Synthetic checks passed')
