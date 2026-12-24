// Run with node --test cloud-live/workflow.test.mjs. No network or deployed bindings.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import test from 'node:test'
import { mcp } from './mcp.mjs'
import { scheduled } from './sync.mjs'

// Run the Worker's SQL against the real schema. Only the D1 result shapes are adapted.
function memoryD1(t) {
  const db = new DatabaseSync(':memory:')
  t.after(() => db.close())
  db.exec(readFileSync(new URL('./schema.sql', import.meta.url), 'utf8'))
  db.exec("INSERT INTO config VALUES ('enabled', 'verified')")
  return {
    prepare(sql) {
      const statement = db.prepare(sql)
      const bind = (...values) => ({
        bind,
        first(column) {
          const row = statement.get(...values)
          return (column ? row?.[column] : row) ?? null
        },
        all: () => ({ results: statement.all(...values) }),
        run: () => ({ meta: statement.run(...values) }),
        execute() { return statement.columns().length ? this.all() : this.run() }
      })
      return bind()
    },
    batch: statements => statements.map(statement => statement.execute())
  }
}

async function call(env, name, args = {}) {
  const request = new Request('https://synthetic.invalid/mcp', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } })
  })
  const response = await mcp(request, env)
  assert.equal(response.status, 200)
  const { result } = await response.json()
  assert.ok(!result.isError, name)
  return JSON.parse(result.content[0].text).data
}

test('synthetic nightly sync reaches Daily MCP and workout retries leave one pending note', async t => {
  const day = '2030-01-02', yesterday = '2030-01-01'
  const env = { DB: memoryD1(t), GARMIN_API_KEY: crypto.randomUUID() }
  const token = crypto.randomUUID()
  const requests = t.mock.method(globalThis, 'fetch', (url, options) => {
    const { origin, pathname } = new URL(url)
    assert.equal(origin, 'https://personal.connectapi.garmin.com')
    if (pathname === '/personalapitoken-service/personal-api/personal-api-key/token') {
      assert.equal(options.method, 'POST')
      assert.equal(options.headers.Authorization, 'ApiKey ' + env.GARMIN_API_KEY)
      return Response.json({ access_token: token })
    }
    assert.equal(options.headers.Authorization, 'Bearer ' + token)
    const date = url.includes(day) ? day : yesterday
    assert.ok(url.includes(date))
    if (pathname.endsWith('/dailySleep')) {
      return Response.json({ dailySleepDTO: { sleepTimeSeconds: date === day ? 27000 : 25200 } })
    }
    if (pathname.endsWith('/activities')) return Response.json([{ activityType: { typeKey: 'synthetic' } }])
    if (pathname.endsWith('/usersummary/daily')) return Response.json({ totalSteps: 100 })
    return Response.json({ synthetic: true, date })
  })

  const start = Date.parse(day + 'T17:30:00Z')
  for (let minute = 0; minute < 10; minute++) {
    await scheduled({ scheduledTime: start + minute * 60000 }, env)
  }
  await scheduled({ scheduledTime: start }, env)
  assert.equal(requests.mock.callCount(), 21) // One exchange, ten streams for two dates, no duplicate poll.
  const { runs } = await call(env, 'sync_status')
  assert.equal(runs.length, 10)
  assert.ok(runs.every(run => run.status === 'ok'))

  const today = await call(env, 'read_day', { day })
  assert.equal(today.streams.length, 10)
  assert.equal(today.recent.daily.totalSteps, 100)
  assert.equal(today.recent.sleep.seconds, 27000)
  assert.equal(today.recent.activities[0].name, 'synthetic')
  const previous = await call(env, 'read_day', { day: yesterday })
  assert.equal(previous.streams.length, 10)
  assert.equal(previous.recent.sleep.seconds, 25200)

  const note = { day, client: 'dot', text: 'Synthetic exercise 2x5', idempotency_key: 'synthetic-retry' }
  const first = await call(env, 'save_workout_note', note)
  assert.equal(first.created, true)
  assert.deepEqual(await call(env, 'save_workout_note', note), { ...first, created: false })
  const { pending } = await call(env, 'read_day', { day })
  assert.deepEqual(pending, [{ id: first.id, source: note.client, body: note.text, revision: 1, status: 'pending' }])
})
