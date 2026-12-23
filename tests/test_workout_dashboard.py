import html
import io
import json
import re
from datetime import date, timedelta
from urllib.parse import urlencode

from health_observatory.analytics import query
from health_observatory.dashboard_helpers import chart_days, draft_rows
from health_observatory.demo import create_demo
from health_observatory.local_dashboard import application
from health_observatory.store import Store


def request(app, path="/", query_string="", values=None, host="127.0.0.1:8501", origin=""):
    result = {}
    body = urlencode(values or {}).encode()

    def receive(status, headers):
        result.update(status=status, headers=dict(headers))

    output = app(
        {
            "REQUEST_METHOD": "GET" if values is None else "POST",
            "HTTP_HOST": host,
            "HTTP_ORIGIN": origin,
            "PATH_INFO": path,
            "QUERY_STRING": query_string,
            "CONTENT_TYPE": "application/x-www-form-urlencoded",
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
        },
        receive,
    )
    return result["status"], result["headers"], b"".join(output).decode()


def test_local_workout_form_persists_reviewed_note_and_rejects_cross_site_writes(tmp_path):
    root = tmp_path / "synthetic"
    create_demo(root)
    day = (date.fromisoformat((root / "state/demo-date").read_text()) - timedelta(days=1)).isoformat()
    store = Store(root)
    app = application(store, 8501)
    code, _, page = request(app, query_string="day=" + day)
    assert code == "200 OK"
    assert "Synthetic demo data" in page and "Suggested marker pair" in page
    assert "Elliptical" in page and "Treadmill" in page
    token = re.search(r'name="token" value="([^"]+)"', page)[1]
    text = "Exercise: Lat pull; Row 2x8 at 10 kg machine; <workout note>"
    form = {"key": "new-note", "day": day, "source": "grok", "text": text, "token": token}
    for kwargs in (
        {"host": "other.test:8501"},
        {"origin": "http://other.test:8501"},
        {"values": form | {"token": "wrong"}},
    ):
        params = {"values": form} | kwargs
        assert request(app, "/note", **params)[0] == "403 Forbidden"
    assert query(store, "get_workout_candidates", {"day": day})["data"]["notes"] == []
    assert request(app, "/note", values=form)[0] == "303 See Other"
    page = request(app, query_string="day=" + day)[2]
    assert "&lt;workout note&gt;" in page and "<workout note>" not in page
    assert "Clarify exercise, set count and reps or duration: &lt;workout note&gt;" in page
    assert "Confirm workout" in page and "Lat pull" in page
    _, _, note_only = request(app, query_string="day=2000-01-01")
    assert "No complete pair" in note_only
    assert f'href="/?day={day}#notes"' in note_only
    assert page.index('id="notes"') < page.index("Add a workout note")
    data = query(store, "get_workout_candidates", {"day": day})["data"]
    note, pair = data["notes"][0], data["candidates"][0]
    confirm = {
        "day": day,
        "token": token,
        "key": "reviewed-note",
        "note_id": note["id"],
        "expected_revision": 1,
        "pair": json.dumps([pair["warmup"]["id"], pair["cooldown"]["id"]]),
    }
    assert request(app, "/confirm", values=confirm)[1]["Location"].endswith("status=confirmed")
    page = request(app, query_string="day=" + day)[2]
    assert "Pending workout notes" not in page
    sid = html.unescape(re.search(r'href="/workout\?id=([^"]+)', page)[1])
    code, _, session = request(app, "/workout", query_string="id=" + sid)
    assert code == "200 OK" and "Reviewed workout" in session and "row" in session.lower()
    assert (
        query(store, "get_workout_session", {"session": sid})["data"]["notes"][0]["payload"]["source"]
        == "grok"
    )


def test_empty_set_draft_and_chart_gap():
    assert draft_rows({"draft": {"exercises": [{"name": "Step up", "sets": []}]}})[0]["Set"] is None
    start = date(2025, 1, 1)
    days = [start + timedelta(days=i) for i in range(6)]

    assert chart_days([(days[0], 1), (days[-1], 2)]) == [(days[0], 1), (days[1], None), (days[-1], 2)]


def test_sync_only_on_submit_and_reuses_inflight_job(tmp_path, monkeypatch):
    from threading import Event

    from health_observatory import garmin
    from health_observatory.dashboard_sync import latest_sync

    store = Store(tmp_path / "ui-test")
    entered, release, finished = Event(), Event(), Event()
    calls = []

    def simulated_sync(staging, job):
        calls.append(job)
        staging.status(job, "running")
        entered.set()
        assert release.wait(5)
        staging.status(job, "partial", {"issues": 2, "failures": [], "pending_activity_files": 0})
        finished.set()

    monkeypatch.setattr(garmin, "sync", simulated_sync)
    app = application(store, 8501)
    day = "2020-05-01"
    page = request(app, query_string="day=" + day)[2]
    assert "Sync Garmin" in page and calls == []
    token = re.search(r'name="token" value="([^"]+)"', page)[1]
    form = {"day": day, "token": token, "key": "garmin-sync-1"}
    assert request(app, "/sync", values=form, origin="http://example.test")[0] == "403 Forbidden"
    assert request(app, "/sync", values=form | {"token": "wrong"})[0] == "403 Forbidden"
    assert calls == []
    assert request(app, "/sync", values=form)[1]["Location"].endswith("status=sync")
    try:
        assert entered.wait(5)
        assert "Garmin sync is running" in request(app)[2]
        assert request(app, "/sync", values=form | {"key": "second-window"})[0] == "303 See Other"
        with store.db() as db:
            assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
    finally:
        release.set()
    assert finished.wait(5)
    assert len(calls) == 1 and latest_sync(store)["status"] == "partial"
    assert request(app, "/sync", values=form)[0] == "303 See Other"
    assert "Partial sync. 0 new observations saved, 2 processing issues" in request(app)[2]
    store.status(calls[0], "failed", {"error": "TestFailure"})
    assert "Sync failed." in request(app)[2]
    store.status(calls[0], "complete", {"issues": 0})
    assert "Sync complete." in request(app)[2]
    assert len(calls) == 1


def test_heart_rate_line_breaks_between_warmup_and_cooldown():
    from health_observatory.dashboard_helpers import workout_figure

    fig = workout_figure(
        {"markers": [], "sets": []},
        [
            {"at": "2024-05-01T07:00:00+00:00", "value": 90},
            {"at": "2024-05-01T08:00:00+00:00", "value": 97},
        ],
    )
    assert list(fig.data[0].y) == [90, None, 97]
