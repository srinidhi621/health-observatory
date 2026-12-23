import io
import json
from datetime import datetime, timedelta

from health_observatory.ingest import Importer
from health_observatory.normalize import normalize, normalize_export


def test_nested_export_uses_milliseconds_and_preserves_individual_activity_locators(store):
    row = {
        "activityId": 801,
        "beginTimestamp": 1680000000000,
        "activityType": "elliptical",
        "elapsedDuration": 305250,
    }
    data = [{"summarizedActivitiesExport": [row, {"activityId": 802}]}]
    Importer(store, "example").scan(io.BytesIO(json.dumps(data).encode()), "activities.json")
    with store.db() as db:
        activity = db.execute("SELECT * FROM observations WHERE kind='activity'").fetchone()
        assert activity["metric"] == "elliptical" and activity["activity"] == "801"
        assert datetime.fromisoformat(activity["until"]) - datetime.fromisoformat(activity["at"]) == timedelta(
            seconds=305.25
        )
        locator = db.execute("SELECT locator FROM provenance").fetchone()[0]
        assert locator == "0/summarizedActivitiesExport/0/0"
        assert db.execute("SELECT status FROM files").fetchone()[0] == "partial"


def test_daily_export_uses_local_day_and_matches_api_metric_definitions(monkeypatch):
    monkeypatch.setenv("HEALTH_TIMEZONE", "Asia/Kolkata")
    row = {
        "calendarDate": "2023-01-05",
        "wellnessStartTimeGmt": "2023-01-04T18:30:00",
        "restingHeartRate": 77,
        "currentDayRestingHeartRate": 73,
        "allDayStress": {"aggregatorList": [
            {"type": "ASLEEP", "averageStressLevel": 11}, {"type": "TOTAL", "averageStressLevel": 34}
        ]},
        "bodyBattery": {"bodyBatteryStatList": [
            {"bodyBatteryStatType": "HIGHEST", "statsValue": 65},
            {"bodyBatteryStatType": "MOSTRECENT", "statsValue": 23},
        ]},
        "respiration": {"avgWakingRespirationValue": 17},
    }
    entries = {entry["metric"]: entry for entry in normalize_export(row)}
    assert {k: e["value"] for k, e in entries.items()} == {
        "resting_hr": 73, "stress": 34, "body_battery": 23, "respiration": 17
    }
    assert entries["resting_hr"]["at"] == "2023-01-04T18:30:00.000000+00:00"


def test_export_sleep_uses_measured_stages_and_skips_empty_nights():
    assert list(normalize_export({"retro": True}, sleep_file=True)) == []
    row = {
        "calendarDate": "2023-01-06", "sleepStartTimestampGMT": "2023-01-05T22:00:00",
        "sleepEndTimestampGMT": "2023-01-06T02:00:00", "deepSleepSeconds": 2400,
        "lightSleepSeconds": 10800, "awakeSleepSeconds": 1200, "unmeasurableSeconds": 0,
        "sleepScores": {"overallScore": 64},
    }
    entries = {entry["metric"]: entry for entry in normalize_export(row, sleep_file=True)}
    assert entries["sleep_duration"]["value"] == 13200
    assert entries["sleep_score"]["value"] == 64
    assert "sleep_rem" not in entries
    row["awakeSleepSeconds"] = 0
    assert "sleep_duration" not in {e["metric"] for e in normalize_export(row, sleep_file=True)}


def test_health_status_distinguishes_metrics_and_missing_values():
    row = {
        "calendarDate": "2023-01-06",
        "metrics": [
            {"type": "HRV", "value": 55}, {"type": "HR", "value": 77},
            {"type": "RESPIRATION", "value": 18.5}, {"type": "SPO2", "status": "UNKNOWN"},
        ],
    }
    assert {e["metric"] for e in normalize_export(row)} == {"hrv", "health_status_hr", "health_status_respiration"}
    assert next(normalize_export({"asOfDateGmt": "2023-01-06T00:00:00", "currentBioAge": 36}))["unit"] == "years"


def test_daily_heart_rate_extrema_do_not_overwrite_wellness_summary_extrema():
    day = "2023-03-04"
    extrema = {"calendarDate": day, "minHeartRate": 50, "maxHeartRate": 140}
    summary = dict(extrema, wellnessStartTimeGmt="2023-03-03T18:30:00")
    assert {r["metric"] for r in normalize(summary)} == {"min_hr", "max_hr"}
    series = dict(extrema, heartRateValues=[["2023-03-04T02:30:00Z", 79]])
    assert {r["metric"] for r in normalize(series)} == {"heart_rate"}
