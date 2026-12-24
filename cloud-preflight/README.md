# Cloudflare preflight

Use this Worker for synthetic tests only. Keep it separate from the public demo and never bind either Worker to personal records. The OAuth test grants access to the same two fixed exercise fixtures as the demo. It cannot contact Garmin.

## Run the checks

Use Node 26 and run these commands from this directory. The build generates a fixed two-hour workout and a JSON payload for heart rate, Body Battery, HRV and sleep. The test runs a temporary Workers runtime on loopback with outbound requests blocked.

```sh
npm ci --ignore-scripts
node build.mjs
node verify.mjs
```

The test creates an isolated D1 database and KV namespace in the local runtime. It checks OAuth registration, consent, token exchange, refresh, invalid tokens, a denied origin, one-time approvals and code replay. It also checks four ZIP reconstructions and the request cap. The ZIP timestamp stays fixed so the checksum stays the same across builds.

The hosted test uses the SYNTHETIC_DB and OAUTH_KV bindings. Apply gate.sql to an isolated synthetic database that already has the tables in ../cloud-synthetic/schema.sql. The Worker accepts only the configured preflight hostname. The authorization page shows a digest of the request. Only approve a flow you started yourself. A D1 administrator can insert that digest into owner_approval. The approval expires in five minutes and the server consumes it once. The plugin grant lasts up to one day. This tests owner approval through the dashboard. It does not establish the identity of a particular ChatGPT account. The benchmark endpoints have fixed inputs and a finite run count.

## Verify private history locally

The next two commands read the private database and raw files on the Mac. They never upload data. Run them only while the database is idle and checkpointed. They require memory for a temporary SQLite database.

```sh
node archive.mjs
node projection.mjs
```

The first check verifies SQLite integrity and foreign keys, compresses the full database and raw blobs in 1 MiB pieces, then checks each piece and file after restoration. It verifies that all provenance links resolve. Derived reports, backup copies, credentials and runtime settings are outside this archive.

The second check indexes every observation by local date, kind and metric. It compares every field after reading back each compressed block. The fixed UTC offset matches India. The two checks estimate SQLite storage before encryption or transport encoding. They create no permanent backup.

## Interpret results

Cloudflare reports CPU by time window. Separate benchmark types when measuring them. A successful HTTP response alone cannot establish that a request stayed within 10 ms. Record the request count, errors, median and p99 after Analytics catches up.

Keep JSON processing and activity archiving in separate invocations. The chunk trial simulates inputs already split into 15 KiB parts. It verifies the stored data by reassembling four files. The trial does not download from Garmin, distribute work, handle interrupted transfers, or decode archived FIT messages. Validate those steps separately before using private data. Never attach private data to a synthetic Worker.
