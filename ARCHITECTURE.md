# Architecture

The app reads and writes live records in SQLite. It stores them in `personal-data/` by default, a private folder that Git ignores. Parquet files and the portable HTML overview are separate exports. Refresh each one when you need an updated copy.

```mermaid
flowchart TD
    A[Garmin API or local export] --> B[Importer and schema adapters]
    B --> C[Private data root]
    D[Workout narration and structured entries] --> C
    C --> E[SQLite event store]
    E --> F[Optional Parquet export]
    E --> G[Bounded analytics queries]
    G --> H[CLI, dashboards, and MCP]
```

Local queries and routine imports work without AI or GitHub Inbox. Both integrations start off. Each sends data to a different service if you enable it.

## Ingestion and normalized observations

Run `observatory import` with a ZIP archive, a directory or a supported file. The importer archives each input under its SHA-256 hash. It records the source and outcome for each file, then selects the FIT, JSON or CSV reader. It restricts ZIP paths, symlinks, nesting, individual file sizes and total expanded size. If the reader cannot map a row, the original stays in the archive and the import report lists the issue.

The sync process caches Garmin’s published Personal API schema locally for up to a day. It checks endpoint names and parameters before requesting one calendar day at a time. Each stream tracks its last successful day (the watermark). Sync resumes from that point and rechecks recent days for corrections.

The app reads activities one page at a time and queues the files. Later syncs retry activity details and original FIT downloads until the FIT reader succeeds. See [Garmin API notes](docs/GARMIN_API.md) for coverage and limits.

Each observation includes an ID, kind, metric, UTC event time, optional end time, value and unit, activity/device attribution, original timestamp text, timezone, granularity, basis, adapter metadata, availability time, and ingestion time. The provenance table links the row to the original file by hash and records its location within the source. Importing the same observation again can add sources without duplicating the reading.

## Store and snapshots

The default data root is `<checkout>/personal-data`, resolved from the installed project location rather than the process working directory. The editable install therefore uses the same root when invoked from another working directory. `HEALTH_DATA_DIR` or the global `--data-dir` option selects another root. The `personal-data/` directory is ignored in full by Git, and the root must have mode `0700`. It creates `raw/`, `db/`, `snapshots/`, `state/`, `backups/`, `logs/`, and `quarantine/` subdirectories with private modes.

SQLite stores observations, provenance, versioned user records, revisions, idempotency requests, jobs, sync watermarks/attempts, pending activities, file outcomes, and AI usage metadata.

A journal write and its idempotency receipt commit together. Each analytics request uses a SQLite read transaction. Write-ahead logging (WAL) lets a writer commit while an existing reader finishes. A later request sees the commit.

Imports and syncs can span multiple commits, so readers can see partial progress. Use job status and watermarks to judge coverage. The response field `as_of` describes query time.

The SQLite view `metric_values` combines imported observations and manual body measurements without copying either. Summaries seek one local day at a time using UTC boundaries. For each metric and unit, a daily summary takes precedence over its samples. The query stops at the requested row limit. Correlations omit ambiguous unit pairs.

Setup, restore and the explicit or scheduled `snapshot` command write versioned Parquet files. The application never reads these files to answer a live query. The exporter retains two versions and respects existing reader leases. See the [data dictionary](DATA_DICTIONARY.md#raw-files-and-snapshots) for the layout.

## Workout records and reconciliation

You can save the date, ordered exercises and source (Dot, Grok or manual) while you wait for the watch to sync. The journal looks for consecutive elliptical and treadmill recordings in either order. From the start of the first to the end of the second, the pair can span at most four hours. Check short recordings carefully.

The proposed workout starts when the first recording ends and stops when the second begins. Confirming the pair links the original note and creates its exercises and sets in one transaction. The app keeps sources and revisions, and distinguishes recorded times from inferred ones.

The app validates and versions each manual record, including session, exercise, set, marker, narration, body measurement, free-form health observation, and personal goal. Revisions retain operation, actor, receive time, and payload. Each write needs an idempotency key. Updates must name the expected revision. If someone has edited the record since then, the update fails.

The narration parser preserves the original user text and proposes supported exercise/set values. It uses deterministic patterns by default and returns clarification questions for unsupported or ambiguous lines. Explicit AI narration is an opt-in task that only receives the supplied narration text and returns a schema-validated draft.

Reconciliation compares manual work sets with imported activities, FIT set/lap/event markers, user-entered timestamped marker labels, pauses, and heart-rate samples. The preview classifies evidence as explicit, reviewed, ordered-set, activity-boundary, candidate, or unresolved and computes heart-rate summaries only for bounded intervals.

If the marker sequence, pauses or timestamps leave the order unclear, the preview leaves it unresolved. A reviewer confirms a proposed interval through a revision-checked write and records a reason. User marker labels appear in the timeline as context. They do not anchor an interval match unless the set record explicitly references a supported FIT set/lap marker.

The vívoactive 6 manual says the watch records a Strength activity, counts or allows editing of reps, and uses the lower button to finish a set and reach rest controls. The FIT adapter reads set-message timing when Garmin includes it. This project does not guarantee that every set will include complete markers or that auto-detected repetitions are accurate.

## Interfaces and integrations

- **CLI:** `python -m health_observatory` supports diagnostics, demo creation, Garmin sync/import, quality/status, user writes, backup/restore, scheduler management, and generic read/write operations.
- **Streamlit:** the dashboard binds to `127.0.0.1`, reads SQLite, and offers overview, sleep/recovery, cardiovascular, strength, workout explorer, longitudinal, goals, and administration/quality pages. Goal and set corrections use the same versioned operations as the CLI/MCP. It is not a public multi-user dashboard.
- **Local workout journal and offline overview:** when Streamlit is unavailable, the dashboard command serves a loopback-only journal with the same note review and explicit sync operations. The portable HTML overview reads SQLite and embeds its data and plotting code for offline viewing.
- **MCP:** stdio is read-only by default; `mcp --write` enables writes for a trusted local stdio client. HTTP mode binds to `127.0.0.1:8765`, requires two distinct bearer secrets of at least 32 characters, and assigns read/write roles. HTTP is not exposed to the LAN by this implementation.
- **GitHub Inbox:** when explicitly enabled, a poller accepts allowlisted JSON events from issues in a separately owned private personal repository, verifies the exact actor ID, processes the event locally, comments a receipt or rejection, and closes the issue. Inbox events cannot opt into AI narration.
- **AI providers:** optional BYOK OpenAI, Anthropic, or HTTPS-compatible endpoint. Only task input explicitly passed to the provider crosses the boundary. The integration records provider/model/task/token/cost metadata, not the supplied text.
- **Scheduler:** macOS `launchd` can run sync, inbox polling, snapshot, backup, dashboard, and HTTP MCP services. This is optional and local-only.

## Limits

This single-user app needs a local filesystem. It cannot serve as a clinical record or make medical decisions. Garmin can change API coverage, response schemas and archive formats. You may lose Personal API access or see partial syncs. Check coverage before interpreting trends. Sparse series can hide gaps, and correlations cannot establish cause. The app has no general adapters for other sources, automatic device mapping or remote deployment.

You must configure any hosted MCP server, Cloudflare Access policy or Secure MCP Tunnel yourself. ChatGPT supports custom MCP servers and private tunnels. Check [Dot instructions](DOT_INSTRUCTIONS.md) to verify whether Dot can use your connection.

## Dashboard delivery

The progress exporter reads the current revisions in a single SQLite read
transaction. It selects daily metrics, activity summaries, exercise sets and
goals. The local renderer embeds this snapshot in a standalone HTML page.

The optional phone relay encrypts a compressed snapshot on the Mac and
publishes the ciphertext to a Worker with KV storage. A separate private
GitHub repository can hold the first encrypted snapshot of each day. The
browser decrypts the response locally. When you submit a workout, the phone sends an encrypted draft with an event UUID. The Mac validates the draft and leaves it for review. See [the phone guide](docs/PHONE.md) for configuration.

The public demo is built independently by `portal.preview` in a fresh
temporary directory. It contains only synthetic observations and has no
relay, API credentials or account connection.
