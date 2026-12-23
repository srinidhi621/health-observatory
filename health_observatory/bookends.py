"""Find Garmin workout boundaries and attach reviewed, locally recorded notes."""

import json
from datetime import datetime, time, timedelta
from itertools import pairwise

from .models import Bookends, Session, WorkoutNote
from .store import record, stamp, tz

# Only nearby activities form a plausible single visit. Five minutes is a hint,
# not a requirement: the review shows the actual duration of each recording.
MAX_VISIT = timedelta(hours=4)
MACHINES = {
    "elliptical": "elliptical",
    "elliptical_trainer": "elliptical",
    "treadmill": "treadmill",
    "treadmill_running": "treadmill",
    "treadmill_walking": "treadmill",
}


def candidates(db, day):
    start = datetime.combine(day, time.min, tz())
    tomorrow = datetime.combine(day + timedelta(days=1), time.min, tz())
    rows = db.execute(
        """SELECT id, metric, at, until FROM observations
           WHERE kind='activity' AND at>=? AND at<? ORDER BY at,id""",
        (stamp(start), stamp(tomorrow + MAX_VISIT)),
    )
    return match_markers(rows, tomorrow)


def match_markers(rows, tomorrow):
    """Match chronologically ordered recordings on the day and across its midnight boundary."""
    activities = []
    for row in rows:
        activity = dict(row)
        end = activity["until"]
        duration = (
            (datetime.fromisoformat(end) - datetime.fromisoformat(activity["at"])).total_seconds()
            if end
            else None
        )
        activity["duration_s"] = duration if duration and duration > 0 else None
        activity["machine"] = MACHINES.get(activity["metric"].casefold().replace(" ", "_"))
        activities.append(activity)

    machine_rows = [r for r in activities if r["machine"]]
    today_ends = stamp(tomorrow)
    markers = [r for r in machine_rows if r["at"] < today_ends]
    pairs = []
    for warmup, cooldown in pairwise(machine_rows):
        if warmup["at"] >= today_ends:
            break
        if (
            warmup["machine"] == cooldown["machine"]
            or not warmup["duration_s"]
            or not cooldown["duration_s"]
        ):
            continue
        if cooldown["at"] <= warmup["until"]:
            continue
        elapsed = datetime.fromisoformat(cooldown["until"]) - datetime.fromisoformat(warmup["at"])
        if elapsed > MAX_VISIT:
            continue
        interior = [
            a
            for a in activities
            if warmup["until"] <= a["at"] < cooldown["at"] and a["until"] and a["until"] <= cooldown["at"]
        ]
        evidence = ["The earlier activity marks the warmup and the later activity marks the cooldown."]
        for label, marker in (("Warmup", warmup), ("Cooldown", cooldown)):
            minutes = marker["duration_s"] / 60
            if not 2 <= minutes <= 10:
                evidence.append(
                    f"{label} lasted {minutes:.1f} minutes. Review this longer or shorter recording."
                )
        if not interior:
            evidence.append(
                "No intervening Garmin activity. The exercise note supplies the workout details."
            )
        if cooldown["at"] >= today_ends:
            markers.append(cooldown)
        pairs.append(
            {
                "warmup": warmup,
                "cooldown": cooldown,
                "work_start": warmup["until"],
                "work_end": cooldown["at"],
                "interior": interior,
                "evidence": evidence,
            }
        )
    return {
        "status": "incomplete" if not pairs else "candidate" if len(pairs) == 1 else "ambiguous",
        "candidates": pairs,
        "markers": markers,
    }


def pending_days(db):
    """Local navigation only. A date-scoped MCP read must stay date-scoped."""
    return [
        row[0]
        for row in db.execute("""
        SELECT DISTINCT json_extract(payload, '$.day') AS day FROM records
        WHERE kind='workout_note' AND json_extract(payload, '$.status')='pending'
        ORDER BY day DESC
    """)
    ]


def day_view(db, day):
    rows = db.execute(
        """SELECT id, revision, payload FROM records
           WHERE kind='workout_note' AND json_extract(payload,'$.day')=? ORDER BY updated DESC,id""",
        (day.isoformat(),),
    )
    notes = [dict(row) | {"payload": json.loads(row["payload"])} for row in rows]
    return candidates(db, day) | {"notes": notes}


def save_note(db, obj, draft, save):
    if obj.note_id:
        existing = record(db, obj.note_id, "workout_note")
        if obj.draft is None and obj.text == existing["payload"]["text"]:
            draft = WorkoutNote.model_validate(existing["payload"]).draft
        if existing["payload"]["status"] != "pending":
            raise ValueError("Confirmed workout notes are already linked to a session")
    else:
        same = db.execute(
            """SELECT id,revision,payload FROM records WHERE kind='workout_note'
               AND json_extract(payload,'$.day')=? AND json_extract(payload,'$.source')=?
               AND json_extract(payload,'$.status')='pending' AND json_extract(payload,'$.text')=?""",
            (obj.day.isoformat(), obj.source, obj.text),
        ).fetchone()
        if same:
            if obj.draft is not None and WorkoutNote.model_validate(json.loads(same["payload"])).draft != draft:
                raise ValueError("Revise the existing draft with its note ID and expected revision")
            return {"id": same["id"], "revision": same["revision"]}
    note = WorkoutNote(day=obj.day, source=obj.source, text=obj.text, draft=draft)
    return save(
        "workout_note", note.model_dump(mode="json", exclude_none=True), obj.note_id, obj.expected_revision
    )


def confirm_note(db, obj, save, append):
    original = record(db, obj.note_id, "workout_note")
    note = WorkoutNote.model_validate(original["payload"])
    if original["revision"] != obj.expected_revision or note.status != "pending":
        raise ValueError("Note changed; open its latest revision")
    pair = next(
        (
            p
            for p in candidates(db, note.day)["candidates"]
            if p["warmup"]["id"] == obj.warmup_id and p["cooldown"]["id"] == obj.cooldown_id
        ),
        None,
    )
    if not pair:
        raise ValueError("Selected Garmin activities no longer form a candidate pair for this workout day")
    if not note.draft.exercises:
        raise ValueError("Clarify at least one exercise in the pending note before attaching it")
    boundaries = db.execute(
        """SELECT session,payload FROM records WHERE kind='bookends' AND
           (json_extract(payload,'$.warmup_id') IN (?,?) OR json_extract(payload,'$.cooldown_id') IN (?,?))""",
        (obj.warmup_id, obj.cooldown_id, obj.warmup_id, obj.cooldown_id),
    ).fetchall()
    if boundaries:
        saved = Bookends.model_validate_json(boundaries[0]["payload"])
        if len(boundaries) != 1 or (saved.warmup_id, saved.cooldown_id) != (obj.warmup_id, obj.cooldown_id):
            raise ValueError("A selected Garmin activity already belongs to a different reviewed workout")
        sid = saved.session
        repeated = db.execute(
            """SELECT id FROM records WHERE kind='workout_note' AND session=?
               AND json_extract(payload,'$.text')=?""",
            (sid, note.text),
        ).fetchone()
        if repeated:
            raise ValueError("This note text is already attached to the selected workout")
    else:
        session = Session(at=pair["warmup"]["at"], until=pair["cooldown"]["until"], zone=str(tz()))
        sid = save("session", session.model_dump(exclude_none=True))["id"]
        link = Bookends(
            session=sid,
            warmup_id=obj.warmup_id,
            cooldown_id=obj.cooldown_id,
            work_start=pair["work_start"],
            work_end=pair["work_end"],
        )
        save("bookends", link.model_dump())
    exercises, sets = append(sid, note.draft)
    exercise_ids = [e["id"] for e in exercises]
    set_ids = [s["id"] for s in sets]
    data = WorkoutNote.model_validate(
        note.model_dump()
        | {
            "status": "confirmed",
            "session": sid,
            "exercise_ids": exercise_ids,
            "set_ids": set_ids,
        }
    )
    saved_note = save(
        "workout_note", data.model_dump(mode="json", exclude_none=True), obj.note_id, obj.expected_revision
    )
    return {
        "session": sid,
        "exercises": exercise_ids,
        "sets": set_ids,
        "note_id": saved_note["id"],
        "revision": saved_note["revision"],
    }
