import json
from datetime import date

import pytest

from health_observatory.analytics import query
from health_observatory.demo import create_demo
from health_observatory.ingest import historical
from health_observatory.providers import generate
from health_observatory.store import Store
from health_observatory.workouts import perform


def test_live_store_path_and_overrides(tmp_path, monkeypatch):
    from health_observatory import store as storage

    project = tmp_path / "checkout"
    project.mkdir()
    monkeypatch.setattr(storage, "PROJECT_ROOT", project)
    monkeypatch.delenv("HEALTH_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    live = Store()
    assert live.root == project / "personal-data"
    assert live.path.is_file()
    assert live.root.stat().st_mode & 0o777 == 0o700

    monkeypatch.setenv("HEALTH_DATA_DIR", str(tmp_path / "override"))
    assert Store().root == tmp_path / "override"
    assert Store(project / ".runtime" / "demo").root == project / ".runtime" / "demo"
    with pytest.raises(ValueError, match="personal-data"):
        Store(project / "health_observatory")


def test_restore_to_project_data_directory(tmp_path, monkeypatch):
    from health_observatory import demo, operations
    from health_observatory import store as storage

    project = tmp_path / "checkout"
    project.mkdir()
    for module in (demo, operations, storage):
        monkeypatch.setattr(module, "PROJECT_ROOT", project)
    monkeypatch.delenv("HEALTH_DATA_DIR", raising=False)
    live_path = project / "personal-data"
    with pytest.raises(ValueError, match="separate demo"):
        create_demo(live_path)
    assert not live_path.exists()

    source = Store(tmp_path / "previous-location")
    job = source.job("import")
    archive = operations.backup(source, "local test passphrase")
    operations.restore(archive, live_path, "local test passphrase")
    live = Store()
    assert live.root == live_path
    assert (live_path / "state" / "current.json").is_file()
    assert query(live, "get_job_status", {"job_id": job})["data"]["id"] == job
    assert not list((project / ".runtime").iterdir())


def test_snapshot_lease_survives_retirement(tmp_path):
    store = Store(tmp_path / "private")
    import fcntl

    import pyarrow.parquet as pq

    folder = store.root / "snapshots" / store.publish()
    with (folder / ".lease").open() as lease:
        fcntl.flock(lease, fcntl.LOCK_SH)
        for _ in range(3):
            store.publish()
        assert pq.read_table(folder / "records.parquet").num_rows == 0
        assert folder.is_dir()
    store.publish()
    assert not folder.exists()
    assert len(list((store.root / "snapshots").iterdir())) == 2


def test_summary_priority_and_manual_body(tmp_path):
    store = Store(tmp_path / "private")
    source = tmp_path / "measurements.json"
    source.write_text(
        json.dumps(
            [
                {"calendarDate": "2026-04-03", "lastNightAvg": 52},
                {
                    "kind": "sample",
                    "at": "2026-04-03T04:00:00+05:30",
                    "metric": "hrv",
                    "value": 65,
                    "unit": "ms",
                },
            ]
        )
    )
    historical(store, source)
    perform(
        store,
        "record_body_measurement",
        {"metric": "waist", "unit": "cm", "value": 85, "at": "2026-04-03T08:00:00+05:30"},
        "waist-1",
    )
    window = {"start": "2026-04-03", "end": "2026-04-03"}
    assert query(store, "get_hrv_trends", window)["data"] == [
        {
            "day": date(2026, 4, 3),
            "metric": "hrv",
            "unit": "ms",
            "value": 52,
            "samples": 1,
            "source_kind": "daily",
        }
    ]
    result = query(store, "get_metric_timeseries", {**window, "metric": "waist"})["data"][0]
    assert (result["value"], result["unit"], result["basis"]) == (85, "cm", "user_reported")


def test_demo_separation_and_repeat(tmp_path):
    personal = Store(tmp_path / "personal")
    with pytest.raises(ValueError, match="new demo directory"):
        create_demo(personal.root)
    assert not personal.synthetic
    sample = tmp_path / "example"
    first = create_demo(sample)
    assert create_demo(sample) == first
    demo = Store(sample)
    assert demo.synthetic
    receipt = query(demo, "get_workout_session", {"session": first["session"]})
    assert [entry["method"] for entry in receipt["data"]["sets"]] == [
        "activity_boundary",
        "ordered_sets",
        "ordered_sets",
        "ordered_sets",
        "activity_boundary",
    ]


def test_ai_requires_consent_and_key(monkeypatch):
    monkeypatch.delenv("HEALTH_AI_ENABLED", raising=False)
    with pytest.raises(ValueError, match="Enable AI disclosure"):
        generate("weekly", "example", None)
    monkeypatch.setenv("HEALTH_AI_ENABLED", "1")
    monkeypatch.setattr("health_observatory.providers.read", lambda _: None)
    with pytest.raises(ValueError, match="provider credentials"):
        generate("weekly", "example", None)


def test_project_garmin_key_alias_is_read_literally(tmp_path, monkeypatch):
    from health_observatory import credentials

    monkeypatch.delenv("GARMIN_API_KEY", raising=False)
    monkeypatch.delenv("GARMIN_CONNECT_API_KEY", raising=False)
    monkeypatch.setattr(credentials, "__file__", str(tmp_path / "package" / "credentials.py"))
    (tmp_path / ".env").write_text("# Example only\nGARMIN_CONNECT_API_KEY='synthetic-literal-$value'\n")
    assert credentials.read("garmin") == "synthetic-literal-$value"
    monkeypatch.setenv("GARMIN_API_KEY", "example-environment-override")
    assert credentials.read("garmin") == "example-environment-override"
