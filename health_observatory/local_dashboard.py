"""Loopback workout dashboard for installations without Streamlit."""

import hmac
import json
import secrets
from datetime import date, datetime, time, timedelta
from html import escape
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import WSGIRequestHandler, make_server

from .analytics import query
from .bookends import day_view, pending_days
from .dashboard_helpers import draft_rows, local_datetime, marker_label, pair_label
from .dashboard_sync import latest_sync, start_sync
from .store import stamp, tz
from .workouts import perform

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f5f6f2;color:#1d302b;font:16px/1.5 system-ui,sans-serif}
main{max-width:960px;margin:auto;padding:28px clamp(16px,5vw,56px) 80px}header,section{margin:28px 0}
nav{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid #ccd5ce;padding:6px 0 18px}
a{color:#176650}h1{font-size:clamp(2.2rem,6vw,3.5rem);line-height:1.1;letter-spacing:-.055em;margin:24px 0 8px}
h2{font-size:1.35rem;margin:0 0 12px}h3{font-size:1.05rem}p{margin:8px 0 16px}section,article{background:white;border:1px solid #d8dfd8;border-radius:14px;padding:20px}
article{margin:12px 0}label{display:block;margin:12px 0 4px;font-weight:600}textarea,input,select,button{font:inherit}
textarea,input,select{border:1px solid #acbcb4;border-radius:6px;padding:8px;background:#fff;color:#1d302b;max-width:100%}
textarea{display:block;width:100%;min-height:85px}button{padding:8px 14px;border:0;background:#176650;color:white;border-radius:7px;cursor:pointer;margin:10px 0 0}
button:focus,a:focus,input:focus,select:focus,textarea:focus{outline:3px solid #7ab8a7;outline-offset:2px}
ol,ul{padding-left:1.5rem}.notice{border-left:4px solid #558c74;padding:10px 14px;background:#eaf2ea}.muted{color:#53675f}
table{border-collapse:collapse;width:100%;font-size:.92rem}td,th{border-bottom:1px solid #e1e6e2;text-align:left;padding:8px 5px}
pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}.scroll{overflow-x:auto}details{margin:14px 0}summary{cursor:pointer}nav.days{justify-content:flex-start;align-items:center;border:0;padding:12px 0 0}.days a{padding:4px 0}.days{display:flex;flex-wrap:wrap;gap:8px 16px}
"""


def safe(value):
    return escape(str(value), quote=True)


def hidden(name, value):
    return f'<input type="hidden" name="{safe(name)}" value="{safe(value)}">'


def fields(day, token):
    return hidden("day", day) + hidden("token", token) + hidden("key", secrets.token_hex(16))


def table(rows):
    if not rows:
        return ""
    headers = [key for key in rows[0] if any(row.get(key) is not None for row in rows)]
    heading = "".join(f"<th>{safe(name)}</th>" for name in headers)
    body = "".join(
        "<tr>"
        + "".join(
            f"<td>{safe(row.get(name)) if row.get(name) is not None else '—'}</td>" for name in headers
        )
        + "</tr>"
        for row in rows
    )
    return (
        f'<div class="scroll"><table><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table></div>'
    )


def note_panel(note, candidates, day, token):
    payload = note["payload"]
    confirmed = bool(payload.get("session"))
    status = "Confirmed" if confirmed else "Pending review"
    parts = [
        f"<article><h3>{safe(payload['source'].capitalize())} · {status}</h3>",
        f"<pre>{safe(payload['text'])}</pre>",
    ]
    entries = draft_rows(payload)
    parts.append(table(entries))
    for question in payload.get("draft", {}).get("questions", []):
        parts.append(f'<p class="notice">{safe(question)}</p>')
    if confirmed:
        link = "/workout?" + urlencode({"id": payload["session"]})
        parts.append(f'<p><a href="{safe(link)}">Open reviewed workout</a></p>')
    else:
        revision = hidden("note_id", note["id"]) + hidden("expected_revision", note["revision"])
        txt_id = "edit-" + safe(note["id"])
        parts.extend(
            [
                '<details><summary>Edit note (changing text replaces the exercise draft with a fresh parse)</summary><form method="post" action="/note">',
                fields(day, token),
                revision,
                hidden("source", payload["source"]),
                f'<label for="{txt_id}">Workout note</label><textarea id="{txt_id}" name="text" maxlength="8000" required>{safe(payload["text"])}</textarea>',
                "<button>Update note</button></form></details>",
            ]
        )
        if entries and candidates:
            select_id = "pair-" + safe(note["id"])
            parts.extend(
                [
                    '<form method="post" action="/confirm">',
                    fields(day, token),
                    revision,
                    f'<label for="{select_id}">Warmup → cooldown</label><select id="{select_id}" name="pair" required>',
                    '<option value="">Choose the recorded activities</option>',
                ]
            )
            for pair in candidates:
                ids = json.dumps([pair["warmup"]["id"], pair["cooldown"]["id"]])
                parts.append(f'<option value="{safe(ids)}">{safe(pair_label(pair))}</option>')
            parts.append(
                '</select><p class="muted">Confirming links the note to this workout. Individual set times remain open for review.</p><button>Confirm workout</button></form>'
            )
    return "".join(parts) + "</article>"


def render_day(store, day, token, message=""):
    """Render the local workout day, including the editable note review."""
    with store.db() as db:
        data = day_view(db, date.fromisoformat(day))
        candidates = data["candidates"]
        pending = pending_days(db)
        recent = db.execute(
            "SELECT at FROM observations WHERE kind='activity' ORDER BY at DESC LIMIT 500"
        ).fetchall()
        first = datetime.combine(date.fromisoformat(day), time.min, tz())
        activity_rows = db.execute(
            "SELECT metric,at,until FROM observations WHERE kind='activity' AND at>=? AND at<? ORDER BY at",
            (stamp(first), stamp(first + timedelta(days=1))),
        ).fetchall()
    recent_days = list(dict.fromkeys(local_datetime(row["at"]).date().isoformat() for row in recent))[:30]
    preview_link = (
        '<a href="/overview">Historical overview</a>'
        if (store.root / "exports" / "overview.html").is_file()
        else ""
    )
    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Workout log · Health Observatory</title>',
        f"<style>{CSS}</style></head><body><main><nav><strong>Health Observatory</strong><a href="/progress">Progress</a>{preview_link}</nav>",
        "<header><h1>Workout log</h1><p>Save your exercises now. Match them to Garmin when both recordings are available.</p></header>",
    ]
    if store.synthetic:
        parts.append('<p class="notice">Synthetic demo data.</p>')
    if message:
        parts.append(f'<p class="notice" role="status">{safe(message)}</p>')
    parts.append(
        f'<form method="get" action="/"><label for="day">Workout date</label><input type="date" id="day" name="day" value="{safe(day)}" required> <button>Show day</button></form>'
    )
    if pending:
        parts.append('<nav class="days" aria-label="Pending workout notes"><strong>Pending review</strong>')
        for pending_day in pending:
            label = date.fromisoformat(pending_day).strftime("%d %b %Y")
            if pending_day == day:
                parts.append(f'<a href="#notes" aria-current="date">{label}</a>')
            else:
                parts.append(f'<a href="/?day={safe(pending_day)}#notes">{label}</a>')
        parts.append("</nav>")
    if recent_days:
        parts.append('<details><summary>Recent Garmin activity dates</summary><p class="days">')
        for observed in recent_days:
            parts.append(f'<a href="/?day={safe(observed)}">{safe(observed)}</a>')
        parts.append("</p></details>")
    parts.append("<section><h2>Garmin activities</h2>")
    if not store.synthetic:
        sync = latest_sync(store)
        if sync:
            updated = local_datetime(sync["updated"]).strftime("%d %b · %H:%M")
            parts.append(f'<p role="status">{safe(sync["message"])} <small>{updated}</small></p>')
        parts.extend(
            [
                '<form method="post" action="/sync">',
                fields(day, token),
                '<p class="muted">Sync your watch to Garmin Connect first, then fetch the latest activities.</p>',
                "<button>Sync Garmin</button> ",
                f'<a href="/?day={safe(day)}">Refresh Garmin status</a></form>',
            ]
        )
    if activity_rows:
        parts.append(
            "<ol>" + "".join(f"<li>{safe(marker_label(dict(row)))}</li>" for row in activity_rows) + "</ol>"
        )
    if candidates:
        parts.append(
            f"<p>{'Suggested marker pair' if len(candidates) == 1 else 'Possible marker pairs'}</p><ul>"
        )
        for pair in candidates:
            details = " · ".join(pair.get("evidence", []))
            parts.append(
                f'<li>{safe(pair_label(pair))}<br><small class="muted">{safe(details)}</small></li>'
            )
        parts.append("</ul>")
    else:
        parts.append(
            "<p>No complete pair is available yet. You can review saved notes after the next Garmin sync.</p>"
        )
    parts.append("</section>")
    if data["notes"]:
        parts.append('<section id="notes"><h2>Saved notes</h2>')
        parts.extend(note_panel(note, candidates, day, token) for note in data["notes"])
        parts.append("</section>")
    parts.extend(
        [
            '<section><h2>Add a workout note</h2><form method="post" action="/note">',
            fields(day, token),
            '<label for="source">Note source</label><select id="source" name="source"><option value="dot">Dot</option><option value="grok">Grok</option><option value="manual">Manual</option></select>',
            '<label for="text">Exercises from your note</label><textarea id="text" name="text" maxlength="8000" placeholder="Row 3x10 at 20 kg machine; dead hang 15 seconds" required></textarea><button>Save note for review</button></form></section>',
        ]
    )
    parts.append("</main></body></html>")
    return "".join(parts)


def render_session(store, session):
    workout = query(store, "get_workout_session", {"session": session})["data"]
    first, last = local_datetime(workout["start"]), local_datetime(workout["end"])
    rows = []
    for entry in workout["sets"]:
        detail = entry["details"]
        interval = None
        if entry.get("start") and entry.get("end"):
            interval = "–".join(local_datetime(entry[k]).strftime("%H:%M:%S") for k in ("start", "end"))
        rows.append(
            {
                "Exercise": entry["exercise"],
                "Set": entry["set_order"],
                "Reps": detail.get("reps"),
                "Load (kg)": detail.get("kg"),
                "Timing": entry.get("confidence"),
                "Interval": interval,
                "Mean HR": (entry.get("physiology") or {}).get("mean_bpm"),
            }
        )
    markers = [
        {"Marker": row["metric"], "Local time": local_datetime(row["at"]).strftime("%H:%M:%S")}
        for row in workout["markers"]
    ]
    exercises = ", ".join(exercise["name"] for exercise in workout.get("exercises", []))
    demo = '<p class="notice">Synthetic demo data.</p>' if store.synthetic else ""
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
        f'content="width=device-width,initial-scale=1"><title>Reviewed workout</title><style>{CSS}</style></head><body><main>'
        f'<nav><strong>Health Observatory</strong><a href="/?day={first.date().isoformat()}">Back to workout log</a></nav>'
        f"<h1>Reviewed workout</h1>{demo}<p>{first:%d %b %Y · %H:%M}–{last:%H:%M} · {safe(str(tz()))}</p>"
        f"<section><h2>Exercises</h2><p>{safe(exercises)}</p>{table(rows)}</section>"
        f"<details><summary>Garmin and journal markers ({len(markers)})</summary>{table(markers)}</details>"
        "</main></body></html>"
    )


def application(store, port):
    token = secrets.token_urlsafe(32)
    hostnames = {f"localhost:{port}", f"127.0.0.1:{port}"}
    messages = {
        "saved": "Note saved locally for review.",
        "confirmed": "Workout confirmed.",
        "review": "Could not save this change. Review the latest note and selected markers.",
        "sync": "Sync requested. The latest Garmin status appears below.",
        "sync_error": "Could not start the Garmin sync. Refresh the status and try again.",
    }

    def handle(env, start_response):
        def response(status, body, extra=(), snapshot=False):
            content = body.encode() if isinstance(body, str) else body
            policy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
            if snapshot == "local":
                policy += "; script-src 'unsafe-inline'"
            elif snapshot:
                policy += "; sandbox allow-scripts; script-src 'unsafe-inline'"
            headers = [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(content))),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", policy),
            ]
            start_response(status, headers + list(extra))
            return [content]

        method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
        if env.get("HTTP_HOST") not in hostnames:
            return response("403 Forbidden", "Local access only.")
        if method == "GET":
            if path == "/progress":
                from .progress import render, snapshot
                page = render(snapshot(store)).replace("</body>", """<script>
                document.getElementById('log-workout').onclick=()=>location.href='/';
                </script></body>""")
                return response("200 OK", page, snapshot="local")
            if path == "/overview":
                preview = store.root / "exports" / "overview.html"
                if preview.is_file():
                    return response("200 OK", preview.read_bytes(), snapshot=True)
            if path == "/workout":
                try:
                    args = parse_qs(env["QUERY_STRING"], max_num_fields=2)
                    return response("200 OK", render_session(store, args["id"][0]))
                except (KeyError, ValueError):
                    return response("404 Not Found", "Unknown workout.")
            if path != "/":
                return response("404 Not Found", "Unknown page.")
            try:
                params = parse_qs(env["QUERY_STRING"], max_num_fields=5)
                day = date.fromisoformat(params["day"][0]) if "day" in params else datetime.now(tz()).date()
            except ValueError:
                return response("400 Bad Request", "Invalid workout date.")
            msg = messages.get(params.get("status", [""])[0], "")
            return response("200 OK", render_day(store, day.isoformat(), token, msg))
        if method != "POST" or path not in ("/note", "/confirm", "/sync"):
            return response("405 Method Not Allowed", "Unsupported operation.")
        origin = env.get("HTTP_ORIGIN")
        if origin and origin != f"http://{env['HTTP_HOST']}":
            return response("403 Forbidden", "Local access only.")
        try:
            length = int(env.get("CONTENT_LENGTH") or 0)
            if (
                not 1 <= length <= 128000
                or env.get("CONTENT_TYPE", "").split(";")[0] != "application/x-www-form-urlencoded"
            ):
                return response("400 Bad Request", "Invalid form.")
            params = parse_qs(env["wsgi.input"].read(length).decode("utf-8"), max_num_fields=12)
            form = {key: value[0] for key, value in params.items() if len(value) == 1}
            if not hmac.compare_digest(form.get("token", "").encode(), token.encode()):
                return response("403 Forbidden", "Reload the page and try again.")
            day = date.fromisoformat(form["day"]).isoformat()
            key = form["key"]
            if path == "/sync":
                op, status, payload = "sync_garmin", "sync", {}
            elif path == "/note":
                payload = {"day": day, "source": form["source"], "text": form["text"]}
                if "note_id" in form:
                    payload.update(
                        note_id=form["note_id"], expected_revision=int(form["expected_revision"])
                    )
                op, status = "save_workout_note", "saved"
            else:
                warmup, cooldown = json.loads(form["pair"])
                payload = {
                    "note_id": form["note_id"],
                    "expected_revision": int(form["expected_revision"]),
                    "warmup_id": warmup,
                    "cooldown_id": cooldown,
                }
                op, status = "confirm_workout_note", "confirmed"
        except (KeyError, TypeError, ValueError):
            return response("400 Bad Request", "Invalid form. Reload the workout day.")
        try:
            if op == "sync_garmin":
                start_sync(store, key)
            else:
                perform(store, op, payload, key)
        except (ValueError, OSError):
            status = "sync_error" if op == "sync_garmin" else "review"
        location = "/?" + urlencode({"day": day, "status": status})
        return response("303 See Other", "", [("Location", location)])

    return handle


def serve(store, port):
    class QuietHandler(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    with make_server("127.0.0.1", port, application(store, port), handler_class=QuietHandler) as server:
        print(f"Health Observatory workout dashboard at http://127.0.0.1:{port}", flush=True)
        server.serve_forever()
