import {Encoder, Profile} from '@garmin/fitsdk'
import {zipSync} from 'fflate'
import {build} from 'esbuild'
import {mkdirSync,writeFileSync} from 'node:fs'
mkdirSync('dist',{recursive:true})
const e=new Encoder(), M=Profile.MesgNum
const start=1300000000
e.onMesg(M.FILE_ID,{type:'activity',manufacturer:'development',product:1,timeCreated:start})
for(let i=0;i<7200;i++){
 const timestamp=start+i
 e.onMesg(M.RECORD,{timestamp,heartRate:75+(i*47)%83,cadence:i%92,distance:i*1.2,speed:i%8,altitude:50+i%23,temperature:22+i%8})
 if(i%300===299)e.onMesg(M.LAP,{timestamp,startTime:timestamp-299,totalElapsedTime:300,totalTimerTime:300})
}
e.onMesg(M.SESSION,{timestamp:start+7200,startTime:start,sport:'training',totalTimerTime:7200,totalElapsedTime:7200})
const fit=e.close()
const zip=zipSync({'demo.fit':fit},{mtime:new Date(2026,11,24,15,31,22)})
console.log({fit:fit.length,zip:zip.length})
const series=(n,step)=>Array.from({length:n},(_,i)=>[1893456000000+i*step,50+(i*79)%90])
const payload=JSON.stringify({heartRateValues:series(1440,60000),bodyBatteryValuesArray:series(288,300000),hrvReadings:series(100,300000).map(([readingTimeGMT,hrvValue])=>({readingTimeGMT,hrvValue})),dailySleepDTO:{sleepTimeSeconds:26000,deepSleepSeconds:5300,lightSleepSeconds:15400,remSleepSeconds:5300,sleepScores:{overall:{value:79}}}})
writeFileSync('dist/fixtures.mjs','export const payload='+JSON.stringify(payload)+', zip='+JSON.stringify(Buffer.from(zip).toString('base64')))
await build({entryPoints:['entry.mjs'],bundle:true,format:'esm',platform:'browser',target:'es2022',minify:true,external:['cloudflare:workers'],outfile:'dist/worker.js',legalComments:'eof'})

