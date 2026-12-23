# Health Observatory

Health Observatory is a local-first Garmin and strength-training journal. It imports Garmin history, syncs supported Garmin Connect Personal API streams, keeps user-entered workout records with revision history, and serves the CLI, dashboards and MCP tools from the same SQLite database.

The normal data path stays on the Mac. The application does not ship, publish, or deploy itself. Garmin sync, the optional GitHub inbox, and optional AI calls do contact external services; each requires an explicit setup step. See [Security](SECURITY.md) before connecting a cloud assistant.

## Get started

Use Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/). From the project directory:

```sh
uv sync
uv run python -m health_observatory doctor
```

The default private data root is `<checkout>/personal-data`, anchored to the installed project location rather than the current working directory. `uv sync` installs the project in editable mode, so the installed `observatory` command continues to use this checkout's data root when invoked from another directory. The whole `personal-data/` root is ignored by Git. The data root must have mode `0700`. Set `HEALTH_DATA_DIR` or pass `--data-dir` to select a different root.

```sh
uv run python -m health_observatory setup
export OBS_DATA="${HEALTH_DATA_DIR:-$PWD/personal-data}"
```

`setup` creates the SQLite database, raw archive, versioned Parquet snapshots, state, logs, quarantine, and backup directories. It does not create or import sample personal data.

To see the dashboard with isolated example data, create a new synthetic-only directory:

```sh
export DEMO_DATA="$PWD/.runtime/demo"
uv run python -m health_observatory demo "$DEMO_DATA"
uv run python -m health_observatory --data-dir "$DEMO_DATA" dashboard
```

The demo is labelled synthetic and stays in the ignored `.runtime/` scratch area, separate from the default live root. Do not point the demo command at the live data directory. The dashboard binds to `127.0.0.1` by default. From another working directory, invoke the editable install through its project environment, for example `uv run --project /path/to/health-observatory observatory status`; the default root still belongs to that checkout.

## Import and sync

**Local version, 11 December 2026.** The historical import and Garmin API use the same project-local store. The workout journal finds candidate sessions from the watch's first and last machine recordings and accepts an ordered exercise note from Dot or Grok. The [operations tracker](docs/OPERATIONS.md#garmin-backfill-status) records verification and the next live checks.

On the Mac, double-click [Workout.command](scripts/Workout.command) in Finder to open the dashboard. The terminal equivalent is `.venv/bin/python -m health_observatory dashboard`. Without Streamlit, the command starts a lightweight local workout journal. Open the portable history at `personal-data/exports/overview.html` to browse the charts without starting a server. Regenerate that file after a sync with `.venv/bin/python -m health_observatory export-overview`.

For the manual history import, request a full Garmin account export in the [Garmin Data Management Center](https://www.garmin.com/en-IN/account/datamanagement/). Garmin sends a download link by email; its [support page](https://support.garmin.com/en-IN/?=&faq=W1TvTPW8JZ6LfJSfK512Q8) says this usually takes about 48 hours and can take up to 30 days. Pass the downloaded ZIP directly to the importer from a private location outside the active data root.

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" import /path/to/garmin-export.zip
uv run python -m health_observatory --data-dir "$OBS_DATA" quality
```

For ongoing Personal API sync, configure the key interactively so it is not echoed in the terminal, then run sync:

```sh
uv run python -m health_observatory credential garmin
uv run python -m health_observatory auth-check --check-read
uv run python -m health_observatory --data-dir "$OBS_DATA" sync
uv run python -m health_observatory --data-dir "$OBS_DATA" status
```

On macOS, credentials entered through `credential` are stored in Keychain. `auth-check` forces a fresh token exchange; `--check-read` additionally calls the activities endpoint with a one-item limit. It reports status only, does not persist the exchanged token, and does not write health data. Garmin credentials may also be supplied through `GARMIN_API_KEY` or `GARMIN_CONNECT_API_KEY`; the application can read either variable from the environment or read the matching assignment literally from a local `.env` file without evaluating it as shell code. Other credentials use their matching environment variable on non-macOS platforms. See [Garmin API notes](docs/GARMIN_API.md) for stream coverage and access constraints.

Live queries see committed changes immediately. Check `status` for sync progress. **If you consume Parquet files**, run `snapshot` to refresh them after writes, imports or syncs. Existing schedules still work. Run `export-overview` separately to refresh the portable HTML report.

Useful operational commands:

```sh
uv run python -m health_observatory --data-dir "$OBS_DATA" doctor
uv run python -m health_observatory --data-dir "$OBS_DATA" quality
uv run python -m health_observatory --data-dir "$OBS_DATA" poll
uv run python -m health_observatory --data-dir "$OBS_DATA" snapshot
uv run python -m health_observatory --data-dir "$OBS_DATA" backup
```

`poll` queues a Garmin sync and runs the worker; it returns a nonzero exit status when the job is partial or failed. `worker` drains queued sync jobs. `quality` reports coverage, gaps, and file outcomes; `status` reports recent jobs, watermarks, and pending activity downloads.

## Record a workout

In the workout log, choose the date, select Dot or Grok, and paste the exercises in the order performed. You can save a note before the watch syncs. Use **Pending review** to reopen its date even if Garmin has no recordings yet. Review the proposed exercises, select the matching warmup and cooldown, and confirm the session. Chronology determines which machine came first, including visits that began on the treadmill. When either recording is missing, the note stays available for later review. The [note guide](DOT_INSTRUCTIONS.md) gives the supported format for names, sets, reps, loads, and timed holds.

The CLI accepts JSON objects and requires an idempotency key for each write. Use offset-aware timestamps. Save the returned session and exercise IDs for follow-up calls. Reusing the same key with the same operation and payload returns the prior result; reusing it with different input is rejected.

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

Other AI tasks accept only an excerpt piped on standard input and require the explicit `--allow-external` flag, `HEALTH_AI_ENABLED=1`, a configured provider credential, and a task-specific model:

```sh
cat /path/to/reviewed-excerpt.txt | uv run python -m health_observatory \
  --data-dir "$OBS_DATA" ai weekly --allow-external
```

The excerpt limit is 8,000 characters. Review and minimize it before sending it to a provider. Available tasks are `narration`, `normalization`, `ambiguity`, `interpretation`, `weekly`, and `monthly`.

For the Garmin vívoactive 6, the official [strength training manual](https://www8.garmin.com/manuals/webhelp/GUID-8C2C402F-55AC-431F-9CF2-1442B89CE149/EN-US/GUID-49D892BF-429E-454D-B0C6-D4AE07E9D4A0.html) describes starting a Strength activity and pressing the lower button to finish a set; the watch then shows reps and rest controls. The importer reads FIT set, lap, event, and heart-rate messages when available. Use [Operations](docs/OPERATIONS.md) to review timing evidence and confirm or correct intervals.

## MCP and ChatGPT

The MCP server exposes read and write tools. Local stdio is read-only unless started with `mcp --write`. HTTP mode binds only to `127.0.0.1:8765` and requires separate reader and writer bearer tokens, each at least 32 characters. Start with read-only access.

The [Codex MCP example](codex-mcp.toml) is a template: replace its paths with local absolute paths and merge the server table into `~/.codex/config.toml`. It intentionally does not enable stdio writes. Codex desktop, CLI, and IDE share their MCP configuration; ChatGPT web uses a custom MCP plugin and does not read local Codex config. For a private HTTP MCP server, OpenAI documents [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels), which keeps the server private and uses an outbound tunnel client.

ChatGPT Dot documentation says Dots can use existing plugins connected in ChatGPT. It does not explicitly document this project’s custom MCP server or Secure MCP Tunnel as a supported Dot workflow. Follow [Dot instructions](DOT_INSTRUCTIONS.md) and verify the connection with synthetic, read-only data before giving it access to a live store.

## Project guide

| Document | Purpose |
| --- | --- |
| [Architecture](ARCHITECTURE.md) | Components, data flow, and current boundaries |
| [Data dictionary](DATA_DICTIONARY.md) | Observation, workout, and sync schemas |
| [Operations](docs/OPERATIONS.md) | Import, sync, workout review, backups, recovery, and future hosting |
| [Security](SECURITY.md) | Local protections, explicit external transfer, and threat boundaries |
| [Dot instructions](DOT_INSTRUCTIONS.md) | Cautious ChatGPT Dot workflow and support caveats |
| [Agent guidance](AGENTS.md) | Rules for future repository work |
| [Garmin API notes](docs/GARMIN_API.md) | Garmin Personal API adapter details |

## Current limits

This is a personal observatory, not a clinical system. Garmin data shape and access can change; unsupported rows are retained as raw input and reported as issues instead of being guessed into metrics. Correlations are descriptive, daily means may hide within-day variation, and strength reconciliation reports candidates when timing evidence is incomplete. No automatic rep, load, diagnosis, or training recommendation is inferred from heart-rate data.

## Mobile dashboard

See [Phone dashboard and workout chat](docs/PHONE.md) for the standalone
design preview, local progress export, optional encrypted sync and deployment
checks. The phone form queues drafts. Confirming workout markers still happens
in the local journal.
