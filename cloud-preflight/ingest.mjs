import {Decoder,Stream} from '@garmin/fitsdk'
import {unzipSync} from 'fflate'
import {zip,payload} from './dist/fixtures.mjs'
export function bench(kind){
 if(kind==='json'){
  const obj=JSON.parse(payload)
  const rows=[...obj.heartRateValues,...obj.bodyBatteryValuesArray,...obj.hrvReadings.map(r=>[r.readingTimeGMT,r.hrvValue])]
  if(rows.length!==1828||rows.some(([t,v])=>!Number.isSafeInteger(t)||!Number.isFinite(v)))throw Error('json')
  return {kind,bytes:payload.length,count:rows.length,packed:JSON.stringify(rows).length,score:obj.dailySleepDTO.sleepScores.overall.value}
 }
 const raw=Uint8Array.fromBase64?Uint8Array.fromBase64(zip):Uint8Array.from(atob(zip),s=>s.charCodeAt(0))
 const fit=unzipSync(raw)['demo.fit']
 const decoder=new Decoder(Stream.fromByteArray(fit))
 if(!decoder.checkIntegrity())throw Error('crc')
 const {messages,errors}=decoder.read({convertDateTimesToDates:false,mergeHeartRates:false,expandComponents:false,convertTypesToStrings:false})
 const count=messages.recordMesgs?.length
 if(errors.length||count!==7200||messages.lapMesgs.length!==24)throw Error('decode')
 return {kind,bytes:fit.length,count,laps:messages.lapMesgs.length,packed:JSON.stringify(messages.recordMesgs.map(x=>[x.timestamp,x.heartRate,x.cadence])).length}
}
