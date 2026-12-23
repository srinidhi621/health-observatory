from datetime import UTC, datetime, timedelta

from health_observatory.normalize import insert, obs
from health_observatory.store import stamp
from health_observatory.workouts import perform, preview


def test_timeline_uses_indexed_ranges_and_full_interval(store):
    start = datetime(2024, 3, 2, 10, tzinfo=UTC)
    end = start + timedelta(seconds=600)
    bounds = {"at": stamp(start), "until": stamp(end)}
    session = perform(store, "start_workout_session", bounds, "session")["id"]
    exercise = perform(
        store, "record_exercise", {"session": session, "name": "row", "order": 1}, "exercise"
    )["id"]
    perform(
        store,
        "record_exercise_set",
        {"session": session, "exercise": exercise, "order": 1, **bounds},
        "set",
    )
    with store.db(True) as db:
        for i in range(-1, 601):
            row = obs("sample", "heart_rate", start + timedelta(seconds=i), 145 if i == 598 else 100, "bpm")
            insert(db, row, "synthetic", str(i), "fixture")

    with store.db() as db:
        statements = []
        db.set_trace_callback(statements.append)
        result = preview(db, session)
        db.set_trace_callback(None)
        stats = result["sets"][0]["physiology"]
        assert stats["samples"] == 600
        assert stats["peak_bpm"] == 145
        assert stats["coverage_pct"] == 99.8
        lookups = [s for s in statements if "FROM observations" in s]
        assert len(lookups) == 3
        for sql in lookups:
            plan = [row["detail"] for row in db.execute("EXPLAIN QUERY PLAN " + sql)]
            assert any("SEARCH observations USING INDEX" in part for part in plan), plan
