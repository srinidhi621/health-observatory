# Phone dashboard and workout chat

## Review without live data

To try the dashboard without sharing any data, run `.venv/bin/python -m portal.preview` from the project folder. Open `Health-Observatory-Preview.html` on the Mac. The preview uses the isolated demo and generated examples. Its form sends nothing.

To see your own records, run `.venv/bin/python -m health_observatory export-progress`. The lightweight journal also reads the database each time you open `/progress`.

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

Naming the chat does not connect it to your Mac. [Test the connection](../DOT_INSTRUCTIONS.md#safe-pilot-sequence) before relying on a chat response. If the tools are missing, paste plain text or JSON like this into **Log workout**. Choose the matching date. The Mac checks the entry before saving it as a pending note.

```json
{"day":"2026-01-01","text":"Cable row 2x8","draft":{"exercises":[{"name":"Cable row","sets":[{"reps":8},{"reps":8}]}],"questions":[]}}
```

Use a local project session to query your records without remote MCP. No agent has permission to check your conversation periodically. The GitHub connector alone cannot read encrypted records. Never share the pairing code in chat.

## Production checklist

The public demo has no backend. To use the private phone dashboard, you need a Cloudflare Worker on a dedicated HTTPS hostname, a KV namespace and a separate **private** GitHub repository for encrypted history. Test with an isolated demo database, separate keys and a separate KV namespace. Keep each deployment private to one user.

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

Run `chmod 600` on the configuration file so only you can read or change it. Use the same origin for the Worker build and the relay. The GitHub CLI account and repository owner must both match the configured ID. For a dry run, replace `personal-data` below with the demo directory and put `--data-dir .runtime/demo` before `relay`.

1. Build with `.venv/bin/python -m portal.build --data-dir personal-data`.
   The build creates separate phone and publisher secrets if they are missing.
   Deploy the command’s standard output as an ES module Worker with the SEALED KV binding, logs off,
   workers.dev and preview URLs disabled. Publish only the generated module,
   which contains SHA-256 token fingerprints and no dataset or private keys.
   Never deploy the local progress export. Switching modes requires rebuilding
   the module with the correct data root.
2. Authenticate the configured personal GitHub CLI profile. Run
   `.venv/bin/python -m health_observatory relay` once from the Mac.
   Save the owner-only code from `personal-data/state/portal-pairing.txt` in a password manager. Use it to unlock the dashboard on your phone.
   A reload requires unlocking again. The code authorizes both reading and
   submitting drafts. Closing the tab ends that browser session.
3. After checking the first upload, run
   `.venv/bin/python -m health_observatory scheduler install sync portal`.
   The Mac polls Garmin every 30 minutes and the phone relay every 15 minutes while
   logged in and awake. To stop both schedules, replace `install` with `remove`.
   The Worker endpoint has no GitHub or Garmin credential. GitHub holds the
   first successful encrypted snapshot per day, not a live copy of the inbox.
4. Before you switch to live data, check **Pending review** for your sample submission. Test wrong keys, duplicate events, all four tabs and encrypted import. Cloudflare KV uses eventual consistency, so changes may take time to appear. Invalid drafts stay queued for operator review. Uninstall the
   agents and remove the custom domain to stop remote use. Rotate credentials
   by archiving local secrets securely and rebuilding. Resolve old pending
   messages before rotation. Previously copied ciphertext is not revoked.

## Capacity

Stay within the free quotas. Do not activate a paid plan. If an encoded snapshot exceeds 850,000 bytes, publishing stops. Split the snapshot before trying again. Check repository size and account usage before increasing the upload frequency. You need no GitHub Actions, LFS, external AI calls or continuously running hosted database.
