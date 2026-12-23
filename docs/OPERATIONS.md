# Operations

Use this guide to import Garmin data, check syncs, review workouts and restore backups on your computer. The last section covers optional remote access.

Treat all paths, exports, logs, databases and backups below as personal data. Git ignores the entire default folder, `<checkout>/personal-data`. Keep its filesystem permissions private.

## First-run setup

Run these commands from the repository root.

```sh
uv sync
uv run python -m health_observatory doctor
uv run python -m health_observatory setup
export OBS_DATA="${HEALTH_DATA_DIR:-$PWD/personal-data}"
```

- `uv sync` installs the project in editable mode. The installed `observatory` command finds its data folder from the checkout wherever you run it. Use `HEALTH_DATA_DIR` or `--data-dir` to override the location.
- `doctor` reports the runtime, dependencies and, on macOS, FileVault status. It cannot enable encryption.
- `setup` creates the private folder and first snapshot. Before importing, set `HEALTH_TIMEZONE` if you need a different local calendar. The database stores timestamps in UTC.

To check the dashboard, choose a new folder for sample data. **Never use your live folder or an existing personal data folder for this command.**

```sh
export DEMO_DATA="$PWD/.runtime/demo"
uv run python -m health_observatory demo "$DEMO_DATA"
uv run python -m health_observatory --data-dir "$DEMO_DATA" dashboard
```

The dashboard listens on localhost. Look for 92 sample daily summaries with linked activities and workouts. The demo uses a separate database under `.runtime/`, which Git ignores.

## Historical Garmin export

You need to request and download the export yourself. Garmin prepares it after you submit the request.

1. Sign in to Garmin's [Data Management Center](https://www.garmin.com/en-IN/account/datamanagement/) and request an export.
2. Garmin emails a download link. Garmin's [export support page](https://support.garmin.com/en-IN/?=&faq=W1TvTPW8JZ6LfJSfK512Q8) says preparation is typically about 48 hours and can take up to 30 days.
3. Download the ZIP to a private location outside the active data root. Use the original ZIP as the import source. The importer expands nested archives itself.

   ```sh
   uv run python -m health_observatory --data-dir "$OBS_DATA" import /path/to/garmin-export.zip
   uv run python -m health_observatory --data-dir "$OBS_DATA" quality
   ```

4. Run `quality`. Check metric coverage, gaps, inserted and duplicate counts, and the lists of processed, partial and quarantined files. The importer archives unknown formats and flags them for review.
5. Before deleting the downloaded ZIP, verify the import and decide which backups or copies you need. The importer keeps raw copies identified by content hash in the data folder.

Garmin also lets users export individual activities and CSV summaries, but this project’s adapter supports FIT/JSON/CSV inputs and does not guarantee that every Garmin export subtype is modeled. See [Garmin API notes](GARMIN_API.md) for current online sync coverage.

### Verify the backfill

Compare daily coverage, activity start times and timed sets with your own
archive. Repeating the same import should add zero observations. Check
`quality` for unsupported records, then verify an encrypted backup by
restoring to a separate private directory. After the watch syncs, inspect
`status` for updated stream dates and pending activity downloads.

## Live reads and exports

The first time you open an existing database, the app adds a view and indexes for date range queries. Allow extra time and disk space for the indexes. Live reads need no file conversion or Parquet refresh.

Check job status before judging coverage. A running or interrupted import may already have committed some batches. The query timestamp tells you when the app read the data.

After an import or sync finishes, run `snapshot` for a point-in-time Parquet copy. Setup and restore create the initial copy. If an export fails, retry just that export. Run `export-overview` to rebuild the offline HTML report from SQLite.

## Ongoing sync and health checks

```sh
uv run python -m health_observatory credential garmin
uv run python -m health_observatory auth-check --check-read
uv run python -m health_observatory --data-dir "$OBS_DATA" sync
uv run python -m health_observatory --data-dir "$OBS_DATA" status
uv run python -m health_observatory --data-dir "$OBS_DATA" quality
```

**Credentials.** On macOS, `credential garmin` saves the credential in Keychain and clears the cached access token. You can also set `GARMIN_API_KEY` or `GARMIN_CONNECT_API_KEY` in the environment or as a literal assignment in `.env`. The loader reads the file without executing it. On other systems, set the environment variable.

**Check access.** `auth-check` requests a fresh token without caching it. Add `--check-read` to request one activity with that token. The check returns only status and writes no health data.

**Check the sync.** Sync verifies Garmin’s published Personal API schema, rechecks recent days, updates each stream’s watermark and downloads pending activity details and original FIT files. A partial or failed run exits with a nonzero status. Check `status`, `quality` and private logs under `$OBS_DATA/logs/` before retrying. Use `worker` to finish queued jobs without starting a new sync.

When a run reports `partial` with an empty `failures` list and zero pending activity files, check which files own the reported issues. One issue can cover many unsupported FIT messages in a single file. Supported observations from that file may already be committed. Compare the file outcomes with the stream attempts and watermarks before deciding whether a retry would help.

### Schedule local services on macOS

Use `launchd` to manage the local services.

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" scheduler install sync snapshot backup
uv run python -m health_observatory --data-dir "$OBS_DATA" scheduler remove sync snapshot backup
```

`launchd` runs sync every `HEALTH_POLL_MINUTES` minutes (30 by default), snapshots hourly, backups daily and the optional `inbox` poller every five minutes. It keeps `dashboard` and `mcp` running. These jobs use a private umask and write errors to the private data folder. They run only on this Mac.

## Workout capture, timing, and correction

On the Mac, open [Workout.command](../scripts/Workout.command) or run `.venv/bin/python -m health_observatory dashboard`. Choose the local date and paste your exercise note. You can save it before the watch syncs.

Once the watch has synced with Garmin Connect, select **Sync Garmin** in the journal and then **Refresh Garmin status** to check the result. Existing queued or running syncs are reused. Opening the page or saving a note is local.

Check the machine recordings in time order. Either machine can come first. Look for a warmup and cooldown of about five minutes each. The possible exercise window runs from the end of the first recording to the start of the second. If several pairs fit, choose the right one. If either recording is missing, leave the note pending. Confirming the pair links the note to the visit. Confirm set times separately when you have evidence.

The self-contained history is generated with `.venv/bin/python -m health_observatory export-overview` and written to `personal-data/exports/overview.html`. It includes weekly activity, sleep and resting heart rate, activity start times and durations, and both orderings of the workout markers. Open it directly in a browser to inspect the snapshot.

The recommended vívoactive 6 workflow uses the device's Strength activity. Garmin's [Owner's Manual](https://www8.garmin.com/manuals/webhelp/GUID-8C2C402F-55AC-431F-9CF2-1442B89CE149/EN-US/GUID-49D892BF-429E-454D-B0C6-D4AE07E9D4A0.html) says to start the activity timer, perform a set, and press the lower button to finish the set. The watch shows reps and rest controls. The lower button can start the next set. Saving the activity lets Garmin Connect receive the FIT data. The FIT adapter may expose set start/end markers, activity boundaries, pause events, and heart-rate samples.

Enter the session and sets after the workout. You can also submit plain narration with `use_ai=false`, as in this example.

```text
elliptical 5 min warm-up; deadlift 3x8 at 60 kg total; dumbbell press 3x10 at 12 kg per dumbbell; dead hang 35 seconds
```

Review the draft and questions. Specify whether each weight is per dumbbell, a total or the machine reading. Then read `get_workout_session` and `preview_workout_reconciliation`. The preview includes candidate intervals, method, confidence, discrepancy, and HR sample summaries. The coverage calculation sums adjacent sample gaps capped at ten seconds. It does not extrapolate outside samples.

- To confirm a time interval, call `confirm_workout_reconciliation` with the session ID, set ID, exact start and end with UTC offsets, current set revision and reason.
- To correct a value, call `correct_exercise_record` with the set ID, current revision and only the fields that changed.

Read the record again after either operation. The app rejects stale revisions and offers no delete operation. A watch rep count, plausible sequence or overlapping activity alone cannot verify a set.

The CLI can submit the same operations with a JSON payload and unique `--key`:

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" write confirm_workout_reconciliation \
  --key review-set-1-2026-12-10 \
  --payload '{"session":"<session-id>","set_id":"<set-id>","start":"2026-12-10T18:12:00+05:30","end":"2026-12-10T18:12:45+05:30","expected_revision":1,"reason":"Matched the visible watch set transition and user log"}'
```

Replace the example IDs, times, revision and reason with those from your local review.

## Private GitHub Issues inbox (optional)

The inbox starts off. Enable it only if you agree to store issue bodies, metadata, comments and status changes on GitHub.

1. Create a separate private personal repository named exactly `<owner>/health-observatory-inbox`.
2. Point `HEALTH_GH` to an executable wrapper for your personal GitHub CLI account. The poller passes `api` arguments and checks the owner against `gh api user`.
3. Set `HEALTH_INBOX_OWNER` to the personal account owner and `HEALTH_INBOX_ACTOR_ID` to the numeric GitHub ID of the only permitted sender.
4. Review those values before setting `HEALTH_INBOX_ENABLED=1`. The poller checks repository privacy, ownership and the exact issue author ID.

For example, an operator can place a wrapper at `$HOME/.local/bin/gh-personal` that sets `GH_CONFIG_DIR` to a personal GitHub CLI profile and then `exec`s the installed `gh` binary. Use the full wrapper path in `HEALTH_GH`, and make the wrapper executable and private. Do not copy an access token into this repository or into a script. The `gh` command should read the token from its own protected auth store.

Create one issue per event. Use the exact title `Observatory event v1`. Put one JSON object in the body using this format.

```json
{
  "schema_version": 1,
  "event_id": "8d22184f-c5eb-467c-9a8c-6a65ac673c1b",
  "operation": "start_workout_session",
  "occurred_at": "2026-12-10T18:00:00+05:30",
  "payload": {
    "name": "Gym session",
    "zone": "Asia/Kolkata"
  },
  "status": "pending"
}
```

If you omit `status`, the receiver uses `pending`. Supported operations are `start_workout_session`, `record_exercise`, `record_exercise_set`, `record_workout_marker`, `finish_workout_session`, `submit_workout_narration`, and `correct_exercise_record`.

Each `payload` must satisfy that operation's strict schema. `occurred_at` is authoritative for operations that have an event timestamp. If `payload.at` is also present it must match. The event ID is the idempotency key.

Bodies over 16 KB, unsupported operations, invalid timestamps, and inbox AI opt-in are rejected. Pull requests, issues with other titles, and issues by other authors are ignored and left open.

The poller verifies the author independently of the title and payload. If it accepts an event, it saves the event locally, queues a Garmin sync, posts a receipt and closes the issue. If validation fails, it posts a rejection and closes the issue. Check the local record and schema before submitting a correction with a new event ID. If the GitHub API fails before processing, the issue stays open for retry.

To enable scheduled polling, install `inbox` only after setting and reviewing those environment variables in the shell that installs the `launchd` entry:

```sh
HEALTH_INBOX_ENABLED=1 \
HEALTH_INBOX_OWNER=your-personal-owner \
HEALTH_INBOX_ACTOR_ID=12345678 \
HEALTH_GH="$HOME/.local/bin/gh-personal" \
uv run python -m health_observatory --data-dir "$OBS_DATA" scheduler install inbox
```

Disable/remove the scheduler entry with `scheduler remove inbox` and set `HEALTH_INBOX_ENABLED=0` or unset it. For one-time local polling use `observatory inbox`. It still requires explicit enablement. Avoid health details in issue titles, comments, and free text.

## Optional external AI

To send text to an AI service, set `HEALTH_AI_ENABLED=1` locally, supply your own provider key and configure a model for the task. The local parser uses fixed rules unless you explicitly set `use_ai=true` for that write. For the standalone `ai` command, pass `--allow-external` and pipe a reviewed excerpt of 1 to 8,000 characters to standard input. Never use AI to supply missing reps, loads, timestamps or diagnoses, or to confirm suggested intervals.

The task-specific environment prefix is `HEALTH_AI_<TASK>_` with `PROVIDER`, `MODEL`, `TOKENS`, `TIMEOUT`, `RETRIES`, and optional input/output USD-per-million cost rates. Providers are `openai`, `anthropic`, or `compatible`. The compatible endpoint uses `HEALTH_AI_COMPATIBLE_URL`. Remote provider URLs must use HTTPS (local compatible endpoints may use localhost HTTP).

The request sends only the text passed to that task. AI usage metadata is logged in `ai_usage`. The app keeps prompt text out of that log. For privacy, minimize and review the excerpt before the call.

## Backup and recovery

Configure the backup passphrase interactively on macOS, then create an encrypted backup:

```sh
uv run python -m health_observatory credential backup
uv run python -m health_observatory --data-dir "$OBS_DATA" backup
```

Copy `.hobs` files to a separate protected destination if they are meant for disaster recovery. To restore, supply a new destination that does not exist:

```sh
uv run python -m health_observatory restore \
  "$OBS_DATA/backups/<backup-id>.hobs" \
  "$PWD/.runtime/restore-check"
```

Use the new folder in `.runtime/` for a temporary recovery check. Git ignores it and it stays separate from live records. For a permanent copy, choose a protected location. Restore refuses to overwrite an existing destination.

Restore checks the passphrase, authenticated ciphertext, archive paths, raw file checksums and SQLite integrity before creating a fresh snapshot. Outside macOS, set `HEALTH_BACKUP_PASSPHRASE` in the process environment for backup and restore.

## Local MCP and future remote access

For local Codex use, copy the read-only server section from [codex-mcp.toml](../codex-mcp.toml) into the local Codex `config.toml`, substituting absolute local paths. Use local stdio. `mcp --write` is a separate explicit permission. For local HTTP, `mcp --http` is loopback-only and requires two distinct, bearer tokens of at least 32 characters each in Keychain or the environment.

The project does not deploy a remote MCP server. If you decide to host one, use a dedicated single-user host with encrypted storage, encrypted application backups and a private access policy. Review the [connection checks](../DOT_INSTRUCTIONS.md#safe-pilot-sequence) first.

- **OpenAI Secure MCP Tunnel:** `tunnel-client` runs inside the private network and initiates outbound HTTPS to OpenAI, forwarding to local stdio or private HTTP MCP. It avoids inbound listener/firewall exposure. Availability and workspace/Platform permissions must be confirmed. It does not provide disk encryption and is not, by itself, Dot-specific support.
- **Cloudflare Tunnel + Access:** a private host runs `cloudflared`, with Cloudflare Access enforcing identity/policy in front of the private app. Do not assume this alone is compatible with a ChatGPT MCP client: verify both the Access login/service token and the application’s reader/writer bearer scheme. Keep the origin non-public and apply narrow identity/port policy.

Routine local operation requires neither option. Leave ports private and skip Cloudflare and tunnel setup for local use.
