# Health Observatory

A local-first training journal that brings Garmin data and workout notes together. Track strength, sleep and recovery in a browser, or ask an MCP client to compare sessions.

**[Try the interactive demo](https://srinidhi621.github.io/health-observatory/)** · [Set up locally](docs/SETUP.md) · [Architecture](ARCHITECTURE.md) · [Privacy](SECURITY.md)

[![Health Observatory showing daily steps, sleep, resting heart rate, HRV and the latest workout with synthetic data](docs/images/desktop.jpg)](https://srinidhi621.github.io/health-observatory/)

## Why I built it

My watch knows when I got on the elliptical and when I finished on the treadmill. My notes tell me what happened in between. I wanted to see both on the same timeline, and to know which parts of that timeline I could trust.

For example, a note might say `Cable row 3x8 at 25 kg machine`. The journal can record three sets of eight. If the watch captured only the warmup and cooldown, it can suggest a workout window. The start time of each set stays unknown until there is evidence for it.

<img align="right" width="230" alt="Mobile exercise history showing nine synthetic barbell row entries" src="docs/images/training.jpg">

## Explore the demo

The demo runs entirely in your browser using generated data. It needs no account, watch or API key. The sample entry form saves nothing.

- **Overview** shows the latest day alongside the previous week. Tap a reading to see the individual values and gaps.
- **Training** tracks each exercise across sessions. Switch from barbell rows to assisted chin-ups to see why lower assistance and higher resistance need different charts.
- **Recovery** compares sleep, resting heart rate, HRV and stress over 7, 14 or 28 days.
- **Journal** shows reported sets beside Garmin activities. Open a workout to inspect the movements and loads.

## Run it locally

Use macOS or Linux, Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/). The project pins uv 0.12.16.

```sh
git clone https://github.com/srinidhi621/health-observatory.git
cd health-observatory
uv sync
uv run python -m portal.preview
```

Open `Health-Observatory-Preview.html` in your browser. To explore the full journal with an isolated sample database, run the following commands.

```sh
uv run observatory demo .runtime/demo
uv run observatory --data-dir .runtime/demo dashboard
```

<br clear="right">

For your own records, follow the [setup and import guide](docs/SETUP.md). You can start with a Garmin export ZIP. Incremental updates require Garmin Personal API access. The macOS scheduler and Keychain integration are optional.

## How it works

```mermaid
flowchart TD
    A[Garmin export] --> C[Decode and normalize]
    B[Personal API] --> C
    C --> D[(Local SQLite store)]
    N[Workout notes] --> R[Review proposed sessions]
    D -->|Recorded markers| R
    R -->|Confirmed workouts| D
    D --> Q[Time-bounded queries]
    Q --> V[Dashboard and MCP]
    D --> E[Optional encrypted snapshot]
    E --> P[Private phone dashboard]
```

**Ingestion.** The importer retains the original files and records their provenance. Incremental sync uses per-stream watermarks and overlaps previous days to pick up corrections. Unsupported observations appear in quality reports.

**Workout history.** The journal separates reported exercises from sensor observations. Corrections use revisions, and repeated submissions with the same idempotency key return the original result.

**Conversational access.** The local MCP server starts read-only. A connected client can ask which sessions have recorded set times or compare training volume across visits. Writes require separate authorization. The dashboard and importer work without an AI provider.

## Privacy and deployment

The default data directory is `personal-data/`, excluded from Git. Keep exports, tokens, backups and screenshots of personal readings out of commits, pull requests and issues. Use synthetic examples for bug reports.

The [optional phone relay](docs/PHONE.md) sends an encrypted summary to Cloudflare and can mirror encrypted history to a separate private GitHub repository. The public demo has no connection to those services. See [Security](SECURITY.md) for the data each integration can access.

## Further reading

[Architecture](ARCHITECTURE.md) · [Data dictionary](DATA_DICTIONARY.md) · [Garmin API coverage](docs/GARMIN_API.md) · [Operations and recovery](docs/OPERATIONS.md) · [Assistant setup](DOT_INSTRUCTIONS.md)

Independent project, unaffiliated with Garmin. [MIT license](LICENSE).
