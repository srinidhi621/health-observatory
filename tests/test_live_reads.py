from datetime import date

import pytest

from health_observatory.analytics import query
from health_observatory.ingest import historical
from health_observatory.workouts import perform


def test_save_and_retry_ignore_failed_export(store, monkeypatch):
    def unavailable():
        raise OSError("Export unavailable")

    monkeypatch.setattr(store, "publish", unavailable)
    payload = {"metric": "waist", "unit": "cm", "value": 12, "at": "2025-01-01T18:30:00Z"}
    first = perform(store, "record_body_measurement", payload, "sample")
    assert perform(store, "record_body_measurement", payload, "sample") == first
    window = {"start": "2025-01-02", "end": "2025-01-02"}
    assert (
        query(store, "get_metric_timeseries", window | {"metric": "waist"})["data"][0]["id"] == first["id"]
    )
    rows = query(store, "get_health_summary", window)["data"]
    assert len(rows) == 1 and rows[0]["day"] == date(2025, 1, 2)
    assert not (store.root / "state/current.json").exists()


def test_local_days_and_correlations(store, tmp_path, make_json_export, monkeypatch):
    monkeypatch.setenv("HEALTH_TIMEZONE", "America/New_York")
    samples = []
    for day in range(7, 12):
        for metric, value in (("x", day), ("y", 15 - day), ("constant", 1)):
            samples.append(
                {
                    "kind": "sample",
                    "metric": metric,
                    "unit": "ms",
                    "value": value,
                    "at": f"2025-03-{day:02}T04:30:00Z",
                }
            )
    historical(store, make_json_export(tmp_path / "sample.json", samples))
    window = {"start": "2025-03-06", "end": "2025-03-11"}
    rows = query(store, "get_health_summary", window)["data"]
    assert [r["day"].day for r in rows if r["metric"] == "x"] == [11, 10, 8, 7, 6]

    def corr(**args):
        return query(store, "analyze_health_correlations", window | {"first": "x", "second": "y"} | args)[
            "data"
        ][0]

    assert corr()["pearson_r"] == pytest.approx(-1)
    assert corr(lag_days=-1)["paired_days"] == 3
    assert corr(lag_days=1)["missing_pairs"] == 3
    assert corr(second="constant")["pearson_r"] is None
    assert corr(end="2025-03-07")["pearson_r"] is None
    historical(store, make_json_export(tmp_path / "mixed.json", [samples[0] | {"unit": "s"}]))
    assert corr()["paired_days"] == 4


def test_import_does_not_need_exports_and_gaps_are_local_dates(store, tmp_path, monkeypatch):
    import json

    path = tmp_path / "days.json"
    path.write_text(
        json.dumps([{"calendarDate": day, "totalSteps": 23} for day in ("2025-04-01", "2025-04-04")])
    )
    monkeypatch.setattr(store, "publish", lambda: pytest.fail("Unexpected automatic export"))
    job = historical(store, path)
    assert query(store, "get_job_status", {"job_id": job})["data"]["status"] == "complete"
    assert query(store, "get_data_availability")["gaps"] == [
        {"metric": "steps", "missing_start": date(2025, 4, 2), "missing_end": date(2025, 4, 3), "days": 2}
    ]


def test_overview_and_pending_navigation_without_snapshot(tmp_path):
    import json

    from health_observatory.demo import create_demo
    from health_observatory.local_dashboard import render_day
    from health_observatory.overview import export_overview
    from health_observatory.store import Store

    root = tmp_path / "demo"
    create_demo(root)
    store = Store(root)
    for i in (1, 2):
        perform(
            store,
            "save_workout_note",
            {"day": "2001-04-03", "source": "manual", "text": f"Row {i}x5"},
            str(i),
        )
    assert render_day(store, "2001-04-04", "test").count('href="/?day=2001-04-03#notes"') == 1
    assert "2001-04-03" not in str(query(store, "get_workout_candidates", {"day": "2001-04-04"})["data"])
    html = export_overview(store).read_text()
    history, _ = json.JSONDecoder().raw_decode(html.split("const historyData=", 1)[1])
    assert history["synthetic"] and len(history["days"]) == 92
    assert len(history["visits"]) == 1 and len(history["activities"]) == 3
    assert not (root / "state/current.json").exists()


def test_chart_uses_all_rows_even_above_api_limit(tmp_path):
    from health_observatory.analytics import chart_window
    from health_observatory.demo import create_demo
    from health_observatory.store import Store

    root = tmp_path / "demo"
    create_demo(root)
    store = Store(root)
    end = date.fromisoformat((root / "state/demo-date").read_text())
    start = end.replace(year=end.year - 1, day=1)
    rows = chart_window(store, start, end)
    assert len(rows) > 500 and len({row["day"] for row in rows}) == 92
    params = {"start": str(start), "end": str(end), "limit": 500}
    assert query(store, "get_health_summary", params)["data"] == rows[:500]


def test_unicode_exercise_filter(store):
    session = perform(store, "start_workout_session", {"at": "2025-03-04T07:00:00Z"}, "start")["id"]
    perform(store, "submit_workout_narration", {"session": session, "text": "Élévation 2x8"}, "entry")
    window = {"start": "2025-03-04", "end": "2025-03-04", "exercise": "ÉLÉVATION"}
    assert len(query(store, "get_exercise_history", window)["data"]) == 2
