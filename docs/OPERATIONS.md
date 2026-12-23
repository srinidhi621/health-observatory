# Operations

This runbook covers the implemented local workflow and separates later hosting ideas from current operations. All paths, exports, logs, database files, and backups below are personal data. The default private data root is `<checkout>/personal-data`; the whole directory is ignored by Git and must retain private filesystem permissions.

## First-run setup

From the repository root:

```sh
uv sync
uv run python -m health_observatory doctor
uv run python -m health_observatory setup
export OBS_DATA="${HEALTH_DATA_DIR:-$PWD/personal-data}"
```

`uv sync` installs the project in editable mode. The default root is anchored to the installed checkout, not the shell's current directory, so it remains stable when the installed `observatory` command is run from another directory. `HEALTH_DATA_DIR` or `--data-dir` selects an override. The `doctor` command reports the runtime, installed dependencies, and FileVault status on macOS. It does not enable disk encryption. `setup` creates the private data root and a first snapshot. Change `HEALTH_TIMEZONE` before importing if another local calendar zone is required; timestamps are stored in UTC.

For UI validation, create a new synthetic root, then launch the dashboard against it:

```sh
export DEMO_DATA="$PWD/.runtime/demo"
uv run python -m health_observatory demo "$DEMO_DATA"
uv run python -m health_observatory --data-dir "$DEMO_DATA" dashboard
```

The demo is a separate, synthetic-only store in the ignored `.runtime/` scratch area. It contains 92 synthetic daily summaries and linked sample activities/workout data. The dashboard binds to localhost. Do not point the demo command at the default live root or an existing personal-data folder.

## Historical Garmin export

The historical export is an asynchronous manual process; this project does not request or download it automatically.

1. Sign in to Garmin's [Data Management Center](https://www.garmin.com/en-IN/account/datamanagement/) and request an export.
2. Garmin emails a download link. Garmin's [export support page](https://support.garmin.com/en-IN/?=&faq=W1TvTPW8JZ6LfJSfK512Q8) says preparation is typically about 48 hours and can take up to 30 days.
3. Download the ZIP to a private location outside the active data root. Use the original ZIP as the import source. The importer expands nested archives itself.

   ```sh
   uv run python -m health_observatory --data-dir "$OBS_DATA" import /path/to/garmin-export.zip
   uv run python -m health_observatory --data-dir "$OBS_DATA" quality
   ```

4. Review `quality` for metric coverage, gaps, processed/partial/quarantined files, and inserted/duplicate counts. Unsupported schemas remain archived and are surfaced as issues; they are not silently mapped.
5. Remove the downloaded export only after confirming the local import and any separate retention/backup decision. The importer keeps content-addressed raw copies in the data root.

Garmin also lets users export individual activities and CSV summaries, but this project’s adapter supports FIT/JSON/CSV inputs and does not guarantee that every Garmin export subtype is modeled. See [Garmin API notes](GARMIN_API.md) for current online sync coverage.

### Garmin backfill status

Updated 11 December 2026. The detailed source inventory, coverage dates, and sync counts are in the ignored local file `personal-data/exports/INVENTORY.md`.

- [x] Verified the credential with an authenticated read. Confirmed the first data-bearing API sync in SQLite, including committed observations and per-stream watermarks. Its remaining issues are unsupported messages in downloaded FIT files.
- [x] Extracted the full account export and its nested archives. Verified every extracted member against its ZIP size and checksum, decoded every FIT file, and matched every activity summary to a FIT session by start time.

### Delivery plan

- [x] Imported the historical archive in isolation. Checked daily metrics, scored sleep, activity identities, FIT monitoring timestamps, and timed strength sets against the source inventory. Unknown formats remain archived and appear in quality reporting.
- [x] Verified the overlap with the API. Importing the ZIP a second time added zero observations. Two offline incremental runs using the saved API responses preserved measurements and activity links. Both sources remain traceable.
- [x] Backed up the live store, imported the original ZIP, and published the historical dashboard. Checked full-period coverage, stored activity and set counts, and the machine-pair selector against the inventory.
- [x] Verified encrypted backup and restore on a full-size staging copy. Checked the operational tables, raw file hashes, and counts from the restored snapshot.
- [x] Implemented the local note workflow. Verified pending notes, revisions, both machine orders, missing and ambiguous markers, and confirmation using synthetic exercises. Checked that the proposed historical pairs match the source recordings.
- [ ] Review an actual post-workout Dot or Grok note against its Garmin activities. Check exercise order and any explicitly reported loads, then confirm the session. Review individual set times when the watch provides evidence.
- [ ] Fetch the next new activity from Garmin on the Mac after watch synchronization. Verify the new activity, watermarks, and pending downloads. Decide on polling cadence after observing this workflow.

## Live reads and exports

On first open, an existing database gains a view and indexes for time-bounded reads. Allow extra time and disk space for index creation. Existing records and raw files need no conversion. No Parquet refresh is required for live reads.

A running or interrupted import can leave committed batches visible. Check job status before interpreting coverage. The query timestamp is the time of the read. For a point-in-time Parquet copy, run `snapshot` after a completed import or sync. Setup and restore still produce an initial copy. If an export fails, retry the export independently. Regenerate the offline HTML with `export-overview` directly from SQLite.

## Ongoing sync and health checks

```sh
uv run python -m health_observatory credential garmin
uv run python -m health_observatory auth-check --check-read
uv run python -m health_observatory --data-dir "$OBS_DATA" sync
uv run python -m health_observatory --data-dir "$OBS_DATA" status
uv run python -m health_observatory --data-dir "$OBS_DATA" quality
```

On macOS, `credential garmin` stores the credential in Keychain and clears the cached access token. The sync credential can also come from `GARMIN_API_KEY` or `GARMIN_CONNECT_API_KEY` in the environment, or from a literal assignment in `.env`; the loader does not source/evaluate that file. Elsewhere, configure the matching environment variable. `auth-check` performs a fresh token exchange without caching it; `--check-read` additionally verifies a one-item authenticated activities request and returns status only. It does not write health data. Sync checks the current published Garmin Personal API schema, replays an overlap window, updates per-stream watermarks, and downloads pending activity details/original FIT files. A partial or failed sync exits nonzero; inspect `status`, `quality`, and private logs under `$OBS_DATA/logs/` before retrying. `worker` drains queued sync jobs without starting a new sync.

When a run reports `partial` with an empty `failures` list and zero pending activity files, check which files own the reported issues. One issue can cover many unsupported FIT messages in a single file. Supported observations from that file may already be committed. Compare the file outcomes with the stream attempts and watermarks before deciding whether a retry would help.

Scheduled local services use `launchd` on macOS:

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" scheduler install sync snapshot backup
uv run python -m health_observatory --data-dir "$OBS_DATA" scheduler remove sync snapshot backup
```

Sync runs at `HEALTH_POLL_MINUTES` (default 30), snapshots hourly, and backups daily. `dashboard` and `mcp` are kept alive. The optional `inbox` poller runs every five minutes. Scheduler entries use a private umask and write service errors to the private data root. `launchd` is a local macOS convenience, not a remote scheduler or deployment mechanism.

## Workout capture, timing, and correction

For workouts bracketed by machine recordings, open [Workout.command](../scripts/Workout.command) on the Mac, or run `.venv/bin/python -m health_observatory dashboard`. In the workout journal, select the local date and paste the exercise note. Both machine orders are supported. The earlier recording is the warmup and the later recording is the cooldown. Their inner boundaries define the possible exercise window. Approximate five-minute durations help with review. Several possible pairs require a selection, and an incomplete pair leaves the note pending. Confirming the pair links the note to the visit. Confirm individual set times separately when supported by evidence.

Once the watch has synced with Garmin Connect, select **Sync Garmin** in the journal and then **Refresh Garmin status** to check the result. Existing queued or running syncs are reused. Opening the page or saving a note is local.

The self-contained history is generated with `.venv/bin/python -m health_observatory export-overview` and written to `personal-data/exports/overview.html`. It includes weekly activity, sleep and resting heart rate, activity start times and durations, and both orderings of the workout markers. Open it directly in a browser to inspect the snapshot.

The recommended vívoactive 6 workflow uses the device's Strength activity. Garmin's [Owner's Manual](https://www8.garmin.com/manuals/webhelp/GUID-8C2C402F-55AC-431F-9CF2-1442B89CE149/EN-US/GUID-49D892BF-429E-454D-B0C6-D4AE07E9D4A0.html) says to start the activity timer, perform a set, and press the lower button to finish the set. The watch shows reps and rest controls; the lower button can start the next set. Saving the activity lets Garmin Connect receive the FIT data. The FIT adapter may expose set start/end markers, activity boundaries, pause events, and heart-rate samples.

Enter a session and set details after the workout, or submit plain narration with `use_ai=false`. Example narration:

```text
elliptical 5 min warm-up; deadlift 3x8 at 60 kg total; dumbbell press 3x10 at 12 kg per dumbbell; dead hang 35 seconds
```

Review the draft and questions. Explicitly represent whether dumbbell weight is per dumbbell, the total, or machine reported. Then read `get_workout_session` and `preview_workout_reconciliation`. The preview includes candidate intervals, method, confidence, discrepancy, and HR sample summaries. The coverage calculation sums adjacent sample gaps capped at ten seconds; it does not extrapolate outside samples.

To confirm an interval, use `confirm_workout_reconciliation` with the session ID, set ID, exact offset-aware start/end, the set's current revision, and a reason. For a value correction, use `correct_exercise_record` with the set ID, current revision, and only the changed fields. Then read the record again. Stale revisions fail; no delete operation is provided. Do not equate watch rep detection, a plausible order, or overlapping activity time with verified set truth.

The CLI can submit the same operations with a JSON payload and unique `--key`:

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" write confirm_workout_reconciliation \
  --key review-set-1-2026-12-10 \
  --payload '{"session":"<session-id>","set_id":"<set-id>","start":"2026-12-10T18:12:00+05:30","end":"2026-12-10T18:12:45+05:30","expected_revision":1,"reason":"Matched the visible watch set transition and user log"}'
```

The supplied values are illustrative; use the IDs, times, revision, and reason returned by the local review.

## Private GitHub Issues inbox (optional)

Inbox is disabled by default. It is a cloud transfer of event data, not a local-only shortcut. Use it only after deciding that issue bodies, metadata, comments, and status changes in GitHub are acceptable for this workflow.

The poller expects a separate private personal repository named exactly `<owner>/health-observatory-inbox`. Set `HEALTH_GH` to an executable wrapper that selects the operator's personal GitHub CLI authentication; the poller invokes it with `api` arguments and verifies that `gh api user` matches the configured owner. Set `HEALTH_INBOX_OWNER` to the personal account owner and `HEALTH_INBOX_ACTOR_ID` to the numeric GitHub user ID of the only permitted sender. Set `HEALTH_INBOX_ENABLED=1` only after making that choice. The poller checks the repository is private, owned by that account, and that the issue author ID matches exactly.

For example, an operator can place a wrapper at `$HOME/code-workspace/my_projects/.codex/bin/gh-personal` that sets `GH_CONFIG_DIR` to a personal GitHub CLI profile and then `exec`s the installed `gh` binary. Use the full wrapper path in `HEALTH_GH`, and make the wrapper executable and private. Do not copy an access token into this repository or into a script; `gh` should read the token from its own protected auth store.

Create one GitHub Issue per event. The issue title must be exactly `Observatory event v1`; the issue body is one JSON object with this envelope:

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

`status` may be omitted; the receiver defaults it to `pending`. Supported operations are `start_workout_session`, `record_exercise`, `record_exercise_set`, `record_workout_marker`, `finish_workout_session`, `submit_workout_narration`, and `correct_exercise_record`. Each `payload` must satisfy that operation's strict schema. `occurred_at` is authoritative for operations that have an event timestamp; if `payload.at` is also present it must match. The event ID is the idempotency key. Bodies over 16 KB, unsupported operations, invalid timestamps, and inbox AI opt-in are rejected. Pull requests, issues with other titles, and issues by other authors are ignored and left open.

On poll, accepted events are written locally, a Garmin sync is queued, and the issue is commented with a receipt and closed. A validation failure is commented as rejected and closed; inspect the local record/schema and submit a corrected event with a new event ID. If GitHub API access fails before processing, the issue remains open for retry. The inbox does not infer the actor from the issue title or payload.

To enable scheduled polling, install `inbox` only after setting and reviewing those environment variables in the shell that installs the `launchd` entry:

```sh
HEALTH_INBOX_ENABLED=1 \
HEALTH_INBOX_OWNER=your-personal-owner \
HEALTH_INBOX_ACTOR_ID=12345678 \
HEALTH_GH="$HOME/code-workspace/my_projects/.codex/bin/gh-personal" \
uv run python -m health_observatory --data-dir "$OBS_DATA" scheduler install inbox
```

Disable/remove the scheduler entry with `scheduler remove inbox` and set `HEALTH_INBOX_ENABLED=0` or unset it. For one-time local polling use `observatory inbox`; it still requires explicit enablement. Avoid health details in issue titles, comments, and free text.

## Optional external AI

AI calls require a separate, local disclosure flag `HEALTH_AI_ENABLED=1`, a BYOK credential, and a task-specific model configuration. Narration parsing is deterministic unless `use_ai=true` is explicitly supplied to that write. For the standalone `ai` command, pass `--allow-external` and pipe only a reviewed excerpt of 1–8,000 characters to standard input. Do not use AI to infer missing repetitions, load, timestamps, diagnoses, or confirmation of reconciliation candidates.

The task-specific environment prefix is `HEALTH_AI_<TASK>_` with `PROVIDER`, `MODEL`, `TOKENS`, `TIMEOUT`, `RETRIES`, and optional input/output USD-per-million cost rates. Providers are `openai`, `anthropic`, or `compatible`; the compatible endpoint uses `HEALTH_AI_COMPATIBLE_URL`. Remote provider URLs must use HTTPS (local compatible endpoints may use localhost HTTP). The request sends only the text passed to that task. AI usage metadata is logged in `ai_usage`; prompt text is not. For privacy, minimize and review the excerpt before the call.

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

The restore target is a new directory in the ignored `.runtime/` scratch area, separate from the live root; the restore command refuses to overwrite an existing destination. Use it for a temporary recovery check, and choose a protected destination for a durable restored copy. Restore validates the passphrase, authenticated ciphertext, archive member paths, raw blob checksums, and SQLite integrity, then publishes a fresh snapshot. On non-macOS, pass `HEALTH_BACKUP_PASSPHRASE` through the process environment for backup/restore.

## Local MCP and future remote access

For local Codex use, copy the read-only server stanza from [codex-mcp.toml](../codex-mcp.toml) into the local Codex `config.toml`, substituting absolute local paths. Use local stdio; `mcp --write` is a separate explicit permission. For local HTTP, `mcp --http` is loopback-only and requires two distinct, long bearer tokens in Keychain/environment.

No remote deployment is implemented. If a later project chooses remote access, use a dedicated encrypted single-user host and app-level encrypted backups. Keep the service private behind an explicit access policy. Two possible transport patterns are:

- **OpenAI Secure MCP Tunnel:** `tunnel-client` runs inside the private network and initiates outbound HTTPS to OpenAI, forwarding to local stdio or private HTTP MCP. It avoids inbound listener/firewall exposure. Availability and workspace/Platform permissions must be confirmed. It does not provide disk encryption and is not, by itself, Dot-specific support.
- **Cloudflare Tunnel + Access:** a private host runs `cloudflared`, with Cloudflare Access enforcing identity/policy in front of the private app. Do not assume this alone is compatible with a ChatGPT MCP client: verify both the Access login/service token and the application’s reader/writer bearer scheme. Keep the origin non-public and apply narrow identity/port policy.

Treat both as future design options. Do not publish a port, configure Cloudflare, or create a tunnel as part of normal local operations.
