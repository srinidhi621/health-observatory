"""Small read model shared by the local dashboard and encrypted phone snapshot."""

import json
import re
from datetime import datetime
from pathlib import Path

from .store import atomic, packed, tz


def _training_records(db):
    # Read current revisions only. Never export narration, identifiers, or free-text notes.
    exercises, sets, goals = {}, {}, []
    for kind, rid, sid, raw in db.execute("""
        SELECT kind,id,session,payload FROM records WHERE kind IN ('exercise','set','goal')
        ORDER BY json_extract(payload,'$.order'),updated"""):
        obj = json.loads(raw)
        if kind == "exercise" and obj.get("phase", "work") == "work":
            exercises.setdefault(sid, []).append((rid, obj))
        elif kind == "set":
            fields = ("reps", "kg", "convention", "hold_s", "duration_s", "implements")
            detail = {k: obj[k] for k in fields if k in obj}
            # Preserve reported rep ranges only, never arbitrary notes.
            match = re.match(r"^(\d{1,4})[–-](\d{1,4}) reps\b", obj.get("notes", ""))
            if match:
                detail["notes"] = match[0]
            sets.setdefault(obj["exercise"], []).append(detail)
        elif kind == "goal":
            goals.append({key: obj[key] for key in ("metric", "target", "unit", "due")})
    return exercises, sets, goals


def snapshot(store):
    zone = tz()

    def local(t):
        return datetime.fromisoformat(t).astimezone(zone)

    days, activities, sessions = {}, [], []
    with store.db() as db:
        for at, metric, value in db.execute("""
            SELECT at,metric,value FROM observations WHERE kind='daily' AND value IS NOT NULL
            AND metric IN ('steps','resting_hr','sleep_score','hrv','stress','body_battery','sleep_duration')
            ORDER BY at,ingested"""):
            key = "sleep_seconds" if metric == "sleep_duration" else metric
            days.setdefault(str(local(at).date()), {})[key] = value
        for at, until, name in db.execute("""
            SELECT at,until,metric FROM observations WHERE kind='activity' ORDER BY at"""):
            start = local(at)
            seconds = round((local(until) - start).total_seconds()) if until else None
            activities.append(
                {
                    "day": str(start.date()),
                    "time": start.strftime("%H:%M"),
                    "name": name.replace("_", " ").capitalize(),
                    "seconds": seconds,
                }
            )
        exercises, sets, goals = _training_records(db)
        for sid, raw in db.execute("SELECT id,payload FROM records WHERE kind='session' ORDER BY at"):
            session = json.loads(raw)
            start = local(session["at"])
            if not session.get("until"):
                continue
            movements = []
            for rid, obj in exercises.get(sid, []):
                entry = {"name": obj["name"], "sets": sets.get(rid, [])}
                if obj.get("reported_load"):
                    entry["reported_load"] = obj["reported_load"]
                movements.append(entry)
            sessions.append(
                {
                    "day": str(start.date()),
                    "time": start.strftime("%H:%M"),
                    "minutes": round((local(session["until"]) - start).total_seconds() / 60),
                    "exercises": movements,
                }
            )
        last = db.execute(
            "SELECT status,updated FROM jobs WHERE kind='sync' ORDER BY updated DESC LIMIT 1"
        ).fetchone()
        day = db.execute("SELECT min(day) FROM watermarks").fetchone()[0]
        pending = db.execute("""SELECT count(*) FROM records WHERE kind='workout_note'
            AND json_extract(payload,'$.status')='pending'""").fetchone()[0]
    return {
        "synthetic": store.synthetic,
        "asOf": datetime.now(zone).isoformat(timespec="seconds"),
        "zone": str(zone),
        "days": days,
        "activities": activities,
        "sessions": sessions,
        "goals": goals,
        "sync": {
            "day": day or (max(days, default=None) if store.synthetic else None),
            "status": last[0] if last else "offline",
            "updated": last[1] if last else None,
            "pending": pending,
        },
    }


def render(data):
    template = Path(__file__).with_name("progress.html").read_text()
    if template.count("/*PROGRESS_DATA*/") != 1:
        raise ValueError("Dashboard template missing")
    return template.replace("/*PROGRESS_DATA*/", packed(data).replace("<", r"\u003c"))


def export(store, data=None):
    if data is None:
        data = snapshot(store)
    if data["synthetic"] is not store.synthetic:
        raise ValueError("Snapshot environment mismatch")
    path = store.root / "exports/progress.html"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    page = render(data).replace(
        "</body>",
        """<script>
    document.getElementById("log-workout").onclick=()=>location.href="http://127.0.0.1:8501/";
    </script></body>""",
    )
    atomic(path, page.encode())
    return path
