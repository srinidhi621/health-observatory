// Verify indexed per-day, per-metric chunks. Never write the source database.
import {DatabaseSync} from 'node:sqlite'
import {existsSync,statSync} from 'node:fs'
import {gzipSync,gunzipSync} from 'node:zlib'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
const file=fileURLToPath(new URL('../personal-data/db/observatory.sqlite',import.meta.url))
const quiet=()=>{assert(!existsSync(file+'-wal')&&!existsSync(file+'-journal'));return statSync(file).mtimeMs}
const start=quiet()
const src=new DatabaseSync('file:'+file+'?immutable=1&mode=ro',{readOnly:true})
src.exec('PRAGMA temp_store=MEMORY')
const target=new DatabaseSync(':memory:')
target.exec('CREATE TABLE history(day TEXT,kind TEXT,metric TEXT,part INTEGER,data BLOB,PRIMARY KEY(day,kind,metric,part)) WITHOUT ROWID')
const add=target.prepare('INSERT INTO history VALUES(?,?,?,?,?)')
const get=target.prepare('SELECT data FROM history WHERE day=? AND kind=? AND metric=? AND part=?')
let key,rows=[],part=0,count=0,largest=0,pages=0
function flush(){
 if(!rows.length)return
 const data=gzipSync(JSON.stringify(rows),{level:3})
 assert(data.length<1900000)
 const params=[...key,part++]
 add.run(...params,data)
 const copy=JSON.parse(gunzipSync(get.get(...params).data))
 assert.deepEqual(copy,rows)
 largest=Math.max(largest,data.length);count+=rows.length;pages++;rows=[]
}
const stmt=src.prepare("SELECT date(at,'+330 minutes') local_day,* FROM observations ORDER BY local_day,kind,metric,id")
stmt.setReturnArrays(true)
for(const row of stmt.iterate()){
 const next=[row[0],row[2],row[3]]
 assert(next.every(x=>typeof x==='string'))
 if(!key||next.some((x,i)=>key[i]!==x)){flush();key=next;part=0}
 rows.push(row)
 if(rows.length===256)flush()
}
flush()
assert.equal(count,src.prepare('SELECT count(*) n FROM observations').get().n)
assert.equal(quiet(),start)
const bytes=target.prepare('SELECT page_count*page_size bytes FROM pragma_page_count,pragma_page_size').get().bytes
console.log({count,pages,largest,bytes})
src.close();target.close()
