import json
import re
from datetime import datetime
from itertools import pairwise
from statistics import mean, median

from pydantic import ValidationError

from . import bookends
from .models import (
    Confirm,
    ConfirmWorkoutNote,
    Correction,
    Draft,
    DraftExercise,
    Exercise,
    ExerciseSet,
    Finish,
    Goal,
    Marker,
    Measurement,
    Narration,
    NoteDraft,
    NoteExercise,
    Observation,
    SaveWorkoutNote,
    Session,
    SetDetail,
    Sync,
)
from .store import digest, now, packed, record, save_record

CATALOG = {
    "deadlift": ["barbell deadlift"],
    "dead hang": ["hang", "bar hang"],
    "treadmill": ["treadmill walk"],
    "elliptical": ["cross trainer"],
    "dumbbell press": ["db press"],
    "pull-up": ["pull up", "pullup"],
}
OPS = {
    "start_workout_session": Session,
    "record_exercise": Exercise,
    "record_exercise_set": ExerciseSet,
    "record_workout_marker": Marker,
    "finish_workout_session": Finish,
    "submit_workout_narration": Narration,
    "save_workout_note": SaveWorkoutNote,
    "confirm_workout_note": ConfirmWorkoutNote,
    "correct_exercise_record": Correction,
    "record_body_measurement": Measurement,
    "record_health_observation": Observation,
    "set_personal_goal": Goal,
    "confirm_workout_reconciliation": Confirm,
    "sync_garmin": Sync,
}


def catalog(store):
    path = store.root / "state/exercises.json"
    return CATALOG | (json.loads(path.read_text()) if path.exists() else {})


def canonical(store, name):
    name = " ".join(name.casefold().split())
    for base, aliases in catalog(store).items():
        if name in (base, *aliases):
            return base
    return name


def parse(text):
    exercises = []
    questions = []
    for phrase in re.split(r"[;\n]+", text.strip()):
        line = phrase.strip(" .")
        m = re.fullmatch(
            r"(.+?)\s+(\d+)\s*[x×]\s*(\d+)(?:\s*(?:@|at)\s*(\d+(?:\.\d+)?)\s*kg(?:\s+(total|per dumbbell|machine))?)?",
            line,
            re.IGNORECASE,
        )
        timed = re.fullmatch(
            r"(.+?)\s+(\d+(?:\.\d+)?)\s*(s|sec|seconds|min|minutes)(?:\s+(warm[ -]?up|cool[ -]?down))?",
            line,
            re.IGNORECASE,
        )
        if m and 1 <= int(m[2]) <= 100:
            convention = (m[5] or "unspecified").lower().replace(" ", "_")
            sets = [
                SetDetail(reps=int(m[3]), kg=float(m[4]) if m[4] else None, convention=convention)
                for _ in range(int(m[2]))
            ]
            exercises.append(DraftExercise(name=m[1], sets=sets))
            if m[4] and not m[5]:
                questions.append(f"Is the load for {m[1][:80]} total, per dumbbell or machine-reported?")
        elif timed:
            seconds = float(timed[2]) * (60 if timed[3].lower().startswith("min") else 1)
            phase = timed[4].lower() if timed[4] else ""
            field = "hold_s" if "hang" in timed[1].lower() or "hold" in timed[1].lower() else "duration_s"
            exercises.append(
                DraftExercise(
                    name=timed[1],
                    phase="warm_up" if phase.startswith("warm") else "cool_down" if phase else "work",
                    sets=[SetDetail(**{field: seconds})],
                )
            )
        elif line:
            questions.append("Clarify exercise, set count and reps or duration: " + line[:96])
    return Draft(exercises=exercises, questions=questions)


def parse_note(text):
    """Parse common pasted workout-log notation and retain questions for free prose."""
    exercises, questions = [], []
    for raw in re.split(r"[;\n]+", text):
        line = raw.strip().replace("**", "").strip(" .")
        if not line:
            continue
        if len(exercises) >= 100 or len(questions) >= 99:
            questions.append("Split the remaining entries into another note for review.")
            break
        line = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line)
        explicit_name = re.match(r"^exercise\s*:\s*(.+)$", line, re.IGNORECASE)
        if explicit_name:
            line = explicit_name[1].strip()
        cleaned = re.sub(r"\s*[:–—-]\s*(?=\d+\s*(?:[x×]|sets?\b))", " ", line, count=1, flags=re.IGNORECASE)
        cleaned = re.sub(r"(\d+)\s+sets?\s+(?:of\s+)?(\d+)", r"\1x\2", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"(\d+)\s+reps?\b", r"\1", cleaned, flags=re.IGNORECASE)
        try:
            drafted = parse(cleaned)
            if drafted.exercises:
                exercises.extend(NoteExercise.model_validate(e.model_dump()) for e in drafted.exercises)
                questions.extend(drafted.questions)
            elif (
                explicit_name
                and re.fullmatch(r"[^\d;]{1,100}", line)
                or line.casefold() in CATALOG
                or any(line.casefold() in aliases for aliases in CATALOG.values())
            ):
                exercises.append(NoteExercise(name=line))
            else:
                questions.extend(drafted.questions)
        except ValidationError:
            questions.append("Review the exercise name, rep count, or load on this line: " + line[:80])
    return NoteDraft(exercises=exercises, questions=questions)


def seconds(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


def interval_stats(db, a, b):
    rows = db.execute(
        "SELECT at,value FROM observations WHERE metric='heart_rate' AND kind='sample' AND at>=? AND at<? AND value IS NOT NULL ORDER BY at",
        (a, b),
    ).fetchall()
    values = [r["value"] for r in rows]
    gaps = [seconds(x["at"], y["at"]) for x, y in pairwise(rows)]
    duration = seconds(a, b)
    support = sum(min(g, 10) for g in gaps)
    return {
        "duration_s": duration,
        "samples": len(rows),
        "mean_bpm": round(mean(values), 1) if values else None,
        "peak_bpm": max(values, default=None),
        "min_bpm": min(values, default=None),
        "coverage_pct": round(100 * support / duration, 1) if duration else None,
        "coverage_method": "Intervals between samples capped at 10 s; no extrapolation",
        "median_gap_s": median(gaps) if gaps else None,
        "distribution_bpm": {
            str(k): sum(k <= v < k + 10 for v in values)
            for k in sorted({int(v // 10) * 10 for v in values})
        },
    }


def preview(db, sid):
    session = record(db, sid, "session")["payload"]
    sets = [
        dict(r) | {"data": json.loads(r["payload"])}
        for r in db.execute(
            "SELECT * FROM records WHERE session=? AND kind='set' ORDER BY json_extract(payload,'$.order'),id",
            (sid,),
        )
    ]
    end = session.get("until")
    if not end:
        end = now()
    activities = [
        dict(r)
        for r in db.execute(
            "SELECT id,metric,at,until FROM observations WHERE kind='activity' AND at>=? AND until<=? ORDER BY at",
            (session["at"], end),
        )
    ]
    markers = [
        dict(r) | {"details": json.loads(r["extra"])}
        for r in db.execute(
            "SELECT id,metric,at,until,extra FROM observations WHERE kind='marker' AND at>=? AND at<=? ORDER BY at",
            (session["at"], end),
        )
    ]
    for row in db.execute(
        "SELECT id,at,payload FROM records WHERE session=? AND kind='marker' ORDER BY at", (sid,)
    ):
        if session["at"] <= row["at"] <= end:
            payload = json.loads(row["payload"])
            markers.append(
                {
                    "id": row["id"],
                    "metric": "user_marker",
                    "at": row["at"],
                    "until": None,
                    "label": payload["label"],
                    "details": {"label": payload["label"], "source": "user"},
                }
            )
    markers.sort(key=lambda item: item["at"])
    boundary = db.execute(
        "SELECT payload FROM records WHERE kind='bookends' AND session=?", (sid,)
    ).fetchone()
    link = json.loads(boundary["payload"]) if boundary else None
    work_start, work_end = (link["work_start"], link["work_end"]) if link else (session["at"], end)
    notes = [
        dict(n) | {"payload": json.loads(n["payload"])}
        for n in db.execute(
            "SELECT id,revision,payload FROM records WHERE kind='workout_note' AND session=? ORDER BY updated",
            (sid,),
        )
    ]
    working = [
        m
        for m in markers
        if m["metric"] == "set"
        and m["details"].get("set_type") in ("active", 1)
        and m["until"]
        and work_start <= m["at"] < m["until"] <= work_end
    ]
    pauses = [
        m["at"]
        for m in markers
        if m["metric"] == "event"
        and m["details"].get("event") == "timer"
        and "stop" in str(m["details"].get("event_type"))
    ]
    exercises = {
        r["id"]: json.loads(r["payload"])
        for r in db.execute("SELECT * FROM records WHERE session=? AND kind='exercise'", (sid,))
    }
    worksets = [r for r in sets if exercises[r["data"]["exercise"]]["phase"] == "work"]
    ordered = sorted(
        worksets, key=lambda r: (exercises[r["data"]["exercise"]]["order"], r["data"]["order"])
    )
    result = []
    order_keys = [(exercises[r["data"]["exercise"]]["order"], r["data"]["order"]) for r in ordered]
    sequence = (
        len(working) == len(ordered)
        and len(set(order_keys)) == len(order_keys)
        and all(x["until"] <= y["at"] for x, y in pairwise(working))
        and all(not r["data"].get("marker") and not r["data"].get("at") for r in ordered)
    )
    for item in sets:
        data = item["data"]
        exercise = exercises[data["exercise"]]
        match = None
        method = None
        reason = None
        candidates = []
        if data.get("at") and data.get("until"):
            match = (data["at"], data["until"])
            method = "reviewed" if data.get("review_reason") else "explicit_time"
        elif data.get("marker"):
            candidates = [m for m in markers if m["id"] == data["marker"] and m["metric"] in ("lap", "set")]
            if (
                len(candidates) == 1
                and candidates[0]["until"]
                and candidates[0]["until"] > candidates[0]["at"]
            ):
                match = (candidates[0]["at"], candidates[0]["until"])
                method = "explicit_marker"
        elif exercise["phase"] in ("warm_up", "cool_down"):
            possible = [
                a for a in activities if canonical_name(a["metric"]) == canonical_name(exercise["name"])
            ]
            edge = activities[:1] if exercise["phase"] == "warm_up" else activities[-1:]
            candidates = [a for a in edge if a in possible]
            if len(candidates) == 1:
                match = (candidates[0]["at"], candidates[0]["until"])
                method = "activity_boundary"
        elif sequence and item in ordered and not data.get("approx_at"):
            candidates = [working[ordered.index(item)]]
            match = (candidates[0]["at"], candidates[0]["until"])
            method = "ordered_sets"
        else:
            candidates = working
        if match and (
            not session["at"] <= match[0] < match[1] <= end or any(match[0] <= p < match[1] for p in pauses)
        ):
            reason = "Interval crosses a pause or lies outside the session"
            match = None
        result.append(
            {
                "set_id": item["id"],
                "revision": item["revision"],
                "exercise": exercise["name"],
                "phase": exercise["phase"],
                "order": exercise["order"],
                "set_order": data["order"],
                "details": data,
                "method": method if match else "unresolved",
                "confidence": "confirmed"
                if method in ("reviewed", "explicit_time", "explicit_marker") and match
                else "candidate"
                if match
                else "unresolved",
                "start": match[0] if match else None,
                "end": match[1] if match else None,
                "candidates": [m["id"] for m in candidates][:50],
                "discrepancy": reason or (None if match else "Insufficient unambiguous interval evidence"),
                "physiology": interval_stats(db, *match) if match else None,
            }
        )
    return {
        "session": sid,
        "bookends": link,
        "notes": notes,
        "exercises": sorted(
            ({"id": key, **fields} for key, fields in exercises.items()), key=lambda e: e["order"]
        ),
        "activities": activities,
        "sets": sorted(result, key=lambda x: (x["order"], x["set_order"])),
        "markers": markers[:400],
        "start": session["at"],
        "end": end,
    }


def canonical_name(name):
    return name.casefold().replace("_", " ").replace("indoor ", "").strip()


def perform(store, op, raw, key, actor="local"):
    if op not in OPS or not isinstance(key, str) or not 1 <= len(key) <= 160:
        raise ValueError("Unknown operation or invalid idempotency key")
    obj = OPS[op].model_validate(raw)
    payload = obj.model_dump(exclude_none=True)
    fingerprint = digest([actor, op, payload])
    with store.db(True) as db:
        previous = db.execute("SELECT * FROM requests WHERE key=?", (key,)).fetchone()
        if previous:
            if previous["digest"] != fingerprint:
                raise ValueError("Idempotency key reused for different input")
            result = json.loads(previous["result"])
        else:
            sid = payload.get("session")
            parent = record(db, sid, "session") if sid else None

            def save(kind, p, record_id=None, expected=None):
                return save_record(db, kind, p, op, actor, record_id, expected)

            def append(session_id, draft):
                exercises, sets = [], []
                first = db.execute(
                    "SELECT coalesce(max(json_extract(payload,'$.order')),0) FROM records WHERE session=? AND kind='exercise'",
                    (session_id,),
                ).fetchone()[0]
                for index, entry in enumerate(draft.exercises, first + 1):
                    exercise = Exercise(
                        session=session_id,
                        name=canonical(store, entry.name),
                        phase=entry.phase,
                        notes=getattr(entry, "notes", None),
                        reported_load=getattr(entry, "reported_load", None),
                        order=index,
                    )
                    saved = save("exercise", exercise.model_dump(exclude_none=True))
                    exercises.append(saved)
                    for n, detail in enumerate(entry.sets, 1):
                        item = ExerciseSet(
                            session=session_id,
                            exercise=saved["id"],
                            order=n,
                            **detail.model_dump(exclude_none=True),
                        )
                        sets.append(save("set", item.model_dump(exclude_none=True)))
                return exercises, sets

            if op == "sync_garmin":
                import uuid

                jid = uuid.uuid4().hex
                db.execute(
                    "INSERT INTO jobs VALUES(?,?,?,?,?,?)", (jid, "sync", "queued", now(), now(), "{}")
                )
                result = {"job_id": jid, "status": "queued"}
            elif op == "finish_workout_session":
                updated = Session.model_validate(parent["payload"] | {"until": obj.until})
                result = save("session", updated.model_dump(exclude_none=True), sid, obj.expected_revision)
            elif op == "correct_exercise_record" or op == "confirm_workout_reconciliation":
                original = record(db, obj.id if isinstance(obj, Correction) else obj.set_id, "set")
                data = original["payload"].copy()
                review = data.pop("review_reason", None)
                if isinstance(obj, Confirm):
                    if original["session"] != sid or not parent["payload"][
                        "at"
                    ] <= obj.start < obj.end <= parent["payload"].get("until", now()):
                        raise ValueError("Interval outside session")
                    changes = {"at": obj.start, "until": obj.end}
                    review = obj.reason
                else:
                    changes = obj.changes.model_dump(exclude_unset=True)
                    if not changes:
                        raise ValueError("Specify a correction")
                    if {"at", "until", "marker"} & changes.keys():
                        review = None
                new = ExerciseSet.model_validate(data | changes).model_dump(exclude_none=True)
                if review:
                    new["review_reason"] = review
                result = save("set", new, original["id"], obj.expected_revision)
            elif op == "submit_workout_narration":
                draft = parse(obj.text)
                if obj.use_ai:
                    from .providers import extract

                    draft = extract(store, obj.text, db)
                result = save("narration", payload | {"draft": draft.model_dump()})
                result["questions"] = draft.questions
                _, result["sets"] = append(sid, draft)
            elif op == "save_workout_note":
                result = bookends.save_note(db, obj, obj.draft or parse_note(obj.text), save)
            elif op == "confirm_workout_note":
                result = bookends.confirm_note(db, obj, save, append)
            elif op == "set_personal_goal":
                result = save(
                    "goal",
                    obj.model_dump(exclude={"id", "expected_revision"}),
                    obj.id,
                    obj.expected_revision,
                )
            else:
                kinds = {
                    Session: "session",
                    Exercise: "exercise",
                    ExerciseSet: "set",
                    Marker: "marker",
                    Measurement: "body",
                    Observation: "observation",
                }
                if isinstance(obj, Exercise):
                    payload["name"] = canonical(store, obj.name)
                if isinstance(obj, ExerciseSet) and record(db, obj.exercise, "exercise")["session"] != sid:
                    raise ValueError("Exercise belongs to another session")
                result = save(kinds[type(obj)], payload)
            db.execute("INSERT INTO requests VALUES(?,?,?)", (key, fingerprint, packed(result)))
    return result
