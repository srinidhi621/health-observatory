# Health Observatory

Health Observatory puts your Garmin readings and workout notes on one timeline. You can see how your lifts change from week to week and check how you slept between sessions. By default, your records stay on your computer.

**[Try the interactive demo](https://srinidhi621.github.io/health-observatory/)** · [Set up locally](docs/SETUP.md) · [Architecture](ARCHITECTURE.md) · [Privacy](SECURITY.md)

[![Health Observatory showing daily steps, sleep, resting heart rate, HRV and the latest workout with synthetic data](docs/images/desktop.jpg)](https://srinidhi621.github.io/health-observatory/)

## Why I built it

My watch records my warmup on the elliptical and my cooldown on the treadmill. I write down what I lift in between. I wanted to see the whole workout without losing track of what the watch recorded and what I reported.

If I write `Cable row 3x8 at 25 kg machine`, the journal records three sets of eight at 25 kg. It uses the warmup and cooldown to suggest when I trained. I can confirm that window without guessing when each set started. The journal leaves unknown set times blank.

<img align="right" width="230" alt="Mobile exercise history showing nine synthetic barbell row entries" src="docs/images/training.jpg">

## Explore the demo

The [interactive demo](https://srinidhi621.github.io/health-observatory/) runs in your browser with sample data. You can try it without an account, a watch or an API key. The form saves nothing.

- **Overview** shows the latest day alongside the previous week. Select a reading to see the values and any gaps.
- **Training** lets you compare an exercise across workouts. Try barbell rows and assisted chin-ups. With rows, you lift more as the weight goes up. With chin-ups, you lift more of your own weight as the assistance goes down.
- **Recovery** shows sleep, resting heart rate, heart rate variability (HRV) and stress over 7, 14 or 28 days.
- **Journal** shows your notes alongside Garmin activities. Open a workout to see the exercises, sets and weights.

<br clear="right">

## Run it on your computer

You need macOS or Linux, Python 3.11 to 3.13 and [uv](https://docs.astral.sh/uv/) version 0.12.16.

```sh
git clone https://github.com/srinidhi621/health-observatory.git
cd health-observatory
uv sync
```

### Try the dashboard with sample data

Use a new directory for the sample database. Keep it separate from your personal records.

```sh
uv run observatory demo .runtime/demo
uv run observatory --data-dir .runtime/demo dashboard
```

Open [the local dashboard](http://127.0.0.1:8501). The first command creates the sample database. To reopen it later, run only the second command.

For a standalone copy of the browser demo, run `uv run python -m portal.preview` and open `Health-Observatory-Preview.html` in your browser.

### Import your Garmin history

Follow the [setup and import guide](docs/SETUP.md) to load your Garmin export ZIP. You need Garmin Personal API access only if you want to sync updates directly from Garmin. On macOS, you can also schedule updates and store credentials in Keychain.

## How it works

```mermaid
flowchart TD
    A[Garmin export] --> C[Import readings]
    B[Garmin Personal API] --> C
    C --> D[(Local SQLite database)]
    N[Workout notes] --> R[Review suggested workouts]
    D -->|Recorded times| R
    R -->|Confirmed workouts| D
    D --> Q[Select a date range]
    Q --> V[Dashboard and MCP clients]
    D --> E[Optional encrypted summary]
    E --> P[Private phone dashboard]
```

**Garmin readings.** The importer keeps the original files and tracks where each reading came from. The journal tracks the last sync for each type of reading. It also checks recent days for corrections. The data quality report lists readings the importer could not interpret.

**Workout notes.** The journal keeps your notes separate from watch readings and saves a history of corrections. If you submit a workout twice with the same idempotency key, the journal returns the first result without adding a duplicate.

**Assistant access.** You can connect an assistant through the local Model Context Protocol (MCP) server. For example, ask it to compare training volume across two workouts or identify which sets have recorded times. The server starts in read-only mode. You must authorize writes separately. You can import data and use the dashboard without an AI provider.

## Privacy

Git ignores the default data folder, `personal-data/`. Keep exports, tokens, backups and screenshots of personal readings out of commits, pull requests and issues. Use sample data when reporting bugs.

If you enable the [phone relay](docs/PHONE.md), it sends an encrypted summary to Cloudflare. You can also save an encrypted copy of your history in a separate private GitHub repository. The public demo connects to neither service. [Security](SECURITY.md) explains what each integration can access.

## Further reading

[Architecture](ARCHITECTURE.md) · [Data dictionary](DATA_DICTIONARY.md) · [Garmin API coverage](docs/GARMIN_API.md) · [Operations and recovery](docs/OPERATIONS.md) · [Assistant setup](DOT_INSTRUCTIONS.md)

Independent project, unaffiliated with Garmin. [MIT license](LICENSE).
