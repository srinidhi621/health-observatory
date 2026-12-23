# Data dictionary

SQLite is the authoritative operational schema. `Store.publish()` writes a bounded, immutable Parquet snapshot of the tables listed below. All event timestamps are stored as ISO-8601 UTC timestamps with microseconds. Inputs must contain a timezone offset; `HEALTH_TIMEZONE` (default `Asia/Kolkata`) controls local-day grouping and report labels.

## Normalized observations

| Field | Meaning |
| --- | --- |
| `id` | Stable content-derived observation identifier. |
| `kind` | `daily`, `sample`, `activity`, `marker`, `sleep`, `stage`, or `body`. |
| `metric` | Metric or event key, for example `heart_rate`, `sleep_score`, `strength_training`, or `set`. |
| `at`, `until` | UTC observation/interval start and optional end timestamp as supplied by the adapter; interval meaning depends on observation kind. |
| `value`, `unit` | Non-negative numeric measure and normalized unit; event rows often have no value. |
| `activity`, `device` | Optional Garmin activity identifier and device label. |
| `original` | Source timestamp string, when retained by the adapter. |
| `zone` | Local time zone associated with the source day, when known. |
| `granularity` | Usually `sample` or `calendar_day`. Daily summary values are not individual sensor samples. |
| `basis` | Source basis; imported Garmin values default to `measured`. |
| `extra` | JSON adapter metadata such as source calendar date, Garmin activity ID, FIT event type, or set type. |
| `available` | Source availability/update timestamp when Garmin provides one. |
| `ingested` | UTC time the row was last inserted or refreshed. |

### Current metric vocabulary

The schema is open to known future metric strings. Current adapters map these Garmin fields and event families:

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

Absence of a metric row is not equivalent to zero. Aggregates and coverage queries can use local calendar days, while source `at` timestamps remain UTC.

### Historical account export

The account export and the Personal API use different JSON shapes. The importer reconciles supported fields by metric definition and unit.

| Source | Normalized observations |
| --- | --- |
| Daily wellness summary | Steps, calories, distance in metres (`distance`), heart-rate range in bpm (`min_hr`, `max_hr`), and intensity minutes. The day's resting heart rate comes from `currentDayRestingHeartRate`. Stress uses the `TOTAL` aggregate, Body Battery uses the `MOSTRECENT` statistic, and waking respiration uses the nested `avgWakingRespirationValue`. |
| Overnight sleep | Sleep window, measured stages, and `sleepScores.overallScore`. Sleep duration sums deep, light, and REM seconds. When a stage is absent, the importer uses the measured stage sum only if those stages plus the recorded awake and unmeasurable seconds account for the full window. |
| Health Status | Measured `HRV` becomes daily `hrv` in ms. The export's HR, respiration, and SpO₂ use distinct keys (`health_status_hr`, `health_status_respiration`, `health_status_spo2`) for values in bpm, breaths/min, and percent. Empty values produce no observation. |
| Fitness age | `currentBioAge` in years on the supplied `asOfDateGmt` calendar date. |
| Activity summary | Each entry in `summarizedActivitiesExport` supplies the Garmin activity ID, activity type, and UTC start. Its elapsed duration is converted from milliseconds to seconds when calculating the end time. |

## User-entered records

The `records` table holds versioned events. The `payload` is JSON validated by the write operation model.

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

Load conventions are `total`, `per_dumbbell`, `machine`, `bodyweight`, `assisted`, and `unspecified`. Progression calculations only compute volume when the load convention is compatible and, for per-dumbbell loads, the implement count is known.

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

`raw/` stores content-addressed immutable blobs named by SHA-256. `provenance.blob` resolves to the filename. `quarantine/` contains small references to archived blobs that require review, not a second copy of the input. The snapshot exporter writes Zstandard-compressed Parquet files under `snapshots/<version>/`; `state/current.json` selects the last completed export. Routine journal writes, imports and syncs leave this pointer unchanged. The exporter retains the latest two versions and skips older versions with active leases. Live queries read SQLite directly.

Personal and synthetic data roots are separate. A demo root contains `state/SYNTHETIC`; analytics responses include this flag so demo outputs are distinguishable.
