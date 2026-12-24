import io
import json
import time
import zipfile
from datetime import UTC, date, datetime

import httpx
import pytest
from garmin_fit_sdk import Encoder

from health_observatory import credentials
from health_observatory.garmin import DETAIL, ORIGINAL, STREAMS, Garmin, contract, sync
from health_observatory.ingest import Importer
from health_observatory.normalize import normalize
from health_observatory.store import Store, digest


class MockApi:
    def __init__(self, route):
        self.route = route
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        result = self.route(path, params or {})
        result.raise_for_status()
        return result


def response(payload=None, status=200, content=None):
    if content is None:
        content = b"" if payload is None else json.dumps(payload).encode()
    return httpx.Response(status, content=content, request=httpx.Request("GET", "https://mock.invalid"))


def api_spec(paths):
    return {
        "paths": {
            path: {
                "get": {
                    "parameters": [
                        {"name": name, "in": "query", "required": False} for name in query_fields
                    ]
                }
            }
            for path, query_fields in paths.items()
        }
    }


def test_cached_401_refreshes_bearer_token_without_network():
    seen = []

    def handle(request):
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.method == "POST":
            return httpx.Response(200, content=b"fresh-token", request=request)
        if request.headers.get("authorization") == "Bearer stale-token":
            return httpx.Response(401, request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    cache = {"key_hash": digest("local-test-key"), "token": "stale-token", "expires": time.time() + 600}
    api = Garmin(client=client, secret="local-test-key", cache=cache, sleep=lambda _: None)

    result = api.get("/usersummary-service/usersummary/daily", {"calendarDate": "2026-12-11"})

    assert result.json() == {"ok": True}
    assert seen == [
        ("GET", "/usersummary-service/usersummary/daily", "Bearer stale-token"),
        ("POST", "/personalapitoken-service/personal-api/personal-api-key/token", "ApiKey local-test-key"),
        ("GET", "/usersummary-service/usersummary/daily", "Bearer fresh-token"),
    ]
    assert cache["token"] == "fresh-token"
    client.close()


def test_rate_limit_retry_honors_retry_after():
    count = 0
    waits = []

    def handle(request):
        nonlocal count
        count += 1
        if count == 1:
            return httpx.Response(429, headers={"Retry-After": "3"}, request=request)
        return httpx.Response(200, json={"retried": True}, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    cache = {"key_hash": digest("local-test-key"), "token": "cached-token", "expires": time.time() + 600}
    api = Garmin(client=client, secret="local-test-key", cache=cache, sleep=waits.append)

    assert api.get("/test").json() == {"retried": True}
    assert count == 2
    assert waits == [3.0]
    client.close()


def test_contract_reads_and_caches_the_published_openapi_spec(tmp_path):
    store = Store(tmp_path / "data")
    spec = {"openapi": "3.0.1", "info": {"title": "Garmin Connect Personal API"}, "paths": {}}
    encoded = json.dumps(spec, separators=(",", ":"))
    bundle_path = "/component---src-pages-gc-developer-program-personal-swagger-docs-js-abcdef01.js"

    class DocsClient:
        def __init__(self):
            self.calls = []

        def get(self, url):
            self.calls.append(url)
            if url.endswith("/personal/swagger-docs/"):
                return httpx.Response(
                    200, text=f'<script src="{bundle_path}"></script>', request=httpx.Request("GET", url)
                )
            return httpx.Response(
                200, text=f"window.spec=JSON.parse('{encoded}')", request=httpx.Request("GET", url)
            )

    client = DocsClient()
    assert contract(store, client) == spec
    assert contract(store, client) == spec
    assert len(client.calls) == 2


def test_token_cache_failure_does_not_block_environment_key(monkeypatch):
    monkeypatch.setenv("GARMIN_API_KEY", "local-test-key")

    def unavailable_keychain(name, value=None):
        raise RuntimeError("keychain unavailable")

    monkeypatch.setattr(credentials, "keychain", unavailable_keychain)
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, request=request))
    )

    api = Garmin(client=client, sleep=lambda _: None)

    assert api.key == "local-test-key"
    assert api.token == ""
    client.close()


def test_sleep_dto_hr_samples_and_weight_composition_normalize():
    sleep = list(
        normalize(
            {
                "dailySleepDTO": {
                    "calendarDate": "2026-12-10",
                    "sleepTimeSeconds": 25200,
                    "deepSleepSeconds": 3600,
                    "sleepStartTimestampGMT": "2026-12-09T21:00:00.0",
                    "sleepEndTimestampGMT": "2026-12-10T04:00:00.0",
                },
                "sleepScores": {"overall": {"value": 84, "qualifierKey": "GOOD"}},
            },
            "2026-12-10",
        )
    )
    by_metric = {row["metric"]: row for row in sleep}
    assert by_metric["sleep_duration"]["value"] == 25200
    assert by_metric["sleep_deep"]["value"] == 3600
    assert by_metric["sleep_score"]["value"] == 84
    assert by_metric["sleep"]["at"] == "2026-12-09T21:00:00.000000+00:00"
    assert by_metric["sleep"]["until"] == "2026-12-10T04:00:00.000000+00:00"

    heart_rate = list(
        normalize(
            {
                "calendarDate": "2026-12-11",
                "restingHeartRate": 54,
                "heartRateValues": [[1796947200000, 67], [1796947320000, 68]],
            }
        )
    )
    assert any(row["metric"] == "resting_hr" and row["value"] == 54 for row in heart_rate)
    samples = [row for row in heart_rate if row["metric"] == "heart_rate"]
    assert [row["value"] for row in samples] == [67, 68]
    assert samples[0]["at"].startswith("2026-12-")

    weight = list(
        normalize(
            {
                "calendarDate": "2026-12-11",
                "timestampGMT": 1796977800000,
                "samplePk": 17,
                "sourceType": "INDEX_SCALE",
                "weight": 74500,
                "bmi": 24.1,
                "bodyFat": 18.5,
                "bodyWater": 55.2,
                "boneMass": 3200,
                "muscleMass": 60100,
                "visceralFat": 7,
                "metabolicAge": 35,
            }
        )
    )
    weight_values = {row["metric"]: (row["value"], row["unit"]) for row in weight}
    assert weight_values["weight"] == (74.5, "kg")
    assert weight_values["bmi"] == (24.1, "kg/m²")
    assert weight_values["body_fat"] == (18.5, "%")
    assert weight_values["bone_mass"] == (3.2, "kg")
    assert weight_values["muscle_mass"] == (60.1, "kg")


def test_duplicate_samples_are_deduplicated_across_sources(tmp_path):
    store = Store(tmp_path / "data")
    payload = json.dumps(
        [
            {
                "calendarDate": "2026-12-11",
                "heartRateValues": [[1796947200000, 67]],
            }
        ]
    ).encode()
    Importer(store, "api", "garmin_api").scan(io.BytesIO(payload), "hr.json", day="2026-12-11")
    Importer(store, "export", "garmin_export").scan(io.BytesIO(payload), "hr.json", day="2026-12-11")

    with store.db() as db:
        assert db.execute("SELECT count(*) FROM observations WHERE metric='heart_rate'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM provenance").fetchone()[0] == 2


def test_incremental_sync_reconciles_recent_days_for_late_arrival(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_LOOKBACK_DAYS", "3")
    store = Store(tmp_path / "data")
    path, _ = STREAMS["daily"]
    spec = api_spec({path: ["calendarDate"]})
    per_day_calls = {}

    def route(requested_path, params):
        day = params["calendarDate"]
        per_day_calls[day] = per_day_calls.get(day, 0) + 1
        if day == "2026-12-10" and per_day_calls[day] > 1:
            return response([{"calendarDate": day, "totalSteps": 12345}])
        return response([])

    api = MockApi(route)
    first = sync(store, store.job("sync"), api=api, spec=spec, today=date(2026, 12, 11), streams=["daily"])
    second = sync(store, store.job("sync"), api=api, spec=spec, today=date(2026, 12, 11), streams=["daily"])

    assert first["pending_activity_files"] == second["pending_activity_files"] == 0
    assert per_day_calls == {"2026-12-09": 2, "2026-12-10": 2, "2026-12-11": 2}
    with store.db() as db:
        row = db.execute("SELECT value FROM observations WHERE metric='steps'").fetchone()
        assert row["value"] == 12345
        assert (
            db.execute("SELECT day FROM watermarks WHERE stream='daily'").fetchone()["day"] == "2026-12-11"
        )


def _activity_fit():
    encoder = Encoder()
    encoder.write_mesg(
        {
            "mesg_num": 0,
            "type": 4,
            "manufacturer": 1,
            "product": 1,
            "serial_number": 123,
            "time_created": datetime(2026, 12, 11, tzinfo=UTC),
        }
    )
    encoder.write_mesg(
        {
            "mesg_num": 18,
            "start_time": datetime(2026, 12, 11, 10, tzinfo=UTC),
            "sport": 1,
            "sub_sport": 0,
            "total_elapsed_time": 60.0,
            "total_timer_time": 60.0,
            "num_sessions": 1,
        }
    )
    encoder.write_mesg(
        {"mesg_num": 20, "timestamp": datetime(2026, 12, 11, 10, 0, 1, tzinfo=UTC), "heart_rate": 120}
    )
    return encoder.close()


def _zip_fit():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("activity.fit", _activity_fit())
    return output.getvalue()


def test_activity_file_remains_pending_then_reconciles_after_partial_failures(tmp_path):
    store = Store(tmp_path / "data")
    list_path = STREAMS["activities"][0]
    spec = api_spec({list_path: ["startDate", "endDate", "start", "limit"], DETAIL: [], ORIGINAL: []})
    activity = {
        "activityId": 42,
        "startTimeGMT": "2026-12-11T10:00:00.0",
        "elapsedDuration": 60,
        "activityType": {"typeKey": "running"},
    }
    original_requests = 0
    detail_requests = 0

    def route(path, params):
        nonlocal original_requests, detail_requests
        if path == list_path:
            return response([activity] if params["startDate"] == "2026-12-11" else [])
        if path == DETAIL.format(activityId="42"):
            detail_requests += 1
            if detail_requests == 1:
                return response({"temporarily": "unavailable"}, status=503)
            return response(activity)
        if path == ORIGINAL.format(activityId="42"):
            original_requests += 1
            if original_requests == 1:
                return response(status=204)
            return response(content=_zip_fit())
        raise AssertionError(f"Unexpected endpoint: {path}")

    api = MockApi(route)
    first = sync(
        store, store.job("sync"), api=api, spec=spec, today=date(2026, 12, 11), streams=["activities"]
    )
    with store.db() as db:
        pending = db.execute("SELECT status,attempts FROM pending_files WHERE activity_id='42'").fetchone()
    assert first["pending_activity_files"] == 1
    assert first["failures"][0][0] == "activity_detail"
    assert tuple(pending) == ("pending", 1)
    assert detail_requests == 1 and original_requests == 1

    second = sync(
        store, store.job("sync"), api=api, spec=spec, today=date(2026, 12, 11), streams=["activities"]
    )
    with store.db() as db:
        pending = db.execute("SELECT status,attempts FROM pending_files WHERE activity_id='42'").fetchone()
        hr = db.execute("SELECT value FROM observations WHERE metric='heart_rate'").fetchone()
    assert second["pending_activity_files"] == 0
    assert tuple(pending) == ("complete", 2)
    assert hr["value"] == 120


def test_synthetic_store_rejects_live_client_but_allows_injected_mock(tmp_path):
    store = Store(tmp_path / "data")
    (store.root / "state/SYNTHETIC").touch()
    job = store.job("sync")

    with pytest.raises(ValueError, match="synthetic data stores"):
        sync(store, job, api=None, spec={"paths": {}}, today=date(2026, 12, 11), streams=["daily"])

    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id=?", (job,)).fetchone()["status"] == "failed"

    # A test double is safe to inject so synthetic fixtures can exercise reconciliation.
    path, _ = STREAMS["daily"]
    api = MockApi(lambda requested_path, params: response([]))
    detail = sync(
        store,
        store.job("sync"),
        api=api,
        spec=api_spec({path: ["calendarDate"]}),
        today=date(2026, 12, 11),
        streams=["daily"],
    )
    assert detail["pending_activity_files"] == 0


def test_watch_summary_reaches_paired_browser_and_note_returns(store, tmp_path, monkeypatch):
    """Exercise the real portal Worker and unlock form with disposable pairing material."""
    import shutil
    import subprocess
    from pathlib import Path

    from health_observatory import relay
    from portal.build import compile_page

    node = shutil.which("node")
    if not node or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 22:
        pytest.skip("The portal integration check needs Node 22 or later")

    monkeypatch.setenv("HEALTH_LOOKBACK_DAYS", "1")
    day = "2030-01-02"
    api = MockApi(lambda path, params: response([{"calendarDate": day, "totalSteps": 12345}]))
    sync(
        store,
        store.job("sync"),
        api=api,
        spec=api_spec({STREAMS["daily"][0]: ["calendarDate"]}),
        streams=["daily"],
        today=date.fromisoformat(day),
    )
    config = relay.provision(store)
    assert config["synthetic"]
    worker = tmp_path / "worker.mjs"
    worker.write_text(compile_page({**config, "origin": "https://portal.invalid"}))
    pairing = relay.state(store, "pairing.txt").read_text()
    key = bytes.fromhex(pairing)
    packet = {
        "pairing": pairing,
        "publisher": relay.state(store, "publisher").read_text(),
        "report": relay.bundle(store, key),
        "day": day,
    }
    result = subprocess.run(
        [node, Path(__file__).with_name("portal-roundtrip.mjs"), worker],
        input=json.dumps(packet),
        text=True,
        capture_output=True,
        timeout=20,
        check=True,
    )
    note = json.loads(result.stdout)
    relay.receive(store, key, note["body"], note["event"])
    assert relay.snapshot(store)["sync"]["pending"] == 1
