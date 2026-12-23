"""Schema-dispatched adapters. Unrecognized records stay in the immutable archive."""

from datetime import datetime, timedelta
from math import isfinite

from .store import digest, now, packed, stamp, tz

DAILY = {
    "totalSteps": ("steps", "steps"),
    "totalKilocalories": ("calories", "kcal"),
    "totalDistanceMeters": ("distance", "m"),
    "minHeartRate": ("min_hr", "bpm"),
    "maxHeartRate": ("max_hr", "bpm"),
    "restingHeartRate": ("resting_hr", "bpm"),
    "averageStressLevel": ("stress", "score"),
    "bodyBatteryMostRecentValue": ("body_battery", "score"),
    "averageSpo2": ("spo2", "%"),
    "avgWakingRespirationValue": ("respiration", "breaths/min"),
    "moderateIntensityMinutes": ("moderate_intensity", "min"),
    "vigorousIntensityMinutes": ("vigorous_intensity", "min"),
    "sleepTimeSeconds": ("sleep_duration", "s"),
    "deepSleepSeconds": ("sleep_deep", "s"),
    "remSleepSeconds": ("sleep_rem", "s"),
    "lightSleepSeconds": ("sleep_light", "s"),
    "awakeSleepSeconds": ("sleep_awake", "s"),
    "lastNightAvg": ("hrv", "ms"),
    "fitnessAge": ("fitness_age", "years"),
    "vo2MaxPreciseValue": ("vo2_max", "mL/kg/min"),
    "averageSpO2": ("spo2", "%"),
    "lowestSpO2": ("spo2_low", "%"),
    "latestSpO2": ("spo2_latest", "%"),
    "avgSleepSpO2": ("spo2_sleep", "%"),
    "avgTomorrowSleepSpO2": ("spo2_tomorrow_sleep", "%"),
}

WEIGHT = {
    "weight": ("weight", "kg", 0.001),
    "bmi": ("bmi", "kg/m²", 1),
    "bodyFat": ("body_fat", "%", 1),
    "bodyWater": ("body_water", "%", 1),
    "boneMass": ("bone_mass", "kg", 0.001),
    "muscleMass": ("muscle_mass", "kg", 0.001),
    "physiqueRating": ("physique_rating", "score", 1),
    "visceralFat": ("visceral_fat", "score", 1),
    "metabolicAge": ("metabolic_age", "years", 1),
}


def gmt(t):
    if isinstance(t, str) and len(t) > 10 and datetime.fromisoformat(t).tzinfo is None:
        return t + "+00:00"
    return t


def obs(kind, metric, at, value=None, unit=None, until=None, **kw):
    if value is not None and (not isfinite(float(value)) or float(value) < 0):
        raise ValueError("Invalid numeric observation")
    return dict(
        kind=kind,
        metric=metric,
        at=stamp(at),
        until=stamp(until) if until is not None else None,
        value=float(value) if value is not None else None,
        unit=unit,
        original=str(at),
        **kw,
    )


def _samples(row, specs):
    for field, metric, unit in specs:
        for item in row.get(field) or []:
            if isinstance(item, dict):
                at = item.get("timestampGMT", item.get("timestamp", item.get("time")))
                value = item.get("value")
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                at, value = item[0], item[1]
            else:
                continue
            if at is not None and isinstance(value, (int, float)) and value >= 0:
                yield obs("sample", metric, gmt(at), value, unit)


def normalize_export(row, context=None, *, sleep_file=False):
    """Map account-export fields to the same units and definitions used by the API."""
    if not isinstance(row, dict):
        raise TypeError("Unknown row type")
    if "activityId" in row and "beginTimestamp" in row and isinstance(row.get("activityType"), str):
        # Account exports use epoch milliseconds and durations in milliseconds.
        elapsed_ms = row.get("elapsedDuration", row.get("duration"))
        yield from normalize({
            "activityId": row["activityId"],
            "startTimeGMT": row["beginTimestamp"],
            "activityType": {"typeKey": row["activityType"]},
            "elapsedDuration": None if elapsed_ms is None else elapsed_ms / 1000,
        })
        return
    if "currentBioAge" in row and "asOfDateGmt" in row:
        yield from normalize({"calendarDate": row["asOfDateGmt"][:10], "fitnessAge": row["currentBioAge"]})
        return
    if "calendarDate" in row and isinstance(row.get("metrics"), list):
        fields = {
            "HRV": ("hrv", "ms"),
            "HR": ("health_status_hr", "bpm"),
            "RESPIRATION": ("health_status_respiration", "breaths/min"),
            "SPO2": ("health_status_spo2", "%"),
        }
        day = row["calendarDate"]
        at = datetime.fromisoformat(day).replace(tzinfo=tz())
        for metric in row["metrics"]:
            key, value = metric.get("type"), metric.get("value")
            if key in fields and isinstance(value, (int, float)) and value > 0:
                name, unit = fields[key]
                yield obs("daily", name, at, value, unit, zone=str(tz()), granularity="calendar_day",
                          extra={"calendar_date": day}, available=gmt(row.get("updateTimestampUTC")))
        return
    if "wellnessStartTimeGmt" in row and "calendarDate" in row:
        row = dict(row)
        # UDS has both a rolling resting HR and the resting HR for this day.
        row["restingHeartRate"] = row.get("currentDayRestingHeartRate")
        for item in (row.get("allDayStress") or {}).get("aggregatorList", []):
            if item.get("type") == "TOTAL":
                row["averageStressLevel"] = item.get("averageStressLevel")
                break
        for item in (row.get("bodyBattery") or {}).get("bodyBatteryStatList", []):
            if item.get("bodyBatteryStatType") == "MOSTRECENT":
                row["bodyBatteryMostRecentValue"] = item.get("statsValue")
                break
        row["avgWakingRespirationValue"] = (row.get("respiration") or {}).get("avgWakingRespirationValue")
    if sleep_file or "overallScore" in (row.get("sleepScores") or {}):
        stages = [row.get(k) for k in ("deepSleepSeconds", "lightSleepSeconds", "remSleepSeconds")]
        if row.get("sleepStartTimestampGMT") and row.get("sleepEndTimestampGMT"):
            measured = [value for value in stages if value is not None]
            if measured and all(isinstance(t, (int, float)) and t >= 0 for t in measured):
                asleep = sum(measured)
                start = datetime.fromisoformat(stamp(gmt(row["sleepStartTimestampGMT"])))
                end = datetime.fromisoformat(stamp(gmt(row["sleepEndTimestampGMT"])))
                other = [row.get("awakeSleepSeconds"), row.get("unmeasurableSeconds")]
                # Some devices omit a stage. Use a partial stage sum only when
                # the measured stages and explicitly recorded non-sleep time
                # account for the whole sleep window.
                complete = len(measured) == len(stages) or (
                    all(isinstance(t, (int, float)) and t >= 0 for t in other)
                    and abs((end - start).total_seconds() - asleep - sum(other)) < 1
                )
                if complete and asleep > 0:
                    row = {**row, "sleepTimeSeconds": asleep}
        else:
            # The account export can include placeholder rows with no measured night.
            if not row or set(row) <= {"calendarDate", "retro"}:
                return
    yield from normalize(row, context)


def normalize(row, context=None):
    if not isinstance(row, dict):
        raise TypeError("Unknown row type")
    if "metric" in row and "at" in row and "kind" in row:
        if row["kind"] not in ("daily", "sample", "activity", "marker", "sleep", "stage", "body"):
            raise ValueError("Unknown observation kind")
        args = {
            k: row[k]
            for k in (
                "kind",
                "metric",
                "at",
                "value",
                "unit",
                "until",
                "activity",
                "device",
                "zone",
                "granularity",
                "extra",
            )
            if k in row
        }
        yield obs(**args)
        return
    # The daily-sleep endpoint keeps most measurements in a nested DTO while
    # scores and feedback sit beside it. Merge both levels before dispatch.
    sleep_dto = row.get("dailySleepDTO") or row.get("sleepDTO")
    if isinstance(sleep_dto, dict):
        merged = dict(row)
        merged.pop("dailySleepDTO", None)
        merged.pop("sleepDTO", None)
        merged.update(sleep_dto)
        yield from normalize(merged, context)
        return
    if "activityId" in row and ("startTimeGMT" in row or "summaryDTO" in row):
        data = row.get("summaryDTO") or row
        at = stamp(gmt(data["startTimeGMT"]))
        sport = (row.get("activityType") or row.get("activityTypeDTO") or {}).get("typeKey", "activity")
        elapsed = data.get("elapsedDuration", data.get("duration"))
        end = datetime.fromisoformat(at) + timedelta(seconds=elapsed) if elapsed is not None else None
        yield obs(
            "activity",
            sport,
            at,
            until=end,
            activity=str(row["activityId"]),
            extra={"activityId": row["activityId"]},
        )
        return
    if "hrvSummary" in row:
        if row["hrvSummary"]:
            yield from normalize(row["hrvSummary"], context)
        for sample in row.get("hrvReadings") or []:
            if sample.get("hrvValue") is not None:
                yield obs("sample", "hrv", gmt(sample["readingTimeGMT"]), sample["hrvValue"], "ms")
        return
    # The all-measurements endpoint returns one DateWeightDTO per weigh-in.
    # Weight and mass values are grams on Garmin's wire; preserve the other
    # body-composition measurements with their native units.
    weight_at = row.get("timestampGMT") or row.get("date")
    weight_found = weight_at is not None and any(field in row for field in WEIGHT)
    if weight_found:
        details = {k: row[k] for k in ("samplePk", "sourceType", "weightDelta") if k in row}
        for field, (metric, unit, factor) in WEIGHT.items():
            value = row.get(field)
            if value is not None:
                yield obs("body", metric, gmt(weight_at), float(value) * factor, unit, extra=details)
    day = row.get("calendarDate") or row.get("date") or context
    if day and isinstance(day, str):
        at = datetime.fromisoformat(day[:10]).replace(tzinfo=tz())
        found = weight_found
        for field, (metric, unit) in DAILY.items():
            if field in ("minHeartRate", "maxHeartRate") and "wellnessStartTimeGmt" not in row:
                # The dailyHeartRate stream has different extrema from the
                # wellness summary for the same day. Keep the summary series
                # consistent with historical UDS and retain the raw HR stream.
                continue
            if field in row:
                found = True
                if row[field] is not None and row[field] >= 0:
                    yield obs(
                        "daily",
                        metric,
                        at,
                        row[field],
                        unit,
                        granularity="calendar_day",
                        zone=str(tz()),
                        extra={"calendar_date": day[:10]},
                        available=gmt(row.get("lastSyncTimestampGMT")),
                    )
        if row.get("sleepStartTimestampGMT") is not None and row.get("sleepEndTimestampGMT") is not None:
            found = True
            yield obs(
                "sleep", "sleep", gmt(row["sleepStartTimestampGMT"]), until=gmt(row["sleepEndTimestampGMT"])
            )
        scores = row.get("sleepScores") or {}
        score = (scores.get("overall") or {}).get("value", scores.get("overallScore"))
        if score is not None:
            found = True
            yield obs("daily", "sleep_score", at, score, "score", granularity="calendar_day")
        sample_specs = (
            ("heartRateValues", "heart_rate", "bpm"),
            ("bodyBatteryValuesArray", "body_battery", "score"),
            ("spO2SingleValues", "spo2", "%"),
            ("respirationValuesArray", "respiration", "breaths/min"),
        )
        if any(field in row for field, _, _ in sample_specs):
            found = True
            yield from _samples(row, sample_specs)
        for key in ("generic", "cycling", "rowing"):
            if isinstance(row.get(key), dict):
                found = True
                yield from normalize(row[key], day)
        if found:
            return
    if weight_found:
        return
    raise ValueError("Unsupported record schema")


def fit_records(data, activity=None):
    from garmin_fit_sdk import Decoder, Stream

    from .fit_wellness import WELLNESS_SERIES, monitoring_times

    decoder = Decoder(Stream.from_byte_array(bytearray(data)))
    messages, errors = decoder.read()
    if errors:
        raise ValueError("FIT decode error")
    sessions = messages.get("session_mesgs", [])
    device = str((messages.get("file_id_mesgs") or [{}])[0].get("product", "")) or None
    activity = activity or (stamp(sessions[0]["start_time"]) if sessions else None)
    for family, rows in messages.items():
        if family == "monitoring_mesgs":
            for i, (row, when) in enumerate(zip(rows, monitoring_times(rows))):
                key = f"{family}/{i}"
                hr = row.get("heart_rate")
                if hr is None or when is None:
                    yield key, None
                elif hr > 0:
                    yield key, obs("sample", "heart_rate", when, hr, "bpm", device=device)
            continue
        if family in WELLNESS_SERIES:
            clock, field, metric, unit = WELLNESS_SERIES[family]
            for i, row in enumerate(rows):
                key = f"{family}/{i}"
                when, value = row.get(clock), row.get(field)
                if when is None or value is None:
                    yield key, None
                elif value > 0 and (metric != "stress" or value <= 100):
                    yield key, obs("sample", metric, when, value, unit, device=device)
            continue
        for i, r in enumerate(rows):
            key = f"{family}/{i}"
            when = r.get("timestamp")
            if family == "session_mesgs" and r.get("start_time"):
                sport = r.get("sub_sport") or r.get("sport", "activity")
                start = r["start_time"]
                elapsed = r.get("total_elapsed_time")
                end = when if when is not None and when >= start else None
                if elapsed is not None and elapsed >= 0:
                    # The FIT message timestamp can describe when Garmin created
                    # the session record, including the instant the timer started.
                    end = start + timedelta(seconds=elapsed)
                yield (
                    key,
                    obs(
                        "activity",
                        str(sport),
                        start,
                        until=end,
                        activity=activity,
                        device=device,
                    ),
                )
            elif family == "record_mesgs" and when and (r.get("heart_rate") or 0) > 0:
                yield (
                    key,
                    obs(
                        "sample",
                        "heart_rate",
                        when,
                        r["heart_rate"],
                        "bpm",
                        activity=activity,
                        device=device,
                    ),
                )
            elif family in ("set_mesgs", "lap_mesgs", "event_mesgs") and (when or r.get("start_time")):
                label = {"set_mesgs": "set", "lap_mesgs": "lap", "event_mesgs": "event"}[family]
                start = r.get("start_time") or when
                end = when
                if label == "set" and r.get("start_time") is not None and r.get("duration") is not None:
                    end = start + timedelta(seconds=r["duration"])
                details = {
                    k: r[k]
                    for k in ("set_type", "lap_trigger", "event", "event_type", "repetitions", "message_index")
                    if k in r
                }
                if label == "set" and r.get("duration") is not None:
                    details["duration_s"] = r["duration"]
                if label == "set" and (r.get("weight") or 0) > 0:
                    details["weight_kg"] = r["weight"]
                yield (
                    key,
                    obs(
                        "marker",
                        label,
                        start,
                        until=end,
                        activity=activity,
                        device=device,
                        extra=details,
                    ),
                )
            elif family == "sleep_level_mesgs" and when:
                yield key, obs("stage", str(r.get("sleep_level", "unknown")), when, activity=activity)
            else:
                yield key, None


def _observation_id(db, r):
    """Keep existing IDs addressable when an archive and an API response overlap."""
    if r["kind"] == "activity":
        activity = str(r.get("activity") or "")
        if activity.isdecimal():
            known = db.execute(
                "SELECT id FROM observations WHERE kind='activity' AND activity=?", (activity,)
            ).fetchone()
            if known:
                return known[0]
        matches = db.execute(
            "SELECT id,activity,metric FROM observations WHERE kind='activity' AND at=?", (r["at"],)
        ).fetchall()
        if len(matches) == 1 and not (
            activity.isdecimal() and str(matches[0]["activity"]).isdecimal()
        ):
            return matches[0]["id"]
        if matches:
            if not activity.isdecimal():
                same_sport = [m for m in matches if m["metric"] == r["metric"]]
                if len(same_sport) == 1:
                    return same_sport[0]["id"]
            # Two explicitly distinct Garmin activities can start in the same second.
            return digest(["activity", r["at"], activity, r["metric"]])
        return digest(["activity", r["at"]])

    if r["kind"] == "daily" and (day := r.get("extra", {}).get("calendar_date")):
        previous = db.execute(
            """SELECT id FROM observations WHERE kind='daily' AND metric=? AND unit IS ?
               AND json_extract(extra,'$.calendar_date')=? LIMIT 1""",
            (r["metric"], r.get("unit"), day),
        ).fetchone()
        if previous:
            return previous[0]

    # For a single account, overlapping wellness and activity heart-rate rows
    # describe one sample at that instant.
    identity = [r["kind"], r["metric"], r["at"], r.get("unit")]
    if r["kind"] == "marker":
        identity.extend(
            [r.get("until"), r.get("extra", {}).get("set_type"), r.get("extra", {}).get("event_type")]
        )
    return digest(identity)


def _activity_link(db, activity):
    # Export FITs identify their parent by its UTC session start. The summary
    # can arrive before or after its FIT. Resolve only an unambiguous start.
    if isinstance(activity, str) and "T" in activity:
        rows = db.execute(
            "SELECT activity FROM observations WHERE kind='activity' AND at=? LIMIT 2", (activity,)
        ).fetchall()
        if len(rows) == 1 and rows[0][0]:
            return rows[0][0]
    return activity


def _update_daily(db, ident, r, source, available, received):
    old = db.execute(
        """SELECT available,ingested,json_extract(extra,'$.value_source') AS value_source
           FROM observations WHERE id=?""", (ident,)
    ).fetchone()
    old_source = old["value_source"]
    if not old_source:
        # Existing databases predate the selected-source annotation.
        api_proof = db.execute(
            "SELECT 1 FROM provenance WHERE observation=? AND source='garmin_api' LIMIT 1", (ident,)
        ).fetchone()
        old_source = "garmin_api" if api_proof else "garmin_export"
    # A fresh API read provides an upper bound on source age when Garmin omits
    # its own update time. Importing an undated export supplies no such clock.
    old_time = old["available"] or (old["ingested"] if old_source == "garmin_api" else None)
    new_time = available or (received if source == "garmin_api" else None)
    if new_time and (not old_time or new_time > old_time or (new_time == old_time and source == "garmin_api")):
        db.execute(
            """UPDATE observations SET value=?,available=?,ingested=?,
               extra=json_set(extra,'$.value_source',?) WHERE id=?""",
            (r["value"], available, received, source, ident),
        )


def _merge_activity(db, ident, r, source):
    activity = r.get("activity")
    extra = r.get("extra", {})
    if str(activity).isdecimal():
        db.execute(
            "UPDATE observations SET activity=? WHERE activity=? AND (kind<>'activity' OR id=?)",
            (str(activity), r["at"], ident),
        )
    old = db.execute(
        """SELECT at,until,json_extract(extra,'$.summary_source') AS summary_source
           FROM observations WHERE id=?""", (ident,)
    ).fetchone()
    # Summaries carry the Garmin sport key and elapsed duration. Historical
    # files can have a session timestamp equal to their start despite nonzero
    # elapsed time. Replaying a summary repairs these legacy intervals.
    selected = extra.get("activityId") is not None and (
        source == "garmin_api" or old["summary_source"] != "garmin_api"
    )
    end = old["until"]
    incoming_end = r.get("until")
    if incoming_end and incoming_end > old["at"] and (selected or not end or end <= old["at"]):
        end = incoming_end
    sport = r["metric"] if selected and r["metric"] not in ("generic", "activity") else None
    if selected:
        extra = extra | {"summary_source": source}
    elif old["summary_source"]:
        extra = {}
    db.execute(
        """UPDATE observations SET activity=coalesce(activity,?),device=coalesce(device,?),
           until=?,metric=coalesce(?,metric),extra=json_patch(extra,?) WHERE id=?""",
        (activity, r.get("device"), end, sport, packed(extra), ident),
    )


def _merge_heart_rate(db, ident, r, source, activity_record, received):
    """Choose the activity's watch reading over a collocated wellness sample."""
    if activity_record:
        db.execute(
            """UPDATE observations SET value=?,ingested=?,extra=json_set(extra,'$.activity_hr_source',?)
               WHERE id=? AND (coalesce(json_extract(extra,'$.activity_hr_source'),'')<>'garmin_api'
               OR ?='garmin_api')""",
            (r["value"], received, source, ident, source),
        )
    elif source == "garmin_api":
        db.execute(
            """UPDATE observations SET value=?,ingested=? WHERE id=?
               AND json_extract(extra,'$.activity_hr_source') IS NULL
               AND NOT EXISTS (SELECT 1 FROM provenance WHERE observation=?
                               AND locator GLOB 'record_mesgs/*')""",
            (r["value"], received, ident, ident),
        )


def insert(db, r, sha, locator, source):
    ident = _observation_id(db, r)
    kind = r["kind"]
    extra = r.get("extra", {})
    heart_rate = kind == "sample" and r["metric"] == "heart_rate"
    activity_record = heart_rate and r.get("activity") is not None and locator.startswith("record_mesgs/")
    if kind == "daily":
        extra = extra | {"value_source": source}
    elif kind == "activity" and extra.get("activityId") is not None:
        extra = extra | {"summary_source": source}
    elif activity_record:
        extra = extra | {"activity_hr_source": source}
    activity = r.get("activity") if kind == "activity" else _activity_link(db, r.get("activity"))
    available = stamp(r["available"]) if r.get("available") else None
    received = now()
    vals = (
        ident,
        kind,
        r["metric"],
        r["at"],
        r.get("until"),
        r.get("value"),
        r.get("unit"),
        activity,
        r.get("device"),
        r.get("original"),
        r.get("zone"),
        r.get("granularity", "sample"),
        r.get("basis", "measured"),
        packed(extra),
        available,
        received,
    )
    added = db.execute(
        "INSERT OR IGNORE INTO observations VALUES(" + ",".join("?" * len(vals)) + ")", vals
    ).rowcount
    if not added:
        if kind == "activity":
            _merge_activity(db, ident, r, source)
        elif kind == "daily" and r.get("value") is not None:
            _update_daily(db, ident, r, source, available, received)
        else:
            db.execute(
                """UPDATE observations SET device=coalesce(device,?),activity=coalesce(activity,?),
                   until=coalesce(until,?) WHERE id=?""",
                (r.get("device"), activity, r.get("until"), ident),
            )
        if heart_rate:
            _merge_heart_rate(db, ident, r, source, activity_record, received)
        elif source == "garmin_api" and kind not in ("daily", "activity"):
            db.execute(
                "UPDATE observations SET value=coalesce(?,value),available=coalesce(?,available),ingested=? WHERE id=?",
                (r.get("value"), available, received, ident),
            )
    db.execute("INSERT OR IGNORE INTO provenance VALUES(?,?,?,?,?)", (ident, sha, locator, source, received))
    return added
