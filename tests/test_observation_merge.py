from datetime import datetime

import pytest

from health_observatory.normalize import insert, obs
from health_observatory.store import Store, digest


def test_legacy_daily_overlap_respects_source_clock_and_keeps_provenance(tmp_path):
    store = Store(tmp_path / "private")
    day = "2024-02-03"
    at = datetime.fromisoformat(day + "T00:00:00+05:30")

    def steps(count, updated=None):
        return obs(
            "daily", "steps", at, count, "steps", available=updated,
            zone="Asia/Kolkata", granularity="calendar_day", extra={"calendar_date": day},
        )

    morning = day + "T07:00:00+00:00"
    evening = day + "T18:00:00+00:00"
    with store.db(True) as db:
        assert insert(db, steps(125, morning), "api-morning", "row", "garmin_api") == 1
        db.execute("UPDATE observations SET extra=json_remove(extra,'$.value_source')")
        assert insert(db, steps(75), "undated-export", "row", "garmin_export") == 0
        assert db.execute("SELECT value FROM observations").fetchone()[0] == 125
        assert insert(db, steps(200, evening), "dated-export", "row", "garmin_export") == 0
        assert insert(db, steps(110, morning), "delayed-api", "row", "garmin_api") == 0
        assert db.execute("SELECT value FROM observations").fetchone()[0] == 200
        assert insert(db, steps(200, evening), "dated-export", "row", "garmin_export") == 0
        # A fresh API response can finalize the day even when it has no source clock.
        assert insert(db, steps(210), "final-api", "row", "garmin_api") == 0
        assert insert(db, steps(200, evening), "dated-export", "row", "garmin_export") == 0
        assert db.execute("SELECT value FROM observations").fetchone()[0] == 210
        assert db.execute("SELECT count(*) FROM provenance").fetchone()[0] == 5


@pytest.mark.parametrize("summary_first", [True, False])
def test_fit_and_summary_share_id_and_attribute_samples_in_either_order(tmp_path, summary_first):
    store = Store(tmp_path / "private")
    at = "2024-02-03T14:00:00+00:00"
    fit = obs("activity", "elliptical", at, device="watch")
    fit["activity"] = fit["at"]
    summary = obs("activity", "elliptical", at, activity="821", extra={"activityId": 821})
    sample = obs("sample", "heart_rate", at, 84, "bpm", activity=fit["at"])
    marker = obs("marker", "lap", at, activity=fit["at"])
    with store.db(True) as db:
        if summary_first:
            insert(db, summary, "summary", "session", "garmin_api")
        for row, locator in [(fit, "session"), (sample, "hr"), (marker, "lap")]:
            insert(db, row, "fit", locator, "garmin_export")
        if not summary_first:
            insert(db, summary, "summary", "session", "garmin_api")
        assert insert(db, sample, "fit", "hr", "garmin_export") == 0
        assert db.execute("SELECT count(*) FROM observations WHERE activity='821'").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM provenance").fetchone()[0] == 4
        assert db.execute("SELECT id FROM observations WHERE kind='activity'").fetchone()[0] == digest(
            ["activity", fit["at"]]
        )


def test_separate_garmin_activity_ids_at_one_start_are_retained(tmp_path):
    store = Store(tmp_path / "private")
    at = "2024-02-03T14:00:00+00:00"
    with store.db(True) as db:
        for activity in ("83", "84"):
            row = obs("activity", "cycling", at, activity=activity)
            assert insert(db, row, activity, "row", "garmin_api") == 1
            assert insert(db, row, activity, "row", "garmin_export") == 0
        assert db.execute("SELECT count(*) FROM observations").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM provenance").fetchone()[0] == 4


def test_summary_repairs_start_stamped_fit_and_preserves_garmin_sport(tmp_path):
    store = Store(tmp_path / "private")
    at = "2024-02-03T14:00:00+00:00"
    end = "2024-02-03T14:05:00+00:00"
    fit = obs("activity", "treadmill", at, until=at)
    fit["activity"] = fit["at"]
    summary = obs("activity", "treadmill_running", at, activity="81", until=end, extra={"activityId": 81})
    with store.db(True) as db:
        insert(db, fit, "fit", "session_mesgs/0/0", "garmin_export")
        insert(db, summary, "json", "row", "garmin_export")
        insert(db, fit, "fit", "session_mesgs/0/0", "garmin_api")
        saved = db.execute("SELECT metric,until,activity FROM observations").fetchone()
        assert tuple(saved) == ("treadmill_running", summary["until"], "81")


@pytest.mark.parametrize("fit_first", [True, False])
def test_activity_fit_heart_rate_survives_wellness_replay(tmp_path, fit_first):
    store = Store(tmp_path / "private")
    at = "2024-02-03T14:00:00+00:00"
    activity_hr = obs("sample", "heart_rate", at, 119, "bpm", activity="81")
    wellness = obs("sample", "heart_rate", at, 115, "bpm")
    with store.db(True) as db:
        if not fit_first:
            insert(db, wellness, "wellness", "0/0", "garmin_api")
        insert(db, activity_hr, "fit", "record_mesgs/0/0", "garmin_export")
        if fit_first:
            # A legacy store already has activity provenance, without a source annotation.
            db.execute("UPDATE observations SET extra='{}'")
        insert(db, wellness, "wellness", "0/0", "garmin_api")
        insert(db, wellness, "monitor", "monitoring_mesgs/0/0", "garmin_export")
        assert db.execute("SELECT value FROM observations").fetchone()[0] == 119
        assert db.execute("SELECT count(*) FROM provenance").fetchone()[0] == 3
