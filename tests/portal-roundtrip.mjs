// Only the browser DOM, transport and KV storage are substitutes. Use the actual
// form handlers and stop at the point where the browser would draw the report.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const { default: worker } = await import(pathToFileURL(process.argv[2]))
const { pairing, publisher, report, day } = JSON.parse(readFileSync(0, 'utf8'))
const records = new Map()
const SEALED = { get: key => records.get(key), put: (key, value) => records.set(key, value) }
const request = (path, init) => worker.fetch(new Request('https://portal.invalid' + path, init), { SEALED })
const headers = { Authorization: 'Bearer ' + publisher }
assert.equal((await request('/api/progress')).status, 401)
assert.equal((await request('/api/progress', { method: 'PUT', headers, body: report })).status, 201)
assert.equal(records.get('demo/progress'), report)

const elements = {}
const element = id => elements[id] ??= { showModal() {}, close() {} }
const html = await (await request('/')).text()
const script = html.split('<script>')[1].split('function mount(payload)')[0]
let data
const run = new Function('document', 'fetch', 'mount', script + '})()')
run({ getElementById: element }, request, payload => { data = payload })
element('pairing').value = pairing
const event = { preventDefault() {} }
await element('unlock').onsubmit(event)
assert.equal(data.synthetic, true)
assert.equal(data.days[day].steps, 12345)
element('dateInput').value = day
element('noteInput').value = 'Synthetic row 2x8'
await element('entry').onsubmit(event)
const path = [...records.keys()].find(key => key.startsWith('demo/notes/'))
assert.ok(path)
const id = path.split('/').pop()
const body = await (await request('/api/notes/' + id, { headers })).text()
assert.ok(!body.includes('Synthetic row'))
process.stdout.write(JSON.stringify({ event: id, body }))
