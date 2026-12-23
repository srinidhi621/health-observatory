from datetime import date, datetime, timedelta
from pathlib import Path

from health_observatory.analytics import FILTERS, chart_window
from health_observatory.dashboard_helpers import (
    fmt,
    iso_local,
    local_datetime,
    metric_rows,
    rolling_avg,
    workout_figure,
)
from health_observatory.demo import create_demo
from health_observatory.store import Store, tz
from health_observatory.workouts import preview


def test_baselines_use_observed_values_in_each_trailing_calendar_window():
    rows = [
        {"day": date(2026, 1, 1), "metric": "sleep_score", "value": 50},
        {"day": "2026-01-03", "metric": "sleep_score", "value": 70},
        {"day": "2025-12-01", "metric": "sleep_score", "value": 10},
        {"day": "2026-01-03", "metric": "hrv", "value": 45},
    ]

    assert metric_rows(rows, "sleep_score") == [(date(2025, 12, 1), 10.0), (date(2026, 1, 1), 50.0),
                                                (date(2026, 1, 3), 70.0)]
    assert rolling_avg(rows, "sleep_score", 7) == 60
    assert rolling_avg(rows, "sleep_score", 30) == 60
    assert rolling_avg(rows, "sleep_score", 90) == 130 / 3
    assert rolling_avg(rows, "not-collected", 7) is None


def test_local_time_helpers_preserve_explicit_offsets_and_attach_configured_zone(monkeypatch):
    monkeypatch.setenv("HEALTH_TIMEZONE", "Asia/Kolkata")

    local = local_datetime("2026-06-01T12:30:00+05:30")
    assert local.utcoffset().total_seconds() == 19800
    assert iso_local(datetime.fromisoformat("2026-06-01T12:30:00")) == "2026-06-01T12:30:00+05:30"


def test_dashboard_value_formatting_is_clear_for_empty_and_units():
    assert fmt(None, "bpm") == "—"
    assert fmt(56.5, "bpm", 1) == "56.5 bpm"


def test_92_day_demo_window_is_complete_and_90_day_baseline_uses_latest_days(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_TIMEZONE", "Asia/Kolkata")
    root = tmp_path / "synthetic-demo"
    create_demo(root)
    store = Store(root)
    end = date.fromisoformat((root / "state/demo-date").read_text())
    start = end - timedelta(days=91)
    rows = chart_window(store, start, end, FILTERS["get_sleep_summary"])

    duration = metric_rows(rows, "sleep_duration")
    assert len(duration) == 92
    assert rolling_avg(rows, "sleep_duration", 90) == sum(value for _, value in duration[-90:]) / 90
    assert rolling_avg(rows, "sleep_duration", 7) == sum(value for _, value in duration[-7:]) / 7


def test_demo_workout_timeline_constructs_with_datetime_markers_and_set_bounds(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_TIMEZONE", "Asia/Kolkata")
    root = tmp_path / "synthetic-demo"
    receipt = create_demo(root)
    store = Store(root)
    with store.db() as db:
        workout = preview(db, receipt["session"])
        rows = db.execute(
            "SELECT at,value FROM observations WHERE kind='sample' AND metric='heart_rate' AND at>=? AND at<? ORDER BY at",
            (workout["start"], workout["end"]),
        ).fetchall()

    figure = workout_figure(workout, [dict(row) for row in rows], tz())
    assert len(figure.data) == 1
    assert len(figure.layout.shapes) >= len(workout["markers"])
    assert len(figure.layout.annotations) > 0


def test_dashboard_app_entrypoint_renders_labeled_demo(tmp_path, monkeypatch):
    import pytest

    streamlit = pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    root = tmp_path / "synthetic-demo"
    create_demo(root)
    monkeypatch.setenv("HEALTH_DATA_DIR", str(root))
    monkeypatch.setenv("HEALTH_TIMEZONE", "Asia/Kolkata")
    streamlit.cache_resource.clear()
    dashboard_path = Path(__file__).resolve().parents[1] / "health_observatory" / "dashboard.py"
    app = AppTest.from_file(str(dashboard_path), default_timeout=60).run()

    assert not app.exception
    assert any("Synthetic demo data is active" in item.value for item in app.warning)
    assert any("Overview" in item.value for item in app.markdown)
