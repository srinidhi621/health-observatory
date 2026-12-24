import fs from 'node:fs'
import {createHash,randomBytes,scryptSync,createCipheriv,createDecipheriv} from 'node:crypto'
import {spawn,execFileSync} from 'node:child_process'
import {pipeline} from 'node:stream/promises'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
process.umask(0o077)
const root=fileURLToPath(new URL('../personal-data/',import.meta.url)), stage=root+'state/cloud-migration/'
fs.mkdirSync(stage,{recursive:true,mode:0o700})
const magic=Buffer.from('HOBS1\0'),db='db/observatory.sqlite'
const derive=salt=>scryptSync(fs.readFileSync(root+'state/local-recovery-passphrase','utf8').trim(),salt,32,{N:131072,r:8,p:1,maxmem:256*1024**2})
const hash=async path=>{const h=createHash('sha256');for await(const b of fs.createReadStream(path))h.update(b);return h.digest('hex')}
const inventory=()=>{
 for(const suffix of ['-wal','-journal'])assert(!fs.existsSync(root+db+suffix))
 const files=[db,...fs.readdirSync(root+'raw').sort().map(n=>'raw/'+n)]
 if(fs.existsSync(root+'state/exercises.json'))files.push('state/exercises.json')
 for(const f of files)assert((f===db||f==='state/exercises.json'||/^raw\/[a-f0-9]{64}$/.test(f))&&fs.lstatSync(root+f).isFile())
 return files
}
const files=inventory(), initial=await hash(root+db)
if(process.argv[2]==='pack'){
 const salt=randomBytes(16),iv=randomBytes(12)
 const enc=createCipheriv('aes-256-gcm',derive(salt),iv)
 enc.setAAD(magic)
 const out=fs.createWriteStream(stage+'source.hobs',{flags:'wx'})
 out.write(Buffer.concat([magic,salt,iv]))
 const z=spawn('/usr/bin/zip',['-q','-X','-6','-','-@'],{cwd:root,stdio:['pipe','pipe','ignore']})
 const finished=new Promise(resolve=>z.once('close',resolve))
 z.stdin.end(files.join('\n')+'\n')
 await pipeline(z.stdout,enc,out)
 assert.equal(await finished,0)
 fs.appendFileSync(stage+'source.hobs',enc.getAuthTag())
 assert(initial===await hash(root+db))
 assert(files.join()===inventory().join())
 console.log('Encrypted bytes',fs.statSync(stage+'source.hobs').size,'files',files.length)
}else if(['restore','rehearse'].includes(process.argv[2])){
 const remote=process.argv[2]==='restore'
 const archive=stage+(remote?'returned':'source')+'.hobs'
 const dir=fs.mkdtempSync(stage+(remote?'restored-':'rehearsal-'))
 const zip=dir+'/bundle.zip',fd=fs.openSync(archive,'r'),size=fs.fstatSync(fd).size
 const head=Buffer.alloc(34),tag=Buffer.alloc(16)
 fs.readSync(fd,head,0,34,0);fs.readSync(fd,tag,0,16,size-16);fs.closeSync(fd)
 assert(head.subarray(0,6).equals(magic))
 const dec=createDecipheriv('aes-256-gcm',derive(head.subarray(6,22)),head.subarray(22))
 dec.setAuthTag(tag);dec.setAAD(magic)
 try{
  await pipeline(fs.createReadStream(archive,{start:34,end:size-17}),dec,fs.createWriteStream(zip,{flags:'wx'}))
  const names=execFileSync('/usr/bin/unzip',['-Z1',zip],{encoding:'utf8'}).trim().split('\n')
  assert(files.join()===names.join())
  execFileSync('/usr/bin/unzip',['-qq','-n',zip,'-d',dir])
 }finally{fs.rmSync(zip,{force:true})}
 for(const f of files){
  const h=await hash(dir+'/'+f)
  assert(h===await hash(root+f))
  if(f.startsWith('raw/'))assert(h===f.slice(4))
 }
 assert(files.join()===inventory().join()&&initial===await hash(root+db))
 const sql="pragma integrity_check;select count(*) from pragma_foreign_key_check;select (select count(*) from observations),(select count(*) from provenance),(select count(*) from records),(select count(*) from revisions);"
 const stats=execFileSync('/usr/bin/sqlite3',['file:'+dir+'/'+db+'?immutable=1&mode=ro',sql],{encoding:'utf8'})
 assert(stats.startsWith('ok\n0\n'))
 console.log({remote,files:files.length,stats,dir:dir.split('/').pop()})
 if(!remote)fs.rmSync(dir,{recursive:true})
}else throw Error('Use pack, rehearse or restore')
