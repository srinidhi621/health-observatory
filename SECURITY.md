# Security and privacy

Health Observatory is for one person using a private computer. Protect the data folder, credentials and backups. Before connecting a service, check what it receives and who can access it.

## Local data controls

- The app finds `<checkout>/personal-data` from the installed project, even if you run the editable install from another folder. Use `--data-dir` or `HEALTH_DATA_DIR` to change it.
- The data folder must have mode `0700`. The app creates subfolders with mode `0700` and uses a `umask` of `077` for new files. Check existing files and subfolders yourself. The app does not recursively check or repair permissions.
- File permissions alone leave the disk unencrypted. On macOS, enable FileVault. When available, `doctor` reports its status. You still need to enable it yourself and check backup encryption separately.
- The app keeps SQLite, Parquet snapshots, logs and raw files in the selected folder. Each raw import is read-only and immutable. Its SHA-256 hash identifies the content.
- Git ignores all of `personal-data/`, but you can override that protection. Never force-add private data. Keep it out of shared volumes, cloud sync folders and screenshots.

## Credentials and encrypted backups

Keep secrets out of source files, command arguments, MCP configuration and chat.

On macOS, `credential <name>` prompts without echo and stores secrets in the native Keychain. The supported names are `garmin`, `backup`, `mcp_read`, `mcp_write`, `openai`, `anthropic`, and `compatible`. On non-macOS platforms, set the matching environment variables instead.

Garmin also accepts `GARMIN_CONNECT_API_KEY`. Its local credential reader can parse the two documented Garmin assignments literally from `.env`. It does not evaluate or source the file. Keep `.env` ignored and owner-readable only.

Choose a passphrase of at least 12 characters. The backup command uses Scrypt to derive a key from it and AES-256-GCM to encrypt the `.hobs` archive. The archive contains SQLite, raw files and selected local state. Store a copy on a separate disk so you can recover from drive failure.

During restore, the app verifies authenticated encryption, archive paths, raw file checksums and SQLite integrity. It then rebuilds a snapshot in a new destination.

## Explicit external transfer

| Boundary | Default | Data that crosses it when enabled |
| --- | --- | --- |
| Garmin Personal API | No sync until credential and command/scheduler setup | Token exchange; with `auth-check --check-read`, a one-item activity-list read; sync sends dates/stream identifiers and stores Garmin responses needed for sync. |
| GitHub Inbox | `HEALTH_INBOX_ENABLED=0` | User-submitted event JSON in a separate private personal repository, plus receipt/rejection comments and issue state updates. |
| AI provider | `HEALTH_AI_ENABLED=0` | Only the text/excerpt explicitly supplied to a task; provider/model/token/cost metadata is logged locally. |
| ChatGPT custom MCP / Dot | Not configured by the application | Any selected health data returned to the connected assistant and retained under its product/workspace controls. |
| Backup destination | Local backup command only | Encrypted archive written to the selected data root's `backups/` directory. |

The GitHub Inbox requires both a separate private personal repository and `HEALTH_INBOX_ENABLED=1`. `HEALTH_GH` must point to a wrapper that selects your personal GitHub CLI account. The poller checks that `gh api user` matches the configured owner.

The event body can contain workout timestamps, names, sets, and free text. Even a private repository holds a cloud copy. Send only the fields you need. Inbox events cannot opt into AI processing. The application does not create the repository or enable consent for the user.

To use an AI provider, explicitly allow the transfer locally, supply your own provider key and choose a model for the task. Send only the required excerpt. Never send the whole database or export. Check your provider and account settings for retention, storage location and model training.

ChatGPT Dot uses connected plugins within their permissions. OpenAI documents that Dot and ChatGPT share plugin permissions and that Dot can retain context from conversations and plugins. Disconnecting a plugin stops new access but does not erase information already retained by Dot. Personal-plan model-improvement controls and Business/Enterprise/Edu defaults differ. Review current [Dot privacy guidance](https://help.openai.com/en/articles/20001529-dots-privacy-security-and-safety-faqs) before connecting health data. Secure MCP Tunnel keeps a private MCP server off the public internet, but it does not eliminate the separate data-processing boundary to ChatGPT.

## MCP boundary

Local stdio MCP lists tools for both roles. The server rejects writes unless you start it with `--write`. HTTP MCP listens only on loopback and rejects missing or invalid credentials. Configure distinct reader and writer bearer tokens of at least 32 characters each. Keep both out of connector instructions and logs. Use the reader token for discovery and initial tests.

ChatGPT web cannot read the local Codex configuration. Use an authorized custom MCP plugin with a private connection such as OpenAI Secure MCP Tunnel, if your account or workspace allows it. Test Dot separately using [DOT_INSTRUCTIONS.md](DOT_INSTRUCTIONS.md). Support for a custom server in ChatGPT does not establish that Dot can use it.

## Hosting a full backend

The optional phone relay below serves encrypted snapshots. Hosting the database or MCP server remotely requires a separate security review.

1. Use a dedicated single-user host with encrypted storage at rest and app-level encrypted backups. Restrict SSH, require MFA for administrative access, and keep host credentials outside the app.
2. Keep the MCP and dashboard listeners bound to loopback/private interfaces. Use a private network or a private origin reachable only through a connector; do not port-forward the database or raw directory.
3. If using Cloudflare, place an explicit deny-by-default Access policy in front of a private host and connect with Cloudflare Tunnel or a private network route. Cloudflare documents an outbound tunnel and Access policy model for private web applications. For MCP clients, confirm the client can supply the required Access authentication and the app's distinct read/write bearer authorization.
4. Prefer OpenAI Secure MCP Tunnel for ChatGPT MCP if your account allows it. The `tunnel-client` opens an outbound HTTPS connection and forwards requests to a local/private MCP server without opening inbound ports. You still need encryption at rest and server authentication.
5. Test with synthetic records, prove read/write role separation, inspect access logs for accidental payloads, verify key rotation and backup restore, and document a revocation path before connecting live data.

See [Cloudflare's private web application guide](https://developers.cloudflare.com/cloudflare-one/setup/secure-private-apps/private-web-app/), [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels), and [Operations](docs/OPERATIONS.md). These are future architecture options, not features configured by this codebase.

## Optional phone relay

The phone relay runs separately from the older GitHub Issues inbox.

**What leaves the Mac.**
The Mac compresses a summary of dates and daily metrics, activity names and
times, session exercises, sets, normalized rep ranges, goals, and sync status.
Free-text narration, unstructured notes, IDs and raw sensor streams stay on the
Mac. Names and goal labels may themselves be sensitive.

**What comes back.** The phone form encrypts
submitted text and drafts before sending them to Cloudflare KV. The Mac imports
notes with stable event IDs, then deletes queued envelopes after local commit.

**What the services see.** Cloudflare handles bearer authentication, encrypted bytes, sizes and access
metadata. GitHub gets an encrypted daily snapshot. Neither service needs the
decryption key. Trust the dashboard host only if it serves the original JavaScript unchanged. Avoid third-party scripts and shared devices.

A random 256-bit pairing secret derives independent phone authorization and
AES-GCM keys via HKDF-SHA256. Each envelope uses a fresh 96-bit nonce and
authenticates its purpose including the note UUID. A separate Mac bearer
credential controls publication and inbox polling. Only token fingerprints
are in the Worker. Pairing is application-level authentication, not Cloudflare
Access or MCP authorization. Cloud storage does not replace local backups.
See [deployment and review](docs/PHONE.md).
