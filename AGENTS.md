# Repository guidance

Health Observatory stores sensitive fitness data. Keep code and docs aligned with the implementation and maintain the user’s local-first boundary.

## Project map

- `health_observatory/ingest.py`, `normalize.py`, and `garmin.py` import archives, decode FIT/JSON/CSV, normalize supported observations, and sync Garmin streams; `authcheck.py` validates a Garmin credential without persisting the exchanged token.
- `store.py` owns the private data root, SQLite event store, Parquet snapshots, and versioned records.
- `analytics.py` provides bounded read queries; `workouts.py` validates writes, tracks revisions, parses narration, and previews workout reconciliation.
- `cli.py` exposes local operations; `dashboard.py` serves the local Streamlit view; `mcp_server.py` exposes MCP tools.
- `inbox.py` is an optional GitHub Issues event inbox. `providers.py` is an optional BYOK AI boundary. `demo.py` creates a separate synthetic data root and `dashboard_helpers.py` contains pure dashboard calculations.
- `README.md`, `ARCHITECTURE.md`, `DATA_DICTIONARY.md`, `SECURITY.md`, `DOT_INSTRUCTIONS.md`, and `docs/OPERATIONS.md` describe the product and operator workflows. `docs/GARMIN_API.md` owns detailed Garmin API contract notes.

## Data and privacy rules

- Never add a real Garmin export, FIT file, database, snapshot, log, token, API key, or user-specific health value to tracked source files, examples, or fixtures. Operational data belongs only in the private, ignored data root or an explicit private override. Use synthetic data and the isolated `demo` command.
- Keep operational data under the private `<checkout>/personal-data` root by default; the entire directory is ignored by Git. Preserve private filesystem permissions. Explicit `HEALTH_DATA_DIR` and `--data-dir` overrides are allowed. Keep demo and restore destinations separate from the live root.
- Keep remote AI and GitHub inbox integration disabled unless the user explicitly enables them. Do not imply that a local-only operation sends data externally.
- Do not log provider request bodies, raw issue bodies, credential values, or Pydantic input excerpts. Add only the minimum operational detail needed to diagnose errors.
- Treat GitHub Inbox, Garmin, OpenAI/Anthropic, Cloudflare, and ChatGPT Dot as distinct trust boundaries; document exactly what each path sends and when.
- Do not deploy, publish, push, or send data to another service unless the user explicitly asks. Do not use personal data for demos.

## Implementation invariants

- Validate all writes with strict Pydantic models. Timestamps require explicit offsets and are normalized to UTC; use `HEALTH_TIMEZONE` only for local-calendar reporting.
- Preserve original blobs and provenance. Unknown data should remain archived and produce an issue; do not silently invent a metric mapping.
- Keep writes idempotent and versioned. Corrections must use the expected revision, and a reviewed interval must preserve its reason.
- Keep MCP read-only by default. Do not weaken write authorization or bind network services to public interfaces by default.
- Maintain a visible synthetic-data marker and keep synthetic demo content separate from personal data.
- Treat workout chronology and FIT markers as evidence with uncertainty. Never convert candidate intervals into confirmed intervals without an explicit user review or clear recorded marker.
- Preserve existing docs ownership. Add Garmin API contract details to `docs/GARMIN_API.md` rather than duplicating them here.

## Local development

Install with `uv sync`. Run `uv run python -m health_observatory doctor` for dependency and encryption diagnostics. Use the isolated demo for UI and query work. Do not run tests, modify operational data, or make networked calls unless the user asks for that verification or the implementation requires a documented integration check.
