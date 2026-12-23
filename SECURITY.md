# Security and privacy

Health Observatory is designed for one user on a private local machine. Its protection depends on keeping the operational data root, credentials, and any cloud connections within the user’s intended trust boundary.

## Local data controls

- The default data root is the private `<checkout>/personal-data` directory, anchored to the installed project location so an editable install can be invoked from another working directory. `--data-dir` and `HEALTH_DATA_DIR` are supported overrides.
- The store requires the data root to have mode `0700`; newly created subdirectories use mode `0700`, and new files inherit a restrictive `umask` of `077`. Existing child directories and files are not recursively audited or repaired, so inspect permissions when reusing a data root. Filesystem permissions are not encryption.
- On macOS, enable FileVault for the disk. `doctor` reports FileVault status when available; it does not enable it or prove all backups are encrypted.
- Raw imports are immutable, content-addressed by SHA-256, and read-only. SQLite, Parquet snapshots, logs, and raw blobs remain in the selected private root.
- The entire `personal-data/` root is ignored by Git. Keep it out of cloud-synced folders, shared volumes, and screenshots. Git ignore rules are a convenience, not a security boundary; never force-add private data to source control.

## Credentials and encrypted backups

On macOS, `credential <name>` prompts without echo and stores secrets in the native Keychain. The supported names are `garmin`, `backup`, `mcp_read`, `mcp_write`, `openai`, `anthropic`, and `compatible`. On non-macOS platforms, set the matching environment variables instead. Garmin also accepts `GARMIN_CONNECT_API_KEY`. Its local credential reader can parse the two documented Garmin assignments literally from `.env`; it does not evaluate or source the file. Keep `.env` ignored and owner-readable only. Do not put secrets in source files, command-line arguments, MCP config, or chat messages.

The `.hobs` backup is encrypted with AES-256-GCM and a key derived from a user passphrase by Scrypt. The passphrase must be at least 12 characters. Backups contain the SQLite database, raw content blobs, and selected local state. Restore checks authenticated encryption, archive paths, raw blob checksums, and SQLite integrity, then rebuilds a snapshot in a new destination. Store backup files separately from the primary disk; a local backup on the same disk is not disaster recovery.

## Explicit external transfer

| Boundary | Default | Data that crosses it when enabled |
| --- | --- | --- |
| Garmin Personal API | No sync until credential and command/scheduler setup | Token exchange; with `auth-check --check-read`, a one-item activity-list read; sync sends dates/stream identifiers and stores Garmin responses needed for sync. |
| GitHub Inbox | `HEALTH_INBOX_ENABLED=0` | User-submitted event JSON in a separate private personal repository, plus receipt/rejection comments and issue state updates. |
| AI provider | `HEALTH_AI_ENABLED=0` | Only the text/excerpt explicitly supplied to a task; provider/model/token/cost metadata is logged locally. |
| ChatGPT custom MCP / Dot | Not configured by the application | Any selected health data returned to the connected assistant and retained under its product/workspace controls. |
| Backup destination | Local backup command only | Encrypted archive written to the selected data root's `backups/` directory. |

The GitHub Inbox requires both a separate private personal repository and `HEALTH_INBOX_ENABLED=1`. `HEALTH_GH` must point to a wrapper that selects the operator's personal GitHub CLI authentication; the poller also checks that `gh api user` matches the configured owner. The event body can contain workout timestamps, names, sets, and free text. Treat a private repository as a cloud copy, use the minimum event content, and keep inbox AI opt-in forbidden. The application does not create the repository or enable consent for the user.

AI is BYOK and requires local disclosure opt-in, a provider credential, and a model selected for the requested task. Do not pass an entire database or export; supply only the excerpt needed. Provider retention, data location, and training behavior are governed by the selected provider/account configuration, not by this repository.

ChatGPT Dot uses connected plugins within their permissions. OpenAI documents that Dot and ChatGPT share plugin permissions and that Dot can retain context from conversations and plugins. Disconnecting a plugin stops new access but does not erase information already retained by Dot. Personal-plan model-improvement controls and Business/Enterprise/Edu defaults differ. Review current [Dot privacy guidance](https://help.openai.com/en/articles/20001529-dots-privacy-security-and-safety-faqs) before connecting health data. Secure MCP Tunnel keeps a private MCP server off the public internet, but it does not eliminate the separate data-processing boundary to ChatGPT.

## MCP boundary

Local stdio MCP exposes read tools by default; local writes require the explicit `--write` flag. HTTP MCP binds to loopback only. It rejects missing/invalid authorization, uses distinct read and write bearer tokens of at least 32 characters, and does not expose a public listener. Keep both tokens out of connector instructions and logs. Use a read token for initial tool discovery and pilot work.

ChatGPT web does not read local Codex MCP configuration. The supported route for a private service is to connect through a properly authorized custom MCP plugin and, if available to the account/workspace, OpenAI Secure MCP Tunnel. Verify the specific Dot workflow as described in [DOT_INSTRUCTIONS.md](DOT_INSTRUCTIONS.md); the general custom MCP docs do not explicitly confirm that this project's private tunnel works inside Dot.

## Hosting a full backend

The optional phone relay below serves encrypted snapshots. Hosting the database or MCP server remotely requires a separate security review.

1. Use a dedicated single-user host with encrypted storage at rest and app-level encrypted backups. Restrict SSH, require MFA for administrative access, and keep host credentials outside the app.
2. Keep the MCP and dashboard listeners bound to loopback/private interfaces. Use a private network or a private origin reachable only through a connector; do not port-forward the database or raw directory.
3. If using Cloudflare, place an explicit deny-by-default Access policy in front of a private host and connect with Cloudflare Tunnel or a private network route. Cloudflare documents an outbound tunnel and Access policy model for private web applications. For MCP clients, confirm the client can supply the required Access authentication and the app's distinct read/write bearer authorization.
4. Prefer OpenAI Secure MCP Tunnel for ChatGPT MCP when the account has tunnel access: its official design has `tunnel-client` initiate outbound HTTPS and forward requests to a local/private MCP server without opening inbound ports. This is a product/network transport, not encryption-at-rest or a substitute for server authentication.
5. Test with synthetic records, prove read/write role separation, inspect access logs for accidental payloads, verify key rotation and backup restore, and document a revocation path before connecting live data.

See [Cloudflare's private web application guide](https://developers.cloudflare.com/cloudflare-one/setup/secure-private-apps/private-web-app/), [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels), and [Operations](docs/OPERATIONS.md). These are future architecture options, not features configured by this codebase.

## Optional phone relay

The protected deployment is separate from the legacy GitHub Issues inbox.
The Mac compresses a summary of dates and daily metrics, activity names and
times, session exercises, sets, normalized rep ranges, goals, and sync status.
Free-text narration, unstructured notes, IDs and raw sensor streams stay on the
Mac. Names and goal labels may themselves be sensitive. A phone form encrypts
submitted text and drafts before sending them to Cloudflare KV. The Mac imports
notes with stable event IDs, then deletes queued envelopes after local commit.
Cloudflare handles bearer authentication, encrypted bytes, sizes and access
metadata. GitHub gets an encrypted daily snapshot. Neither service needs the
decryption key. The dashboard delivery origin must still be trusted to serve
unaltered JavaScript. Avoid third-party scripts and shared devices.

A random 256-bit pairing secret derives independent phone authorization and
AES-GCM keys via HKDF-SHA256. Each envelope uses a fresh 96-bit nonce and
authenticates its purpose including the note UUID. A separate Mac bearer
credential controls publication and inbox polling. Only token fingerprints
are in the Worker. Pairing is application-level authentication, not Cloudflare
Access or MCP authorization. Cloud storage does not replace local backups.
See [deployment and review](docs/PHONE.md).
