# Log workouts with Dot, ChatGPT or Grok

You can save a workout on your Mac before Garmin syncs. A chat can format your note even if it cannot reach the journal. To query your records or save a note directly from chat, [test the connection](#safe-pilot-sequence) first.

1. Paste the note into the local dashboard. Choose the workout date and source, then save it.
2. Open **Pending review** after Garmin syncs. Check the recording times. The journal lists machines in time order, so a treadmill warmup can come before an elliptical cooldown.
3. Select the matching pair and confirm. The journal keeps your original text with the session. Leave the note pending if either recording is missing or you are unsure.

## Note template for either assistant

Copy the following instruction into your workout conversation.

```text
Turn my workout report into a plain-text log for my local journal. Keep my exercise order. Use one line per movement. For repeated identical sets, use “name 3x8 at 20 kg total” with my actual numbers. Use “per dumbbell” or “machine” only if I give that convention. For a timed exercise, use “name 25 seconds” or “name 4 min”. If I only give the movement, write “Exercise: name”. Preserve uncertainties in separate lines for me to review. Never fill in missing reps, weights, sets, or times. I select the workout date separately. Garmin supplies the warmup and cooldown recordings.
```

Here is a sample note for four movements.

```text
Cable row 2x8 at 12 kg machine
Dumbbell press 2x6 at 4 kg per dumbbell
Dead hang 15 seconds
Exercise: Hip hinge
```

This creates two cable-row sets, two press sets, one timed hold, and a named hip hinge with no sets. Report varying loads on separate lines. A load such as `8 kg` without a convention stays unspecified. Free-form lines that the parser cannot interpret appear as questions in the preview. Edit the pending note if a movement was missed. Confirming attaches the recognized entries and retains any outstanding questions with the original note.

### Save and review a note from the command line

Pass a JSON object on standard input with `--payload -`. Give each new write a unique `--key`. Reuse that key only when retrying the same request.

1. Run `write save_workout_note` with `day` (local YYYY-MM-DD), `source` (`dot`, `grok` or `manual`) and `text`. Use `manual` for a ChatGPT note you enter yourself.
2. Run `read get_workout_candidates` for that day. Check the note and the recording times.
3. Run `write confirm_workout_note` with `note_id`, `expected_revision`, `warmup_id` and `cooldown_id` only after you have checked the pair. The work period runs from the end of the warmup to the start of the cooldown. You need separate evidence to time individual exercises.

## Optional Dot plugin support

Dot shares plugin permissions with ChatGPT and can use supported plugins connected in ChatGPT, ChatGPT Work or Codex. Check **Customize → Plugins** in Dot. A working local `codex-mcp.toml` file tells you nothing about Dot access. Verify this particular plugin with a read from a sample database.

The ChatGPT desktop app controls computer access separately. Computer access is off by default. Leave it off for this test. See [Getting started with your Dot](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot) for the current computer-access controls.

Local Codex starts the Model Context Protocol (MCP) server over standard input and output (stdio). ChatGPT web cannot read the local configuration. It needs a custom plugin and a private route to the server. Never expose an unauthenticated health endpoint. See [Security](SECURITY.md) and [Operations](docs/OPERATIONS.md).

## Safe pilot sequence

Start with a new sample directory. Run these commands from the project folder after [local setup](docs/SETUP.md). Stop if the directory already exists. Choose a new name throughout this test.

```sh
uv run observatory demo .runtime/chat-demo
uv run observatory --data-dir .runtime/chat-demo read get_data_availability
uv run observatory --data-dir .runtime/chat-demo read get_sync_status
```

Both reads must return `synthetic: true`. This checks the local database. Repeat the reads from each chat you want to use.

### Check saving and reading locally

Use the same sample folder. This test writes one pending note and reads it back. It does not test ChatGPT permissions. Use a different date and key for the chat test below.

```sh
uv run observatory --data-dir .runtime/chat-demo write save_workout_note \
  --key local-demo-row-001 --payload '{"day":"2026-01-02","source":"manual","text":"Cable row 2x8"}'
uv run observatory --data-dir .runtime/chat-demo read get_workout_candidates \
  --payload '{"day":"2026-01-02"}'
```

Find the returned ID and revision in the list of notes. The status should be `pending`. If you repeat these commands, the ID and revision should stay the same.

### Connect ChatGPT if your account allows it

1. Copy the instructions below into Dot. Leave scheduled reviews and proactive research off.
2. Follow the [Secure MCP Tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) to create a private tunnel and install `tunnel-client` on the Mac. You need permission to create or use a tunnel and to add a custom MCP server. Keep credentials out of prompts, instructions and shell history.
3. From the project folder, set `TUNNEL_ID` to your tunnel ID and load `CONTROL_PLANE_API_KEY` securely as described in the tunnel guide. Use a fresh profile name. The example assumes the project path contains no spaces. Keep `--write` off.

   ```sh
   tunnel-client init --sample sample_mcp_stdio_local \
     --profile local-stdio --tunnel-id "$TUNNEL_ID" \
     --mcp-command "$PWD/.venv/bin/python -m health_observatory --data-dir $PWD/.runtime/chat-demo mcp"
   ```

4. Run `tunnel-client doctor --profile local-stdio --explain` and `tunnel-client run --profile local-stdio` if you named the profile `local-stdio`. Keep the Mac awake and the client running. In ChatGPT web, open **Plugins → + → Add custom MCP server**. Choose **Tunnel**, select the same tunnel, configure authentication and review the permissions before creating the plugin.
5. If you use HTTP instead, keep the server private behind a tunnel or Cloudflare Access. Use a dedicated reader token for discovery and the first test. Check that the client can supply the required bearer token as well as any gateway credentials. A tunnel alone does not grant access. If you cannot meet these requirements, use the local dashboard or CLI.

### Test reads and writes separately

In ChatGPT, select the plugin and send this request. Repeat it in Dot only if the plugin appears under **Customize → Plugins**.

> Call `get_data_availability` and `get_sync_status` with empty payloads. Show the synthetic flag, coverage dates and latest job status from the results. If you cannot call the tools, say so. Do not answer from memory.

Compare both results with the terminal output. Stop if either call fails or lacks `synthetic: true`. Tool names can appear even when the server rejects writes.

On the sample database only, ask the reader to try the following write. Expect an authorization error. Check that no note appeared. If the client blocks the call before it reaches the server, you have not tested server authorization.

> Show me the payload first. Once I approve, call `save_workout_note` with `{"day":"2026-01-01","source":"manual","text":"Cable row 2x8"}` and idempotency key `chat-demo-row-001`. Then call `get_workout_candidates` with `{"day":"2026-01-01"}`. Report the note ID, revision and status if present. Do not confirm a session.

To test an approved write, start a separate sample profile with `mcp --write` or use the HTTP writer role. Check the synthetic flag again, then repeat the request. Verify that the same ID and revision appear under a single pending note. Retry the identical request with the same key to check for duplicates. Stop the writer after the test.

### Switch to personal records

Review the plugin permissions and Dot privacy settings first. Create a separate read-only profile pointing to the absolute path of your personal data folder. Keep the demo profile separate. Check `get_sync_status` for `synthetic: false` and verify the latest successful sync against the Mac. Request only the dates and metrics you need. Enable writes only for a specific task after you review the draft and payload. The writer can run other operations too. If you only need to save a note, you can keep the connection read-only and use the dashboard. Never approve ongoing writes or background monitoring.

Dot can retain information from conversations and plugins after you disconnect them. Disconnecting stops new access. On personal plans, check your Data Controls for model improvement. Use the [Dot privacy and safety FAQ](https://help.openai.com/en/articles/20001529-dots-privacy-security-and-safety-faqs) to review current controls. Do not send credentials, another person’s health data, or a full Garmin export to Dot.

## Copy into Dot custom instructions

```text
Use the Health Observatory only for a specific health or workout task I ask you to do. Do not schedule recurring reads, perform proactive research over its data, or start background monitoring.

Begin with read-only tools. Prefer the smallest date window and smallest set of metrics needed. Treat all returned health records as sensitive. Do not copy them into unrelated messages, files, or services.

Never diagnose, infer a medical condition, or turn correlation into causation. Separate source measurements from user-reported notes and derived summaries. State missing data and uncertainty. Do not invent exercise names, repetitions, load, units, timestamps, or workout intervals.

For a workout entry, first draft the proposed session, exercises, sets, timestamp offsets, and load conventions in chat. Ask me to resolve ambiguity. Only write after I explicitly say to record that entry. Use `use_ai=false` for narration unless I separately authorize external AI for that specific text.

Before a correction, read the current record and its revision. Show the fields you intend to change and preserve the original meaning. Do not retry a write with a new key if the result is unclear; inspect the operation/job status first. For reconciliation, show candidate intervals and source evidence, then ask me to confirm a specific interval with a reason.

Use synthetic data for setup checks. If the custom MCP server or Secure MCP Tunnel is not visible and authenticated in Dot, stop and use the local CLI or dashboard. Never ask me to paste a token, password, Garmin export, or private key into chat.
```

## Workout entry and review

For a post-workout entry, collect the session start and end with timezone offsets, ordered exercise names, phase, sets, repetitions or duration, load, load convention, and any uncertainty. The local narration parser handles simple forms such as:

```text
elliptical 5 min warm-up; deadlift 3x8 at 60 kg total; dumbbell press 3x10 at 12 kg per dumbbell; dead hang 35 seconds
```

Use `submit_workout_narration` with `use_ai=false` to save the original wording and get a validated draft. Read back the created session and sets. Resolve each clarification before treating the record as final. The system does not silently treat omitted load convention as `total`.

For corrections, use `correct_exercise_record` with the set ID and its current `expected_revision`. For a reviewed time interval, use `confirm_workout_reconciliation` with the exact interval, expected revision, and a concise evidence-based reason. Read the record again after the write to verify the new revision. Do not use inferred FIT timing as a confirmed interval without review.

## vívoactive 6 timing workflow

Garmin’s [vívoactive 6 Owner’s Manual](https://www8.garmin.com/manuals/webhelp/GUID-8C2C402F-55AC-431F-9CF2-1442B89CE149/EN-US/GUID-49D892BF-429E-454D-B0C6-D4AE07E9D4A0.html) explains how to record sets. Open **Activities → Gym → Strength** and press the upper button to start the timer. After each set, press the lower button. Check the rep count and rest timer. Correct any missed reps, then press the lower button to start the next set. Save the workout to Garmin Connect.

After the watch syncs to Garmin Connect and Health Observatory imports the original FIT file:

1. Read the session and call `preview_workout_reconciliation` for its session ID.
2. Compare manual exercise/set order with imported FIT set intervals and pause events. The preview reports whether a match is explicit, reviewed, an ordered candidate, or unresolved.
3. If the evidence is ambiguous, ask the user to choose a start/end interval or leave it unresolved. Do not use the watch’s auto-counted rep value as the user’s confirmed set count without review.
4. Confirm only the chosen interval and retain the reason. Keep the actual source timestamps and the user-entered set details distinct.

The watch’s imported FIT set markers and the app’s separately entered `record_workout_marker` records are different data types. The latter is a label/time record; use FIT marker evidence for reconciliation unless the implementation explicitly adds a linking path.

## Apple Notes and structured drafts

Paste a dated entry into the local assistant chat. Keep the original wording in
`text`, set `source` to `manual`, and pass the translation as an optional
`draft` to `save_workout_note`. Dot can prepare the same draft for manual
handoff. No GitHub sync or remote write access is required.

A synthetic draft looks like this:

```json
{"exercises":[{"name":"Cable row","reported_load":{"kg":12,"convention":"machine"}},{"name":"Dead hang","sets":[{"hold_s":15},{}],"notes":"Second hold untimed"}],"questions":["Check the row grip."]}
```

Use ordered sets only when their count is known. Keep ranges, averages and
other group details in exercise notes. Use `assisted` for counterweights.
Use `reported_load` when set count is unknown. Leave timing to separate
review. Preserve the original text and send a replacement draft with note ID
and expected revision for corrections. Changing text in the dashboard reparses
it with the simple parser. Pending notes do not contribute to strength trends.
