# Local setup and usage

## Get started

Install Python 3.11 to 3.13 and [uv](https://docs.astral.sh/uv/) 0.12.16. Run these commands from the project folder.

```sh
uv sync
uv run python -m health_observatory doctor
```

By default, the app stores your records in `<checkout>/personal-data`. Git ignores the entire `personal-data/` folder. Because `uv sync` installs the project in editable mode, `observatory` uses that same folder even when you run it elsewhere. Set `HEALTH_DATA_DIR` or pass `--data-dir` to choose another folder. The folder must have mode `0700`.

```sh
uv run python -m health_observatory setup
export OBS_DATA="${HEALTH_DATA_DIR:-$PWD/personal-data}"
```

`setup` creates the SQLite database, raw archive, versioned Parquet snapshots, state, logs, quarantine, and backup directories. It does not create or import sample personal data.

### Try the dashboard with sample data

Choose a new folder for the demo. **Never point the demo command at your personal data folder.**

```sh
export DEMO_DATA="$PWD/.runtime/demo"
uv run python -m health_observatory demo "$DEMO_DATA"
uv run python -m health_observatory --data-dir "$DEMO_DATA" dashboard
```

Open [the dashboard](http://127.0.0.1:8501). It listens on `127.0.0.1` by default. Look for the synthetic data label. The demo stays in `.runtime/`, which Git ignores.

From another folder, use `uv run --project /path/to/health-observatory observatory status` to run the editable install. It still uses that checkout’s default data folder.

## Import and sync

Garmin exports and Personal API updates go into the same local database. The journal compares the first and last machine recordings with your ordered exercise note from Dot or Grok. See [how to verify the backfill](OPERATIONS.md#verify-the-backfill) for results and the next live checks.

On the Mac, double-click [Workout.command](../scripts/Workout.command) in Finder to open the dashboard. The terminal equivalent is `.venv/bin/python -m health_observatory dashboard`. Without Streamlit, the command starts a lightweight local workout journal. Open the portable history at `personal-data/exports/overview.html` to browse the charts without starting a server. Regenerate that file after a sync with `.venv/bin/python -m health_observatory export-overview`.

### Import a ZIP file

Request a full Garmin account export in the [Garmin Data Management Center](https://www.garmin.com/en-IN/account/datamanagement/). Garmin sends a download link by email. Its [support page](https://support.garmin.com/en-IN/?=&faq=W1TvTPW8JZ6LfJSfK512Q8) says this usually takes about 48 hours and can take up to 30 days. Pass the downloaded ZIP directly to the importer from a private location outside the active data root.

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" import /path/to/garmin-export.zip
uv run python -m health_observatory --data-dir "$OBS_DATA" quality
```

### Sync with the Garmin Personal API

Enter the key at the prompt so it stays hidden. Check access, then run the sync.

```sh
uv run python -m health_observatory credential garmin
uv run python -m health_observatory auth-check --check-read
uv run python -m health_observatory --data-dir "$OBS_DATA" sync
uv run python -m health_observatory --data-dir "$OBS_DATA" status
```

On macOS, `credential` saves secrets in Keychain. `auth-check` forces a fresh token exchange. Add `--check-read` to call the activities endpoint with a one-item limit. It reports status only, does not persist the exchanged token, and does not write health data.

You can also supply Garmin credentials through `GARMIN_API_KEY` or `GARMIN_CONNECT_API_KEY`. The application can read either variable from the environment or read the matching assignment literally from a local `.env` file without evaluating it as shell code. Other credentials use their matching environment variable on non-macOS platforms. See [Garmin API notes](GARMIN_API.md) for stream coverage and access constraints.

Live queries see committed changes immediately. Check `status` for sync progress. **If you consume Parquet files**, run `snapshot` to refresh them after writes, imports or syncs. Existing schedules still work. Run `export-overview` separately to refresh the portable HTML report.

### Check sync progress and refresh exports

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" doctor
uv run python -m health_observatory --data-dir "$OBS_DATA" quality
uv run python -m health_observatory --data-dir "$OBS_DATA" poll
uv run python -m health_observatory --data-dir "$OBS_DATA" snapshot
uv run python -m health_observatory --data-dir "$OBS_DATA" backup
```

- `poll` queues a Garmin sync and runs the worker. It exits with a nonzero status if the job fails or finishes only partly.
- `worker` runs queued sync jobs until the queue is empty.
- `quality` reports coverage, gaps and what happened to each file.
- `status` shows recent jobs, the last sync point for each stream (its watermark) and pending activity downloads.

## Record a workout

Choose the workout date and source (Dot or Grok). Paste the exercises in order and save the note. You can do this before the watch syncs. The [note guide](../DOT_INSTRUCTIONS.md) covers exercise names, sets, reps, loads and timed holds.

Open **Pending review** to return to that date. Check the exercises and select the matching warmup and cooldown before confirming. The journal orders recordings by time, so the treadmill can come first. If a recording is missing, leave the note pending.

### Enter sets from the command line

Use JSON objects and include the UTC offset in each timestamp. Give each write a unique idempotency key. Repeating the same operation and payload with that key returns the original result. The app rejects a changed request with the same key. Save the session and exercise IDs and substitute them in the later commands.

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" write start_workout_session \
  --key workout-2026-12-10 \
  --payload '{"at":"2026-12-10T18:00:00+05:30","name":"Gym session","zone":"Asia/Kolkata"}'

uv run python -m health_observatory --data-dir "$OBS_DATA" write record_exercise \
  --key workout-2026-12-10-deadlift \
  --payload '{"session":"<session-id>","name":"deadlift","phase":"work","order":1}'

uv run python -m health_observatory --data-dir "$OBS_DATA" write record_exercise_set \
  --key workout-2026-12-10-deadlift-set-1 \
  --payload '{"session":"<session-id>","exercise":"<exercise-id>","order":1,"reps":8,"kg":60,"convention":"total"}'

uv run python -m health_observatory --data-dir "$OBS_DATA" read get_workout_session \
  --payload '{"session":"<session-id>"}'
```

Set load conventions explicitly: `total`, `per_dumbbell`, `machine`, `bodyweight`, `assisted`, or `unspecified`. The narration parser supports simple entries such as `deadlift 3x8 at 60 kg total; dumbbell press 3x10 at 12 kg per dumbbell; dead hang 35 seconds`. It saves the original text and a validated draft; ambiguous lines return questions for review. External AI is not used by default.

### Optional AI tasks

Other AI tasks accept only an excerpt piped on standard input and require the explicit `--allow-external` flag, `HEALTH_AI_ENABLED=1`, a configured provider credential, and a task-specific model:

```sh
cat /path/to/reviewed-excerpt.txt | uv run python -m health_observatory \
  --data-dir "$OBS_DATA" ai weekly --allow-external
```

The excerpt limit is 8,000 characters. Review and minimize it before sending it to a provider. Available tasks are `narration`, `normalization`, `ambiguity`, `interpretation`, `weekly`, and `monthly`.

### Check set times on a vívoactive 6

For the Garmin vívoactive 6, the official [strength training manual](https://www8.garmin.com/manuals/webhelp/GUID-8C2C402F-55AC-431F-9CF2-1442B89CE149/EN-US/GUID-49D892BF-429E-454D-B0C6-D4AE07E9D4A0.html) describes starting a Strength activity and pressing the lower button to finish a set. The watch then shows reps and rest controls. The importer reads FIT set, lap, event, and heart-rate messages when available. Use [Operations](OPERATIONS.md) to review timing evidence and confirm or correct intervals.

## MCP and ChatGPT

The MCP server exposes read and write tools. Local stdio is read-only unless started with `mcp --write`. HTTP mode binds only to `127.0.0.1:8765` and requires separate reader and writer bearer tokens, each at least 32 characters. Start with read-only access.

For local Codex, replace both paths in the [Codex MCP example](../codex-mcp.toml) with absolute paths. Merge the server table into `~/.codex/config.toml`. The example leaves writes off. Codex desktop, CLI and IDE share this configuration.

ChatGPT web needs a custom MCP plugin. It cannot read the Codex file. [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) uses an outbound connection so the server can stay private.

Dot can use supported ChatGPT plugins. Check this particular connection in Dot before relying on it. Follow the [sample read and write checks](../DOT_INSTRUCTIONS.md#safe-pilot-sequence). Start with read-only access and keep personal data out of the test.
