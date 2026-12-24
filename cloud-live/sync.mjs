const host='https://personal.connectapi.garmin.com'
export const dayAt=ms=>new Date(ms+19800000).toISOString().slice(0,10)
const streams=d=>({
 daily:'/usersummary-service/usersummary/daily?calendarDate='+d,
 sleep:'/sleep-service/sleep/dailySleep?date='+d,
 activities:'/activitylist-service/activities/search/activities?startDate='+d+'&endDate='+d+'&start=0&limit=100',
 hr:'/wellness-service/wellness/dailyHeartRate?date='+d,
 hrv:'/hrv-service/hrv/'+d,
 body_battery:'/wellness-service/wellness/bodyBattery/reports/daily?startDate='+d+'&endDate='+d,
 spo2:'/wellness-service/wellness/daily/spo2acclimation/'+d,
 fitness_age:'/fitnessage-service/fitnessage/v2/'+d,
 vo2:'/metrics-service/metrics/maxmet/daily/'+d+'/'+d,
 weight:'/weight-service/weight/all/'+d+'/'+d
})
const encode=new TextEncoder()
const b64=b=>btoa(String.fromCharCode(...new Uint8Array(b)))
const bytes=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0))
async function authorize(env,day){
 const db=env.DB,secret=env.GARMIN_API_KEY.trim()
 const key=await crypto.subtle.importKey('raw',await crypto.subtle.digest('SHA-256',encode.encode('garmin-cache:'+secret)),{name:'AES-GCM'},false,['encrypt','decrypt'])
 const cached=await db.prepare("SELECT v FROM config WHERE k='token'").first('v')
 if(cached){
  const c=JSON.parse(cached)
  if(c.day===day)return new TextDecoder().decode(await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(c.iv),additionalData:encode.encode(day)},key,bytes(c.enc)))
 }
 const r=await fetch(host+'/personalapitoken-service/personal-api/personal-api-key/token',{method:'POST',headers:{Authorization:'ApiKey '+secret},redirect:'error'})
 if(!r.ok)throw Error('token-'+r.status)
 const raw=(await r.text()).trim()
 let token=raw
 try{const obj=JSON.parse(raw);token=typeof obj==='string'?obj:obj.access_token}catch{}
 if(!token||/\s/.test(token))throw Error('invalid-token')
 const iv=crypto.getRandomValues(new Uint8Array(12))
 const enc=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encode.encode(day)},key,encode.encode(token))
 await db.prepare("INSERT OR REPLACE INTO config(k,v) VALUES('token',?)").bind(JSON.stringify({day,iv:b64(iv),enc:b64(enc)})).run()
 return token
}
// One nightly window, one stream per minute. No HTTP-triggered live sync.
export async function scheduled(event,env){
 if(!env.GARMIN_API_KEY)return
 const ms=event.scheduledTime,now=new Date(ms),slot=now.getUTCMinutes()-30,day=dayAt(ms),db=env.DB
 if(now.getUTCHours()!==17||slot<0||slot>9)return
 if((await db.prepare("SELECT v FROM config WHERE k='enabled'").first('v'))!=='verified')return
 const key=Object.keys(streams(day))[slot]
 const id=day+'/'+key
 if(await db.prepare("SELECT 1 FROM runs WHERE day LIKE ? AND status IN ('429','401','403','token-failed') LIMIT 1").bind(day+'/%').first())return
 const claimed=await db.prepare("INSERT OR IGNORE INTO runs VALUES(?,?,'started') RETURNING day").bind(id,now.toISOString()).first()
 if(!claimed)return
 let status='token-failed'
 try{
  const token=await authorize(env,day)
  status='partial'
  for(const d of [day,dayAt(ms-86400000)]){
   const url=streams(d)[key]
   const r=await fetch(host+url,{headers:{Authorization:'Bearer '+token,Accept:'application/json'},redirect:'error'})
   if(!r.ok){if(r.status===404)continue;status=String(r.status);return}
   const body=await r.text()
   if(!body||body==='null'||body==='[]')continue
   if(body.length>1200000)return
   await db.prepare('INSERT OR REPLACE INTO feed(day,stream,body,updated) VALUES(?,?,?,?)').bind(d,key,body,new Date().toISOString()).run()
  }
  status='ok'
 }finally{await db.prepare('UPDATE runs SET status=? WHERE day=?').bind(status,id).run()}
}
