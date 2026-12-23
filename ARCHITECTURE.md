# Architecture

SQLite serves all live queries and records all writes. Parquet and the portable HTML overview are independent local exports. The operational data root is private and defaults to the checkout's ignored `personal-data/` directory.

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

Optional AI and GitHub Inbox integrations are separate outbound boundaries. They are disabled unless explicitly configured. Neither participates in normal local reads or deterministic ingestion.

## Ingestion and normalized observations

`observatory import` accepts a ZIP, a directory, or a supported individual file. The importer archives each input by SHA-256, records source provenance and per-file outcomes, and dispatches by file type to FIT, JSON, and CSV adapters. ZIP traversal, symlinks, nesting, member size, and total expansion are bounded. Unknown schemas are not guessed; raw inputs remain archived and rejected or unmodeled rows appear in the import issues.

Garmin Personal API sync reads the published Personal API schema, caches it locally for up to a day, checks that endpoints and parameters are present, and processes one calendar day per request. Per-stream watermarks and an overlap window support restart and correction replay. Activities are paged into a pending-file list; each activity detail and original FIT download is retried by later syncs until a FIT parse succeeds. The exact stream and coverage limits are maintained in [Garmin API notes](docs/GARMIN_API.md).

Normalized observations carry an ID, kind, metric, UTC event time, optional end time, value and unit, activity/device attribution, original timestamp text, timezone, granularity, basis, adapter metadata, availability time, and ingestion time. Provenance links the normalized row back to a content-addressed raw blob and source locator. Duplicate inputs are idempotent at the observation level while provenance can record additional sources.

## Store and snapshots

The default data root is `<checkout>/personal-data`, resolved from the installed project location rather than the process working directory. The editable install therefore uses the same root when invoked from another working directory. `HEALTH_DATA_DIR` or the global `--data-dir` option selects another root. The `personal-data/` directory is ignored in full by Git, and the root must have mode `0700`. It creates `raw/`, `db/`, `snapshots/`, `state/`, `backups/`, `logs/`, and `quarantine/` subdirectories with private modes.

SQLite stores observations, provenance, versioned user records, revisions, idempotency requests, jobs, sync watermarks/attempts, pending activities, file outcomes, and AI usage metadata. A journal write and its idempotency receipt commit together. Each analytics request uses a SQLite read transaction. WAL lets a writer commit while an existing reader finishes. A later request sees the commit. Imports and syncs can span multiple commits, so readers can see partial progress. Use job status and watermarks to judge coverage. The response field `as_of` describes query time.

The SQLite view `metric_values` combines imported observations and manual body measurements without copying either. Summaries seek one local day at a time using UTC boundaries. For each metric and unit, a daily summary takes precedence over its samples. The query stops at the requested row limit. Correlations omit ambiguous unit pairs.

Setup, restore and the explicit or scheduled `snapshot` command write versioned Parquet files. The application never reads these files to answer a live query. The exporter retains two versions and respects existing reader leases. See the [data dictionary](DATA_DICTIONARY.md#raw-files-and-snapshots) for the layout.

## Workout records and reconciliation

The local workout journal accepts a date, an ordered exercise note, and its source (Dot, Grok, or manual). It can retain the note while waiting for the watch. Candidate visits use consecutive elliptical and treadmill recordings in either order, up to four hours apart including the recorded activities. The earlier recording is the warmup, and the inner boundaries delimit the exercise window. A short machine duration is a cue for review. Confirming the selected pair links the original note and creates the reported exercises and sets in one transaction. Sources, revisions, and the distinction between observed and inferred timing are retained.

Manual workout entries are validated, versioned records: session, exercise, set, marker, narration, body measurement, free-form health observation, and personal goal. Revisions retain operation, actor, receive time, and payload. Each write needs an idempotency key. Updates use an expected revision so stale corrections fail instead of overwriting newer data.

The narration parser preserves the original user text and proposes supported exercise/set values. It uses deterministic patterns by default and returns clarification questions for unsupported or ambiguous lines. Explicit AI narration is an opt-in task that only receives the supplied narration text and returns a schema-validated draft.

Reconciliation compares manual work sets with imported activities, FIT set/lap/event markers, user-entered timestamped marker labels, pauses, and heart-rate samples. It returns explicit, reviewed, ordered-set, activity-boundary, candidate, or unresolved evidence and computes heart-rate summaries only for bounded intervals. Set chronology is not asserted if marker sequence, pause, or timing evidence is insufficient. A reviewer confirms a proposed interval through a revision-checked write and records a reason. User marker labels appear in the timeline as context; they do not anchor an interval match unless the set record explicitly references a supported FIT set/lap marker.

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

The application is designed for one user and a local filesystem. It is not a multi-user service, clinical record, or medical decision engine. Garmin API coverage and response schemas can change; sync can be partial, and personal API access can be unavailable. Historical archive formats can vary. Analytics are descriptive, correlation is not causal inference, and sparse time series can understate missingness. Non-Garmin sources, automatic device-to-record mapping, and remote deployment are not implemented as general adapters.

ChatGPT custom MCP servers and Secure MCP Tunnel are documented platform capabilities; this repository does not configure a hosted MCP server, Cloudflare Access, or a Secure MCP Tunnel. ChatGPT Dot documentation describes shared plugins but does not explicitly establish this custom server/tunnel as a supported Dot workflow. See [Dot instructions](DOT_INSTRUCTIONS.md) before connecting it.

## Dashboard delivery

The progress exporter reads the current revisions in a single SQLite read
transaction. It selects daily metrics, activity summaries, exercise sets and
goals. The local renderer embeds this snapshot in a standalone HTML page.
The optional phone relay encrypts a compressed snapshot on the Mac and
publishes the ciphertext to a Worker with KV storage. A separate private
GitHub repository can hold the first encrypted snapshot of each day. The
browser decrypts the response locally. The reverse path accepts encrypted
workout drafts with an event UUID, validates them locally and leaves them for
review. See [the phone guide](docs/PHONE.md) for configuration.

The public demo is built independently by `portal.preview` in a fresh
temporary directory. It contains only synthetic observations and has no
relay, API credentials or account connection.
