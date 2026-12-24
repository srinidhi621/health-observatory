// Local preflight only. All staging and restoration happens in memory.
import {DatabaseSync} from 'node:sqlite'
import fs from 'node:fs'
import {createHash} from 'node:crypto'
import {gzipSync,gunzipSync} from 'node:zlib'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
const root=fileURLToPath(new URL('../personal-data/',import.meta.url))
const file=root+'db/observatory.sqlite'
const stable=()=>{for(const suffix of ['-wal','-journal'])assert(!fs.existsSync(file+suffix),'Requires a quiet checkpointed database')}
stable()
const source=new DatabaseSync('file:'+file+'?immutable=1&mode=ro',{readOnly:true})
const one=sql=>Object.values(source.prepare(sql).get())[0]
assert.equal(one('pragma integrity_check'),'ok')
assert.equal(one('select count(*) from pragma_foreign_key_check'),0)
const refs=new Set(source.prepare('select distinct blob from provenance').all().map(r=>r.blob))
const tableCounts=Object.fromEntries(['observations','provenance','records','revisions','issues','files'].map(t=>[t,one('select count(*) from '+t)]))
const db=new DatabaseSync(':memory:')
db.exec('CREATE TABLE archive(path TEXT, part INTEGER, digest TEXT, bytes BLOB, PRIMARY KEY(path, part)) WITHOUT ROWID')
const insert=db.prepare('insert into archive values (?,?,?,?)')
const read=db.prepare('select bytes,digest from archive where path=? order by part')
const hash=b=>createHash('sha256').update(b).digest('hex')
let total=0,parts=0,largest=0,rawFiles=0
function copy(path){
 const f=root+path
 assert(fs.lstatSync(f).isFile())
 const fd=fs.openSync(f,'r')
 const buf=Buffer.alloc(1024*1024)
 const before=createHash('sha256')
 let part=0,n
 while((n=fs.readSync(fd,buf,0,buf.length,null))){
  const src=buf.subarray(0,n)
  before.update(src)
  const compressed=gzipSync(src,{level:4})
  insert.run(path,part++,hash(src),compressed)
  total+=n;parts++;largest=Math.max(largest,compressed.length)
 }
 fs.closeSync(fd)
 const after=createHash('sha256')
 for(const r of read.iterate(path)){
  const bytes=gunzipSync(r.bytes)
  assert(hash(bytes)===r.digest)
  after.update(bytes)
 }
 const expected=before.digest('hex')
 assert(expected===after.digest('hex'))
 if(path.startsWith('raw/')){
  assert(expected===path.slice(4),'Raw content digest mismatch')
  refs.delete(expected);rawFiles++
 }
}
const names=fs.readdirSync(root+'raw').sort()
const modified=fs.statSync(file).mtimeMs
copy('db/observatory.sqlite')
for(const name of names)copy('raw/'+name)
stable()
assert.equal(fs.statSync(file).mtimeMs,modified)
assert(names.join()===fs.readdirSync(root+'raw').sort().join())
const archiveBytes=db.prepare('select page_size*page_count as n from pragma_page_size,pragma_page_count').get().n
console.log({tableCounts,rawFiles,unresolvedReferences:refs.size,total,parts,largest,archiveBytes})
assert.equal(refs.size,0)
assert(largest<1900000&&archiveBytes<500000000)
db.close();source.close()
