# Garmin Connect Personal API contract

This guide reflects a review of Garmin's [Personal API Swagger](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/) and the official [Garmin Personal API Python client](https://github.com/garmin/connect-personal-api-python/blob/main/src/garmin_personal_api/client.py) on 2026-12-11. The Swagger page identifies the document as **Garmin Connect Personal API 1.0.0 (OAS3)**. Before requesting data, sync downloads the published OpenAPI document and checks each selected path and its query parameters.

The review used no account data or API key. Fixtures check example response formats against the contract. They cannot verify what a live account returns.

## Endpoint capability matrix

“Verified” means the path appears in Garmin’s published Personal API Swagger. Where Garmin’s official client provides a wrapper, it also confirms the parameter names. At runtime, the app rejects missing paths, unknown query parameters and missing required parameters. It does not check response bodies against the OpenAPI schema.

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

Each stream records its last successful day (the watermark). Sync rechecks that day and the rest of the overlap window. A correction or late reading replaces the API value with the same deduplication key. Set `HEALTH_LOOKBACK_DAYS` to change the window. The default is 3 days and the app limits it to 1 to 28 days. Sync does not automatically revisit older data.

The client pages through activities with `start` and `limit`. Later syncs retry up to 100 pending downloads per job.

- On HTTP 401, the client refreshes the token once and retries.
- For data GET requests that return HTTP 429 or 5xx, the client makes at most four attempts. It follows `Retry-After` or Garmin’s `retryInSeconds`. Without either value, it uses exponential backoff. If Garmin asks it to wait more than 120 seconds, it reports a failure.
- The token exchange POST does not retry HTTP status failures.

The public Garmin materials reviewed here specify neither a rate quota nor a guaranteed retry interval.

The official FAQ states that access tokens last up to 24 hours, or until the API key expires, and that refresh tokens are not supported. The client caches tokens for slightly under 24 hours and obtains another from the Personal API token endpoint when needed. The local token cache is optional. A key supplied through `GARMIN_API_KEY` remains usable when the host keychain is unavailable.

## Shape and time limits

The importer saves each raw response before parsing it. You can recover unmapped fields from the immutable archive. An unsupported row or invalid value creates an import issue and marks the job partial.

Garmin can omit fields or return null values. Coverage depends on the account and device. Fixtures cover sample sleep, HR, weight and activity responses. They cannot establish which optional fields every device returns.

- The adapter reads `*GMT` strings without offsets as UTC. For numeric timestamps, it uses magnitude to distinguish epoch seconds from milliseconds.
- For daily observations with only a date, the adapter uses `HEALTH_TIMEZONE` (default `Asia/Kolkata`). It does not infer the Garmin account timezone. Check date-only values and `*Local` timestamps carefully across timezone changes. The app keeps raw and normalized timestamps together.
- The adapter assumes `weight`, `boneMass` and `muscleMass` are in grams and converts them to kg. Swagger names the fields without specifying units. The adapter treats `bodyFat` and `bodyWater` as percentages. Check these assumptions against representative account responses.

Sync requests one calendar day at a time for every configured stream. Some endpoints accept ranges. Limits on range size and historical retention vary, and Garmin does not consistently document them. A successful recent request tells you little about how far back you can go.

## Official references

- [Garmin Personal API Swagger](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/)
- [Garmin Personal API FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq) covering key/token authentication, token lifetime, and intended personal use
- [Official Garmin Personal API client](https://github.com/garmin/connect-personal-api-python) covering endpoint wrappers and request parameter names
