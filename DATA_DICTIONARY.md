# Data dictionary

Use SQLite for current records. `Store.publish()` exports a bounded, immutable copy of the tables listed below to Parquet.

Include a timezone offset in every event timestamp. The app stores times in UTC using ISO-8601 with microseconds. `HEALTH_TIMEZONE` (default `Asia/Kolkata`) sets the local day for grouping and report labels.

## Normalized observations

| Field | Meaning |
| --- | --- |
| `id` | Stable ID derived from the observation content. |
| `kind` | `daily`, `sample`, `activity`, `marker`, `sleep`, `stage`, or `body`. |
| `metric` | Metric or event key, for example `heart_rate`, `sleep_score`, `strength_training`, or `set`. |
| `at`, `until` | The adapter supplies a UTC start and an optional end. The observation kind determines what the interval means. |
| `value`, `unit` | Non-negative numeric measure and normalized unit. Event rows often have no value. |
| `activity`, `device` | Optional Garmin activity identifier and device label. |
| `original` | Source timestamp string, when retained by the adapter. |
| `zone` | Local time zone associated with the source day, when known. |
| `granularity` | Usually `sample` or `calendar_day`. Daily summary values are not individual sensor samples. |
| `basis` | How the value was obtained. Imported Garmin values default to `measured`. |
| `extra` | JSON adapter metadata such as source calendar date, Garmin activity ID, FIT event type, or set type. |
| `available` | Source availability/update timestamp when Garmin provides one. |
| `ingested` | UTC time the row was last inserted or refreshed. |

### Current metric vocabulary

The schema allows additional metric names as support grows. The table lists the Garmin fields and events that the current readers recognize.

| Metrics | Units or values | Source shape |
| --- | --- | --- |
| `steps`, `calories`, `resting_hr`, `stress`, `body_battery`, `spo2`, `spo2_low`, `spo2_latest`, `spo2_sleep`, `spo2_tomorrow_sleep`, `respiration`, `moderate_intensity`, `vigorous_intensity`, `sleep_duration`, `sleep_deep`, `sleep_rem`, `sleep_light`, `sleep_awake`, `hrv`, `fitness_age`, `vo2_max` | `steps`, `kcal`, `bpm`, `score`, `%`, `breaths/min`, `min`, `s`, `ms`, `years`, `mL/kg/min` | Daily Garmin summaries |
| `sleep_score` | `score` | Garmin daily sleep summary |
| `heart_rate`, `body_battery`, `spo2`, `respiration`, `stress`, `hrv` | `bpm`, `score`, `%`, `breaths/min`, `score`, `ms` | Garmin wellness samples. FIT adapters cover activity and monitoring heart rate, respiration rate, stress, and five-minute HRV. Monitoring timestamps with truncated seconds require an unambiguous clock anchor. |
| `weight`, `bone_mass`, `muscle_mass` | `kg` | Garmin weight record; raw mass values are normalized from grams. |
| `bmi`, `body_fat`, `body_water`, `physique_rating`, `visceral_fat`, `metabolic_age` | `kg/m²`, `%`, `%`, `score`, `score`, `years` | Garmin body composition record |
| Activity sport key | No numeric unit | Garmin activity summary and FIT session |
| `set`, `lap`, `event` | FIT event/interval; timing and selected message fields in `extra` | Original activity FIT |
| Sleep level label | Garmin FIT sleep-stage label | FIT sleep-level message |

A missing row means the value is unknown. Do not count it as zero. Aggregates and coverage checks can group readings by local day while `at` stays in UTC.

### Historical account export

Garmin uses different JSON formats for the account export and Personal API. The importer matches supported fields by metric definition and unit.

| Source | Normalized observations |
| --- | --- |
| Daily wellness summary | Steps, calories, distance in metres (`distance`), heart-rate range in bpm (`min_hr`, `max_hr`), and intensity minutes. The day's resting heart rate comes from `currentDayRestingHeartRate`. Stress uses the `TOTAL` aggregate, Body Battery uses the `MOSTRECENT` statistic, and waking respiration uses the nested `avgWakingRespirationValue`. |
| Overnight sleep | Sleep window, measured stages, and `sleepScores.overallScore`. Sleep duration sums deep, light, and REM seconds. When a stage is absent, the importer uses the measured stage sum only if those stages plus the recorded awake and unmeasurable seconds account for the full window. |
| Health Status | Measured `HRV` becomes daily `hrv` in ms. The export's HR, respiration, and SpO₂ use distinct keys (`health_status_hr`, `health_status_respiration`, `health_status_spo2`) for values in bpm, breaths/min, and percent. Empty values produce no observation. |
| Fitness age | `currentBioAge` in years on the supplied `asOfDateGmt` calendar date. |
| Activity summary | Each entry in `summarizedActivitiesExport` supplies the Garmin activity ID, activity type, and UTC start. Its elapsed duration is converted from milliseconds to seconds when calculating the end time. |

## User-entered records

The `records` table keeps the current version of each event. The model for each write checks its JSON `payload` before saving it.

| `kind` | Key payload fields | Meaning |
| --- | --- | --- |
| `session` | `at`, `until`, `name`, `zone` | Workout session time bounds and label. |
| `exercise` | `session`, `name`, `phase`, `order`, optional `equipment`, `circuit`, `round`, `notes` | Ordered movement in a session. |
| `set` | `session`, `exercise`, `order`, optional `reps`, `kg`, `convention`, `implements`, `hold_s`, `duration_s`, `speed_kmh`, `incline_pct`, `rpe`, `rir`, `marker`, `at`, `until`, `approx_at`, `notes` | User-reported set details and optional timing evidence. |
| `marker` | `session`, `at`, `label` | User-entered timestamped marker label. Imported FIT set/lap/event markers live in `observations`; user labels appear as contextual timeline markers but do not automatically anchor FIT interval reconciliation. |
| `narration` | `session`, optional `at`, `text`, `use_ai`, `draft` | Original workout wording and validated parser/AI draft. |
| `workout_note` | `day`, `source`, `text`, `draft`, `status`, optional `session` | Date-scoped, versioned exercise note. The original text can arrive before the watch activities. |
| `bookends` | `session`, `warmup_id`, `cooldown_id`, `work_start`, `work_end` | User-selected boundary recordings and the interval between them. Individual work sets retain their own timing evidence. |
| `body` | `at`, `metric`, `value`, `unit` | User-reported body measurement: `weight`/`kg`, `waist`/`cm`, or `body_fat`/`%`. |
| `observation` | `at`, `text` | Free-form user-reported health context; not a clinical measurement. |
| `goal` | `metric`, `target`, `unit`, `due` | User-defined personal goal. |

Each current record row includes `id`, `kind`, optional `session`, `at`, `revision`, `payload`, and `updated`. `revisions` records each prior payload with its operation, actor, receive time, and revision number. Corrections require the current `expected_revision`.

Choose the load convention that describes what you recorded. The options are `total`, `per_dumbbell`, `machine`, `bodyweight`, `assisted` and `unspecified`. The app calculates training volume only for compatible loads. For `per_dumbbell`, it also needs the number of dumbbells.

## Operational tables

| Table | Purpose |
| --- | --- |
| `provenance` | Observation-to-raw-blob links: observation ID, SHA-256 blob ID, source locator, source adapter, and seen time. |
| `files` | Import/sync file digest, format, adapter, status, inserted and duplicate counts, bytes, and safe issue reason. |
| `issues` | Row/file locator and sanitized issue category for a job. |
| `jobs` | Durable job ID, kind, state, create/update times, and JSON detail. |
| `watermarks` | Latest successfully synced day per Garmin stream. |
| `attempts` | Per-stream/per-day attempt state and time. |
| `pending_files` | Garmin activity ID, calendar day, download status, and retry count. |
| `ai_usage` | UTC call time, task, provider/model, token counts, and optional estimated cost. It does not store prompt text. |
| `requests` | SQLite-only idempotency key, canonical payload digest, and operation result. Not exported to Parquet snapshots. |

## Raw files and snapshots

Each file in `raw/` is immutable. Its SHA-256 hash is its filename and matches `provenance.blob`. For items that need review, `quarantine/` holds a small reference to the archived file.

The exporter writes Zstandard-compressed Parquet files to `snapshots/<version>/`. Check `state/current.json` for the last complete export. Journal writes, imports and syncs leave that pointer unchanged. The exporter keeps the latest two versions and any older versions that readers still hold under active leases. Live queries read SQLite directly.

Keep sample and personal records in separate folders. A demo folder contains `state/SYNTHETIC`. Check the synthetic flag in analytics responses to tell which database answered.
