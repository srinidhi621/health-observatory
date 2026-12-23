# Workout notes from Dot or Grok

The current workflow runs on the Mac. Paste a note from either assistant into the local dashboard, choose the workout day and note source, and save it. A note can wait for the Garmin sync. During review the app shows possible warmup and cooldown recordings in time order, including sessions that start on the treadmill and finish on the elliptical. Select the actual pair after checking its times. The app keeps the original text with the reviewed session.

## Note template for either assistant

Copy the following instruction into your workout conversation.

```text
Turn my workout report into a plain-text log for my local journal. Keep my exercise order. Use one line per movement. For repeated identical sets, use “name 3x8 at 20 kg total” with my actual numbers. Use “per dumbbell” or “machine” only if I give that convention. For a timed exercise, use “name 25 seconds” or “name 4 min”. If I only give the movement, write “Exercise: name”. Preserve uncertainties in separate lines for me to review. Never fill in missing reps, weights, sets, or times. I select the workout date separately. Garmin supplies the warmup and cooldown recordings.
```

A synthetic example with four movements follows.

```text
Cable row 2x8 at 12 kg machine
Dumbbell press 2x6 at 4 kg per dumbbell
Dead hang 15 seconds
Exercise: Hip hinge
```

This creates two cable-row sets, two press sets, one timed hold, and a named hip hinge with no sets. Report varying loads on separate lines. A load such as `8 kg` without a convention stays unspecified. Free-form lines that the parser cannot interpret appear as questions in the preview. Edit the pending note if a movement was missed. Confirming attaches the recognized entries and retains any outstanding questions with the original note.

The local CLI provides the same flow through `write save_workout_note`, `read get_workout_candidates`, and `write confirm_workout_note`. A CLI write accepts `--payload -` for a JSON object on standard input and requires a unique `--key`. The initial note takes `day` (local YYYY-MM-DD), `source` (`dot`, `grok`, or `manual`), and `text`. Review the candidates for that day, then confirm using `note_id`, `expected_revision`, `warmup_id`, and `cooldown_id`. When a recording is missing or the pair is uncertain, the note can stay pending. Each session’s work window runs from the end of the warmup to the start of the cooldown. Specific exercise intervals require their own evidence.

## Optional Dot plugin support

OpenAI’s current Dot FAQ says a Dot can use plugins already connected in ChatGPT, ChatGPT Work, or Codex, and that plugin permissions are shared. ChatGPT also documents custom MCP servers and Secure MCP Tunnel. The current Dot instructions do not explicitly name custom MCP servers or Secure MCP Tunnel as a supported Dot setup path. Treat the connection as **unverified for Dot** until the app is visible in Dot’s Plugins list and a synthetic read-only request succeeds. Do not infer Dot support from Codex’s local `codex-mcp.toml` configuration.

Dot’s optional access to your local computer starts turned off and is a separate permission granted through the ChatGPT desktop app. Do not enable it just to make this MCP server work; it is not a documented substitute for a plugin connection. See [Getting started with your Dot](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot) for the current computer-access controls.

The local Codex example starts this server over stdio and is intended for a local Codex host. ChatGPT web cannot read that file. For a remote Dot/ChatGPT plugin, a future operator would need a private MCP tunnel or private host path, then configure the resulting MCP endpoint as a ChatGPT custom plugin. Keep the MCP server private; do not publish an unauthenticated health-data endpoint. See [Security](SECURITY.md) and [Operations](docs/OPERATIONS.md).

## Safe pilot sequence

1. **Set up the Dot’s instructions.** In Dot’s behavior/custom instructions, paste the rules below. Do not schedule a recurring health review or turn on proactive research for the health plugin during the pilot.
2. **Use synthetic records first.** Create the isolated demo directory and connect only to its data. Confirm that responses carry `synthetic: true`.
3. **Connect the plugin in ChatGPT, if available.** Add the MCP server using a private Secure MCP Tunnel or a private host behind Cloudflare Access. Use a dedicated reader token for discovery and the first pilot. Do not put tokens in prompts or Dot instructions. A custom MCP connection and tunnel require their own account/workspace permissions.
4. **Verify tool visibility and authorization.** Confirm that the custom plugin appears under Dot’s Customize → Plugins. Ask for `get_data_availability` and `get_sync_status` on the synthetic store. Confirm that the response is synthetic and that a write attempt is rejected with a reader credential. If these checks fail, stop the integration and use the local dashboard/CLI.
5. **Only then consider a live read-only connection.** Review the connected plugin’s permissions and the current ChatGPT Dot privacy settings. Share the smallest date window/metric needed for each request. Leave write tools disabled or use read-only authorization until the user explicitly asks to record a workout.
6. **Enable a write path only for a deliberate task.** If the server exposes write tools, request a draft first, inspect the proposed operation and payload, then explicitly authorize the write. Use idempotency keys and expected revisions. Do not grant advance approval for ongoing writes or background monitoring.

OpenAI notes that Dot context can retain information from conversations and plugins, that disconnecting a plugin stops new access but does not erase context already obtained, and that personal-plan model-improvement behavior depends on the account’s Data Controls setting. Use the [Dot privacy and safety FAQ](https://help.openai.com/en/articles/20001529-dots-privacy-security-and-safety-faqs) to review current controls. Do not send credentials, another person’s health data, or a full Garmin export to Dot.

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

Garmin’s [vívoactive 6 Owner’s Manual](https://www8.garmin.com/manuals/webhelp/GUID-8C2C402F-55AC-431F-9CF2-1442B89CE149/EN-US/GUID-49D892BF-429E-454D-B0C6-D4AE07E9D4A0.html) describes this Strength flow: select Activities → Gym → Strength, start the activity timer with the upper button, perform a set, then use the lower button to finish the set. The watch displays the rep count and rest timer; the lower button can start the next set. Reps can be edited, and a workout can be saved to Garmin Connect. Garmin notes that rep detection may miss some movements.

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
other group details in exercise notes. Use assisted for counterweights.
Only use reported_load when set count is unknown. Leave timing to separate
review. Preserve the original text and send a replacement draft with note ID
and expected revision for corrections. Changing text in the dashboard reparses
it with the simple parser. Pending notes do not contribute to strength trends.
