# Phone dashboard and workout chat

## Review without live data

Run `.venv/bin/python -m portal.preview` from the checkout and open
`Health-Observatory-Preview.html` on the Mac. This standalone preview uses
the isolated demo and generated examples. Its workout form sends nothing.
For a local dashboard with actual data, run
`.venv/bin/python -m health_observatory export-progress`.
The lightweight journal also serves /progress with a fresh database read.

## One workout conversation

Keep a conversation titled **Health Observatory · Training log** in this
project. Use this instruction for a new chat:

> Accept dated workout notes in my wording. Preserve the original, translate
> names, distinguish assistance from resistance, and never invent a missing
> weight, set count, rep or time. Use the local save_workout_note operation
> for requested entries when available. Check the existing note and revision
> before correcting it. Give me the draft, local date, and any matching
> Garmin markers. Leave uncertain intervals open for review. For questions,
> query the current data and include its coverage date. If you have no live
> tools, tell me that and give me the JSON handoff below for Log workout.

A ChatGPT title never grants tool access. A normal chat without a connected
tool can produce the following JSON for the phone form. Choose the matching
date. The Mac validates it before saving a pending note.

```json
{"day":"2026-01-01","text":"Cable row 2x8","draft":{"exercises":[{"name":"Cable row","sets":[{"reps":8},{"reps":8}]}],"questions":[]}}
```

A plain-text note is also accepted. To see the actual data in a conversation
without remote MCP, use this local project. No agent has permission to
periodically read your conversation. The GitHub connector alone cannot read
the encrypted data. Never give a chat the pairing code.

## Production checklist

The public demo has no backend. The optional private deployment requires a
Cloudflare Worker with a dedicated HTTPS hostname, a KV namespace and a
separate **private** GitHub repository for encrypted history. Start with an
isolated demo store, its own keys and a separate KV namespace. Do not share a
deployment with other users.

Run setup locally before creating `personal-data/state/portal-config.json`.
For a demo store, put the file in its own `state/` folder instead. Replace the
sample values with your Worker origin (no path), personal repository, numeric
GitHub account ID from `gh api user --jq .id`, and CLI configuration directory.

```json
{
  "origin": "https://fitness.example.org",
  "repository": "your-login/private-snapshots",
  "owner_id": 123456,
  "gh_config": "~/.config/gh"
}
```

Restrict this file to the owner (`chmod 600`). The same origin must be used to
build the Worker and run the relay. The CLI account and repository owner must
match the configured ID. For a dry run, substitute the demo directory for
`personal-data` below and pass `--data-dir .runtime/demo` before `relay`.

1. Build with `.venv/bin/python -m portal.build --data-dir personal-data`.
   This provisions distinct local phone and publisher secrets only if absent.
   Deploy stdout as an ES module Worker with the SEALED KV binding, logs off,
   workers.dev and preview URLs disabled. Publish only the generated module,
   which contains SHA-256 token fingerprints and no dataset or private keys.
   Never deploy the local progress export. Switching modes requires rebuilding
   the module with the correct data root.
2. Authenticate the configured personal GitHub CLI profile. Run
   `.venv/bin/python -m health_observatory relay` once from the Mac.
   Verify the phone opens with the owner-only code at
   personal-data/state/portal-pairing.txt, stored in a password manager.
   A reload requires unlocking again. The code authorizes both reading and
   submitting drafts. Closing the tab ends that browser session.
3. After checking the first upload, run
   `.venv/bin/python -m health_observatory scheduler install sync portal`.
   The Mac polls Garmin every 30 minutes and the phone relay every 15 while
   logged in and awake. Remove with the same command using remove.
   The Workers endpoint has no GitHub or Garmin credential. GitHub holds the
   first successful encrypted snapshot per day, not a live copy of the inbox.
4. Confirm submissions appear under Pending review before using live. For
   integration verification use the synthetic root first, check wrong keys,
   duplicate events, the four tabs, and encrypted import. KV is eventually
   consistent. Invalid drafts stay queued for operator review. Uninstall the
   agents and remove the custom domain to stop remote use. Rotate credentials
   by archiving local secrets securely and rebuilding. Resolve old pending
   messages before rotation. Previously copied ciphertext is not revoked.

## Capacity

Use existing free quotas. Do not activate a paid plan. A snapshot exceeding
850,000 encoded bytes stops publishing and must be partitioned. Monitor
repository size and account usage before changing cadence. No GitHub Actions,
LFS, external AI calls or always-running hosted database are required.
