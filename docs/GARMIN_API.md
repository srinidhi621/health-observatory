# Garmin Connect Personal API contract

Reviewed against Garmin's [Personal API Swagger](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/) and the official [Garmin Personal API Python client](https://github.com/garmin/connect-personal-api-python/blob/main/src/garmin_personal_api/client.py) on 2026-12-11. The Swagger page identifies the document as **Garmin Connect Personal API 1.0.0 (OAS3)**. Runtime sync downloads the published OpenAPI document and checks each selected path and its query parameters before requesting data. No account data or API key was used for this review; response shapes are covered with fixtures and should be treated as contract-verified, not live-account-verified.

## Endpoint capability matrix

“Verified” means the path exists in Garmin's published Personal API Swagger. Parameter names below are also corroborated by Garmin's official client when it has a wrapper. Runtime checks reject a missing path, an unknown query parameter, or a missing required query parameter. The implementation does not validate response bodies against the OpenAPI schema.

| Stream | Request used by this integration | Contract state | Normalized data and limits |
| --- | --- | --- | --- |
| Daily summary | `GET /usersummary-service/usersummary/daily?calendarDate=YYYY-MM-DD` | Path verified in Swagger; the exact legacy endpoint is not wrapped by the official client. Runtime checks `calendarDate` against the live schema. | Steps, calories, resting HR, stress, Body Battery, SpO₂, respiration, intensity minutes, sleep duration/stages, HRV, fitness age and VO₂ max when those fields are present. |
| Heart rate | `GET /wellness-service/wellness/dailyHeartRate?date=YYYY-MM-DD` | Verified; method and `date` query corroborated by Garmin's client | Resting HR and timestamp/value pairs in `heartRateValues`. Null or absent values are skipped. |
| Sleep | `GET /sleep-service/sleep/dailySleep?date=YYYY-MM-DD` | Verified; method and `date` query corroborated by Garmin's client | Sleep start/end, duration and stages from `dailySleepDTO`; overall score from `sleepScores.overall.value`. The adapter uses the returned `calendarDate`, or the requested date when the response omits it. |
| HRV | `GET /hrv-service/hrv/{calendarDate}` | Verified; path corroborated by Garmin's client | `hrvSummary` metrics and timestamped `hrvReadings`. Values and timestamps are retained as supplied. |
| Body Battery | `GET /wellness-service/wellness/bodyBattery/reports/daily?startDate=...&endDate=...` | Verified; path and query names corroborated by Garmin's client | Daily report fields and `bodyBatteryValuesArray` samples when present. This integration requests one date per call. |
| SpO₂ | `GET /wellness-service/wellness/daily/spo2acclimation/{calendarDate}` | Verified; path corroborated by Garmin's client | Supported daily averages and `spO2SingleValues` samples. Unmodeled descriptor or acclimation fields remain in the immutable source blob. |
| Fitness age | `GET /fitnessage-service/fitnessage/v2/{calendarDate}` | Verified; path corroborated by Garmin's client | `fitnessAge` when present in a recognized daily record. Other fitness-age components are archived but not yet mapped. |
| VO₂ max | `GET /metrics-service/metrics/maxmet/daily/{startDate}/{endDate}` | Verified; path corroborated by Garmin's client | `vo2MaxPreciseValue` when present in a recognized daily record. One date per call; optional sport filtering is not used. |
| Weigh-ins | `GET /weight-service/weight/all/{startDate}/{endDate}` | Verified in Swagger | Individual samples: weight and bone/muscle mass converted from grams to kg, plus BMI, body fat, body water, physique rating, visceral fat and metabolic age when present. One date per call. |
| Activities | `GET /activitylist-service/activities/search/activities?start=0&limit=100&startDate=...&endDate=...` | Verified; method, filters and pagination parameters corroborated by Garmin's client | Activity summaries are imported and queued for details and original files. The sync paginates up to 100 pages of 100 items per date (a local safety cap). |
| Activity detail | `GET /activity-service/activity/{activityId}` | Verified; path corroborated by Garmin's client | JSON summary is archived and recognized activity fields are normalized. |
| Original activity | `GET /download-service/files/activity/{activityId}` | Verified; path and ZIP response corroborated by Garmin's client | ZIP bytes are recursively scanned; the activity stays pending until a FIT file is successfully decoded and its detail request succeeded. |

## Reconciliation and failure handling

The integration tracks one successful day watermark per stream. Each sync re-reads the most recent overlap window, including the watermark day, so corrected or newly arrived values replace API-sourced values with the same deduplication identity. `HEALTH_LOOKBACK_DAYS` controls this window and is clamped to 1–28 days; the default is 3. Late data older than that configured window is not automatically reconciled.

Activities are paged by `start` and `limit`. Pending downloads are retried on later syncs, up to 100 per job. A 401 causes one token refresh and retry. Data GETs returning HTTP 429 or 5xx receive at most four attempts; the client honors `Retry-After` or Garmin's `retryInSeconds`, otherwise it uses exponential backoff. A requested wait over 120 seconds is returned as a failure instead of blocking a sync. The token-exchange POST does not retry HTTP status failures. Garmin's public materials reviewed here do not specify a rate quota or a guaranteed retry interval.

The official FAQ states that access tokens last up to 24 hours, or until the API key expires, and that refresh tokens are not supported. The client caches tokens for slightly under 24 hours and obtains another from the Personal API token endpoint when needed. The local token cache is optional; a key supplied through `GARMIN_API_KEY` remains usable when the host keychain is unavailable.

## Shape and time limits

Raw API payloads are stored before parsing. Fields not modeled by this adapter remain recoverable from the immutable raw archive; an unsupported row or invalid value is recorded as an import issue and makes the job partial. Garmin schemas permit fields to be absent or null, and actual availability depends on what the account and device have recorded. The fixture suite exercises representative sleep, HR, weight and activity responses, but it does not prove every optional field returned for every device.

`*GMT` strings with no offset are interpreted as UTC. Numeric sample timestamps are parsed as epoch seconds or milliseconds based on magnitude. Date-only daily observations use `HEALTH_TIMEZONE` (default `Asia/Kolkata`), not a timezone inferred from the Garmin account. Date-only values and Garmin `*Local` timestamps therefore require care when comparing across timezone changes; raw values are retained alongside normalized timestamps. The adapter currently interprets Garmin `weight`, `boneMass` and `muscleMass` as grams and converts them to kg; the Swagger schema names these fields but does not state their units. `bodyFat` and `bodyWater` are interpreted as percentages, another unit convention that should be checked against representative account responses.

The sync currently requests one calendar day at a time for all configured streams. Although some Garmin endpoints accept date ranges, range-size limits and historical retention vary by endpoint and are not consistently stated in the official materials. The integration does not infer a long-term retention guarantee from successful recent requests.

## Official references

- [Garmin Personal API Swagger](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/)
- [Garmin Personal API FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq) — key/token authentication, token lifetime, and intended personal use
- [Official Garmin Personal API client](https://github.com/garmin/connect-personal-api-python) — endpoint wrappers and request parameter names
