from datetime import datetime, timedelta

import pytest

from health_observatory.analytics import query
from health_observatory.normalize import insert, obs
from health_observatory.store import record
from health_observatory.workouts import parse_note, perform

DAY = "2025-04-15"
START = datetime.fromisoformat(DAY + "T18:00:00+05:30")


def activity(store, kind, offset, length):
    first = START + timedelta(minutes=offset)
    entry = obs("activity", kind, first, until=first + timedelta(minutes=length), activity=f"gym-{offset}")
    with store.db(True) as db:
        insert(db, entry, "synthetic", str(offset), "garmin_api")


def dayview(store, day=DAY):
    return query(store, "get_workout_candidates", {"day": day})["data"]


def write(store, name, payload, key):
    return perform(store, name, payload, key)


def selection(saved, pair):
    return {
        "note_id": saved["id"],
        "expected_revision": saved["revision"],
        "warmup_id": pair["warmup"]["id"],
        "cooldown_id": pair["cooldown"]["id"],
    }


@pytest.mark.parametrize("first,last", [("elliptical", "treadmill_running"), ("treadmill", "elliptical")])
def test_note_before_sync_either_order_creates_only_reported_sets(store, first, last):
    text = "- Cable row – 2 sets of 8 reps at 16 kg machine\nExercise: Side plank\nask trainer about form"
    raw = {"day": DAY, "source": "grok", "text": text}
    saved = write(store, "save_workout_note", raw, "new-1")
    assert write(store, "save_workout_note", raw, "new-2") == saved
    pending = dayview(store)
    assert pending["status"] == "incomplete" and pending["notes"][0]["payload"]["text"] == text
    activity(store, first, 0, 4)
    activity(store, "strength_training", 8, 32)
    activity(store, last, 43, 7)
    view = dayview(store)
    assert view["status"] == "candidate"
    pair = view["candidates"][0]
    assert pair["warmup"]["metric"] == first and pair["cooldown"]["metric"] == last
    assert pair["interior"][0]["metric"] == "strength_training"
    payload = selection(saved, pair)
    with store.db() as db:
        assert not db.execute("SELECT 1 FROM records WHERE kind='set'").fetchone()
    out = write(store, "confirm_workout_note", payload, "attach-1")
    assert write(store, "confirm_workout_note", payload, "attach-1") == out
    with pytest.raises(ValueError, match="revision"):
        write(store, "confirm_workout_note", payload, "attach-2")
    result = query(store, "get_workout_session", {"session": out["session"]})["data"]
    assert result["bookends"]["work_start"] == pair["warmup"]["until"]
    assert result["bookends"]["work_end"] == pair["cooldown"]["at"]
    note = result["notes"][0]["payload"]
    assert note["text"] == text and note["source"] == "grok" and note["status"] == "confirmed"
    assert note["set_ids"] == out["sets"] and note["exercise_ids"] == out["exercises"]
    assert note["draft"]["questions"]
    assert [e["name"] for e in result["exercises"]] == ["cable row", "side plank"]
    assert len(result["sets"]) == 2
    for item in result["sets"]:
        assert item["details"]["kg"] == 16 and item["details"]["reps"] == 8
        assert item["details"]["convention"] == "machine"
        assert item["confidence"] == "unresolved" and item["start"] is None


def test_pending_edit_revision_multi_visit_and_missing_markers(store):
    for kind, start in (("elliptical", 0), ("treadmill", 55), ("elliptical", 95)):
        activity(store, kind, start, 5)
    before = dayview(store)
    assert before["status"] == "ambiguous" and len(before["candidates"]) == 2
    note = {"source": "dot", "text": "I will update this after the workout", "day": DAY}
    saved = write(store, "save_workout_note", note, "draft")
    with pytest.raises(ValueError, match="Clarify"):
        write(store, "confirm_workout_note", selection(saved, before["candidates"][1]), "attach-empty")
    edit = note | {"note_id": saved["id"], "expected_revision": 1, "text": "Exercise: Pelvic tilt"}
    touched = write(store, "save_workout_note", edit, "edit")
    with pytest.raises(ValueError, match="latest revision"):
        write(store, "save_workout_note", edit | {"text": "Exercise: Modified hinge"}, "stale-edit")
    selected = before["candidates"][1]
    with pytest.raises(ValueError, match="candidate pair"):
        write(
            store,
            "confirm_workout_note",
            selection(touched, selected) | {"cooldown_id": "missing"},
            "changed",
        )
    attached = write(store, "confirm_workout_note", selection(touched, selected), "selected")
    assert attached["sets"] == [] and len(attached["exercises"]) == 1

    different = write(store, "save_workout_note", note | {"text": "Curl 1x8"}, "second-note")
    with pytest.raises(ValueError, match="different reviewed workout"):
        write(store, "confirm_workout_note", selection(different, before["candidates"][0]), "overlap")
    again = write(store, "confirm_workout_note", selection(different, selected), "same-visit")
    assert again["session"] == attached["session"]
    with store.db() as db:
        assert record(db, again["sets"][0], "set")["payload"].get("at") is None


def test_cross_midnight_and_long_gaps(store):
    activity(store, "elliptical", 344, 5)
    activity(store, "treadmill", 404, 6)
    pair = dayview(store)["candidates"][0]
    assert pair["cooldown"]["machine"] == "treadmill" and not pair["interior"]
    assert dayview(store, "2025-04-16")["status"] == "incomplete"
    activity(store, "treadmill", -120, 5)
    assert len(dayview(store)["candidates"]) == 1


def test_freeform_note_never_invents_sets_or_load():
    draft = parse_note("Exercise: cable row; I didn't record reps; Dumbbell press 2x6 at -10 kg")
    assert len(draft.exercises) == 1
    assert draft.exercises[0].sets == [] and len(draft.questions) == 2


def test_two_visits_can_report_same_exercises_without_repeating_a_workout(store):
    for kind, start in (("elliptical", -600), ("treadmill", -555), ("treadmill", 0), ("elliptical", 45)):
        activity(store, kind, start, 5)
    morning, evening = dayview(store)["candidates"]
    payload = {"day": DAY, "source": "manual", "text": "Exercise: Cable row"}
    first = write(store, "save_workout_note", payload, "morning-note")
    first_visit = write(store, "confirm_workout_note", selection(first, morning), "morning-visit")
    second = write(store, "save_workout_note", payload, "evening-note")
    with pytest.raises(ValueError, match="already attached"):
        write(store, "confirm_workout_note", selection(second, morning), "duplicate")
    second_visit = write(store, "confirm_workout_note", selection(second, evening), "evening-visit")
    assert first_visit["session"] != second_visit["session"]
