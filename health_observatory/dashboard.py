"""Local Streamlit dashboard for Garmin and strength training data.

The dashboard only reads the observatory's local store. Mutations are routed
through the same versioned workout and goal operations used by the CLI/MCP.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta

import plotly.graph_objects as go
import streamlit as st

from health_observatory.analytics import FILTERS, chart_window, query
from health_observatory.bookends import pending_days
from health_observatory.dashboard_helpers import (
    chart_days,
    draft_rows,
    fmt,
    iso_local,
    local_datetime,
    marker_label,
    metric_rows,
    pair_label,
    rolling_avg,
    workout_figure,
)
from health_observatory.dashboard_sync import latest_sync, start_sync
from health_observatory.store import Store, tz
from health_observatory.workouts import perform, preview

st.set_page_config(page_title="Health Observatory", page_icon="◉", layout="wide",
                   initial_sidebar_state="expanded")

st.markdown("""
<style>
  :root { --ink:#17211f; --muted:#65736f; --line:#e4ebe8; --panel:#fff; --accent:#156d5d; }
  .stApp { background:linear-gradient(180deg,#f5f8f6 0%,#f7f9f8 260px); color:var(--ink); }
  [data-testid="stHeader"] { background:transparent; }
  [data-testid="stSidebar"] { background:#f0f5f2; border-right:1px solid var(--line); }
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { color:#32413c; }
  .hero { padding:1.1rem 0 .3rem 0; }
  .eyebrow { color:#257763; text-transform:uppercase; letter-spacing:.14em; font-size:.72rem; font-weight:750; }
  .hero h1 { color:#17211f; letter-spacing:-.035em; font-size:2.05rem; margin:.22rem 0 .2rem 0; }
  .subtle { color:#65736f; font-size:.94rem; }
  div[data-testid="stMetric"] { background:var(--panel); border:1px solid var(--line); padding:1rem 1.1rem; border-radius:14px; box-shadow:0 2px 10px #17392a08; }
  div[data-testid="stMetricLabel"] { color:#65736f; }
  div[data-testid="stMetricValue"] { color:#17211f; }
  div[data-testid="stVerticalBlock"] > div:has(> div > .section-card) { background:#fff; border:1px solid var(--line); border-radius:14px; }
  .section-card { color:#52615c; font-size:.9rem; }
  [data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:12px; overflow:hidden; }
  .empty-state { padding:1.1rem 1.25rem; border:1px dashed #bdcbc5; border-radius:14px; color:#596861; background:#fbfdfc; }
  .stButton > button[kind="primary"] { background:#156d5d; border-color:#156d5d; }
  @media (max-width: 760px) { .hero h1 {font-size:1.65rem;} }
</style>
""", unsafe_allow_html=True)


@st.cache_resource(show_spinner=False)
def get_store() -> Store:
    return Store()


def page_header(title: str, description: str = "") -> None:
    st.markdown(f'<div class="hero"><h1>{title}</h1><div class="subtle">{description}</div></div>',
                unsafe_allow_html=True)


def empty(message: str, detail: str = "") -> None:
    suffix = f"<br><span>{detail}</span>" if detail else ""
    st.markdown(f'<div class="empty-state">{message}{suffix}</div>', unsafe_allow_html=True)


def banner(store: Store) -> None:
    if store.synthetic:
        st.warning("Synthetic demo data is active. Treat every displayed value as test data.", icon="⚠️")


def run_query(op: str, params: dict | None = None) -> dict:
    try:
        return query(get_store(), op, params or {})
    except Exception as exc:  # noqa: BLE001 - surface query failures inside the local UI
        st.error(f"Could not load {op.replace('_', ' ')}: {exc}")
        return {"data": [], "synthetic": get_store().synthetic}


def records(kind: str, limit: int = 500) -> list[dict]:
    store = get_store()
    with store.db() as db:
        rows = db.execute("SELECT id,revision,at,session,payload,updated FROM records WHERE kind=? ORDER BY at DESC LIMIT ?",
                          (kind, limit)).fetchall()
    return [dict(row) | {"payload": json.loads(row["payload"])} for row in rows]


def all_sessions(limit: int = 300) -> list[dict]:
    return records("session", limit)


def frame_rows(data: list[dict], columns: list[tuple[str, str]] | None = None):
    import pandas as pd
    df = pd.DataFrame(data)
    if columns:
        keep = [key for key, _ in columns if key in df.columns]
        df = df[keep].rename(columns=dict(columns))
    return df


def latest_by_metric(data: list[dict]) -> dict[str, dict]:
    latest = {}
    for row in data:
        metric = row.get("metric")
        if metric and row.get("value") is not None and (metric not in latest or row["day"] > latest[metric]["day"]):
            latest[metric] = row
    return latest


def chart_daily(data: list[dict], metrics: list[tuple[str, str]], title: str, *, y_title: str = "Value",
                height: int = 340) -> None:
    fig = go.Figure()
    for metric, label in metrics:
        points = chart_days(metric_rows(data, metric))
        if points:
            fig.add_trace(go.Scatter(x=[x for x, _ in points], y=[y for _, y in points], name=label,
                                     mode="lines+markers", line={"width": 2.5}, marker={"size": 5},
                                     connectgaps=False))
    fig.update_layout(title=title, height=height, margin={"l": 8, "r": 12, "t": 48, "b": 8},
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font={"color": "#33413c"}, legend={"orientation": "h", "y": 1.08, "x": 0},
                      hovermode="x unified")
    fig.update_xaxes(showgrid=False, title=None)
    fig.update_yaxes(title=y_title, gridcolor="#e8eeeb", zeroline=False)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})


def period_dates(days: int) -> tuple[date, date]:
    today = datetime.now(tz()).date()
    return today - timedelta(days=days - 1), today


def overview() -> None:
    store = get_store()
    banner(store)
    page_header("Overview", "Garmin trends and strength sessions.")
    st.page_link(workout_log_page, label="Open workout log")
    data = chart_window(store, *period_dates(14))
    latest = latest_by_metric(data)
    cols = st.columns(5)
    for col, (label, key, unit, digits) in zip(cols, [
        ("Sleep score", "sleep_score", "", 0), ("Sleep duration", "sleep_duration", "h", 1),
        ("Resting heart rate", "resting_hr", "bpm", 0), ("Overnight HRV", "hrv", "ms", 0),
        ("Body battery", "body_battery", "", 0),
    ]):
        row = latest.get(key)
        value = row.get("value") if row else None
        if key == "sleep_duration" and value is not None:
            value = value / 3600
        col.metric(label, fmt(value, unit, digits), help=f"Latest available day: {row.get('day') if row else 'no data'}")

    chart_cols = st.columns(2)
    with chart_cols[0]:
        chart_daily(data, [("resting_hr", "Resting HR")], "Resting HR · last 14 days", y_title="bpm")
        chart_daily(data, [("body_battery", "Body battery")], "Body battery · last 14 days", y_title="Score")
    with chart_cols[1]:
        chart_daily(data, [("hrv", "HRV")], "HRV · last 14 days", y_title="ms")
        chart_daily(data, [("sleep_score", "Sleep score")], "Sleep score · last 14 days", y_title="Score")
    sessions = all_sessions(5)
    st.subheader("Recent strength sessions")
    if sessions:
        st.dataframe(frame_rows([{"When": local_datetime(s["payload"]["at"]).strftime("%b %d · %H:%M"),
                                  "Session": s["payload"].get("name", "Gym session"),
                                  "Status": "Finished" if s["payload"].get("until") else "In progress"}
                                 for s in sessions]), hide_index=True, use_container_width=True)
    else:
        empty("No strength sessions recorded yet.", "Record workouts in the observatory CLI or connected client.")
    if not data and not sessions:
        empty("Your observatory is ready for data.", "Connect Garmin or add a workout to see trends here.")


def sleep_recovery() -> None:
    store = get_store()
    banner(store)
    page_header("Sleep & recovery", "Observed values with rolling 7, 30 and 90 day baselines. Missing days are excluded.")
    metrics = FILTERS["get_sleep_summary"] + FILTERS["get_recovery_metrics"]
    data = chart_window(store, *period_dates(90), metrics)
    metric_options = {
        "Sleep duration": ("sleep_duration", "hours", 3600), "Sleep score": ("sleep_score", "score", 1),
        "Deep sleep": ("sleep_deep", "hours", 3600), "REM sleep": ("sleep_rem", "hours", 3600),
        "Resting heart rate": ("resting_hr", "bpm", 1), "HRV": ("hrv", "ms", 1),
        "Body battery": ("body_battery", "score", 1), "Stress": ("stress", "score", 1),
    }
    label = st.selectbox("Trend", list(metric_options))
    metric, unit, divisor = metric_options[label]
    points = metric_rows(data, metric)
    if not points:
        empty(f"No {label.lower()} observations yet.", "The chart will populate when Garmin sync or a historical import adds this metric.")
        return
    cols = st.columns(4)
    last = points[-1][1] / divisor
    cols[0].metric("Latest", fmt(last, unit, 1 if divisor != 1 else 0), help=f"Observed on {points[-1][0]}")
    for col, window in zip(cols[1:], (7, 30, 90)):
        value = rolling_avg(data, metric, window)
        col.metric(f"{window} day baseline", fmt(value / divisor if value is not None else None,
                                                   unit, 1 if divisor != 1 else 0))
    fig = go.Figure()
    chart_points = chart_days([(day, value / divisor) for day, value in points])
    fig.add_trace(go.Scatter(x=[p[0] for p in chart_points], y=[p[1] for p in chart_points], name=label,
                             mode="lines+markers", line={"color": "#156d5d", "width": 2.5}, marker={"size": 5},
                             connectgaps=False))
    fig.update_layout(title=f"{label} · 90 days", height=390, margin={"l": 8, "r": 12, "t": 50, "b": 8},
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font={"color": "#33413c"}, showlegend=False)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(title=unit, gridcolor="#e8eeeb", zeroline=False)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    st.caption("Baselines average the available observations in the trailing calendar window ending on the latest observed day.")

    with st.expander("Observed sleep stages"):
        stage_metrics = [("sleep_deep", "Deep"), ("sleep_rem", "REM"), ("sleep_light", "Light"), ("sleep_awake", "Awake")]
        chart_daily(data, [(key, name) for key, name in stage_metrics], "Sleep stages · seconds per day", y_title="Seconds")


def cardiovascular() -> None:
    banner(get_store())
    page_header("Cardiovascular", "Resting heart rate, HRV and measured heart rate samples.")
    metrics = FILTERS["get_heart_rate_summary"] + FILTERS["get_hrv_trends"]
    data = chart_window(get_store(), *period_dates(90), metrics)
    latest = latest_by_metric(data)
    cols = st.columns(3)
    for col, label, key, unit in [(cols[0], "Resting HR", "resting_hr", "bpm"),
                                  (cols[1], "HRV", "hrv", "ms"),
                                  (cols[2], "Heart rate samples", "heart_rate", "bpm")]:
        row = latest.get(key)
        col.metric(label, fmt(row.get("value") if row else None, unit), help=f"Latest day: {row.get('day') if row else 'no data'}")
    trend_cols = st.columns(2)
    with trend_cols[0]:
        chart_daily(data, [("resting_hr", "Resting HR")], "Resting HR · 90 days", y_title="bpm")
    with trend_cols[1]:
        chart_daily(data, [("hrv", "HRV")], "HRV · 90 days", y_title="ms")
    st.subheader("Measured heart rate")
    start, end = st.columns(2)
    first = start.date_input("From", value=period_dates(14)[0], key="cardio_start")
    last = end.date_input("Through", value=period_dates(14)[1], key="cardio_end")
    if first > last:
        st.error("The start date must be on or before the end date.")
        return
    samples = run_query("get_metric_timeseries", {"metric": "heart_rate", "start": first.isoformat(),
                                                   "end": last.isoformat(), "limit": 500}).get("data", [])
    if samples:
        samples.sort(key=lambda item: item["at"])
        fig = go.Figure(go.Scatter(x=[datetime.fromisoformat(row["at"]) for row in samples],
                                   y=[row["value"] for row in samples], name="Heart rate", mode="lines",
                                   line={"color": "#bd5a46", "width": 1.5}, connectgaps=False))
        fig.update_layout(height=350, margin={"l": 8, "r": 12, "t": 12, "b": 8},
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          font={"color": "#33413c"}, showlegend=False)
        fig.update_xaxes(showgrid=False)
        fig.update_yaxes(title="bpm", gridcolor="#e8eeeb")
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        st.caption(f"Showing {len(samples)} latest samples in the selected date range.")
    else:
        empty("No measured heart rate samples in this date range.", "Daily resting heart rate can still appear above when available.")


def strength() -> None:
    banner(get_store())
    page_header("Strength", "Progression from user-reported sets, grouped by exercise and session.")
    sessions = all_sessions()
    if not sessions:
        empty("No strength training data yet.", "Log an exercise session to build progression history.")
        return
    exercise_rows = run_query("get_exercise_history", {"limit": 500}).get("data", [])
    exercise_names = sorted({row.get("exercise") for row in exercise_rows if row.get("exercise")})
    if not exercise_names:
        empty("Sessions exist, but no sets have been recorded yet.", "Record exercise sets to see volume and load progression.")
        return
    exercise = st.selectbox("Exercise", exercise_names)
    progression = run_query("get_strength_progression", {"exercise": exercise, "limit": 500}).get("data", [])
    if not progression:
        empty("No progression records for this exercise.")
        return
    st.dataframe(frame_rows(progression, [("session_start", "Session"), ("exercise", "Exercise"),
                                          ("sets", "Sets"), ("repetitions", "Reps"),
                                          ("peak_load_kg", "Peak load kg"), ("volume_kg_reps", "Volume kg·reps"),
                                          ("longest_hold_s", "Longest hold s")]),
                 hide_index=True, use_container_width=True)
    load_points = [(r.get("session_start"), r.get("peak_load_kg")) for r in progression if r.get("peak_load_kg") is not None]
    volume_points = [(r.get("session_start"), r.get("volume_kg_reps")) for r in progression if r.get("volume_kg_reps") is not None]
    if load_points or volume_points:
        fig = go.Figure()
        if load_points:
            fig.add_trace(go.Scatter(x=[x for x, _ in reversed(load_points)], y=[y for _, y in reversed(load_points)],
                                     name="Peak load kg", mode="lines+markers", yaxis="y"))
        if volume_points:
            fig.add_trace(go.Scatter(x=[x for x, _ in reversed(volume_points)], y=[y for _, y in reversed(volume_points)],
                                     name="Volume kg·reps", mode="lines+markers", yaxis="y2"))
        fig.update_layout(title=f"{exercise} · session progression", height=360,
                          margin={"l": 8, "r": 50, "t": 50, "b": 8},
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          yaxis={"title": "kg", "gridcolor": "#e8eeeb"},
                          yaxis2={"title": "kg·reps", "overlaying": "y", "side": "right", "showgrid": False},
                          legend={"orientation": "h", "y": 1.12, "x": 0})
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    st.caption("Volume is calculated only when load convention is explicit. Per-dumbbell volume uses implement count when recorded.")


def sync_control(store: Store) -> None:
    if store.synthetic:
        return
    st.caption("Sync your watch to Garmin Connect first, then fetch the latest activities.")
    if st.button("Sync Garmin"):
        try:
            start_sync(store, uuid.uuid4().hex)
        except (ValueError, OSError):
            st.error("Could not start the Garmin sync. Refresh its status and try again.")
    st.button("Refresh Garmin status")
    job = latest_sync(store)
    if job:
        st.caption(f"{job['message']} Updated {local_datetime(job['updated']):%d %b · %H:%M}.")


def workout_notes() -> None:
    store = get_store()
    banner(store)
    page_header("Workout log", "Match a workout note to your Garmin warmup and cooldown.")
    with store.db() as db:
        pending = pending_days(db)
    if pending:
        with st.form("pending_days"):
            selected = st.selectbox("Pending review", pending)
            if st.form_submit_button("Open saved notes"):
                st.session_state["workout_day"] = date.fromisoformat(selected)
    st.session_state.setdefault("workout_day", datetime.now(tz()).date())
    day = st.date_input("Workout date", key="workout_day").isoformat()
    sync_control(store)
    data = run_query("get_workout_candidates", {"day": day}).get("data")
    if not isinstance(data, dict):
        return
    markers, candidates = data["markers"], data["candidates"]
    if markers:
        st.subheader("Garmin markers")
        st.text("  ·  ".join(marker_label(marker) for marker in markers))
    if not candidates:
        st.info("No complete pair of markers is available. You can save a note now and match it after Garmin syncs.")
    elif len(candidates) > 1:
        st.info("Several pairs are possible. Select the warmup and cooldown for this workout when reviewing the note.")
    else:
        st.caption(f"Suggested warmup → cooldown: {pair_label(candidates[0])}")
    if receipt := st.session_state.pop("workout_log_receipt", None):
        st.success(receipt)

    st.subheader("Add a workout note")
    with st.form(f"new_note_{day}", clear_on_submit=True):
        source = st.selectbox("Note source", ["Dot", "Grok", "Manual"])
        text = st.text_area("Exercises from your note", max_chars=8000,
                            placeholder="Row 3x10 at 20 kg machine; dead hang 15 seconds")
        save = st.form_submit_button("Save note for review", type="primary")
    if save and text.strip():
        try:
            perform(store, "save_workout_note", {"day": day, "source": source.lower(), "text": text},
                    uuid.uuid4().hex)
            st.session_state["workout_log_receipt"] = "Note saved locally for review."
            st.rerun()
        except ValueError:
            st.error("Could not save this note. Check the date and text, then try again.")
    elif save:
        st.warning("Enter the exercises before saving the note.")

    for note in data["notes"]:
        payload, note_id = note["payload"], note["id"]
        confirmed = bool(payload.get("session"))
        with st.expander(f"{payload['source'].capitalize()} note · {'Confirmed' if confirmed else 'Pending review'}",
                         expanded=not confirmed):
            st.text(payload["text"])
            entries = draft_rows(payload)
            if entries:
                st.dataframe(frame_rows(entries), hide_index=True, use_container_width=True)
            questions = payload.get("draft", {}).get("questions", [])
            if questions:
                st.caption("Details to clarify")
            for question in questions:
                st.text(question)
            if confirmed:
                st.caption("Session saved. Open Workout explorer to review its set intervals.")
                continue
            with st.form(f"edit_{note_id}_{note['revision']}"):
                revised = st.text_area("Edit note (changing text replaces the exercise draft with a fresh parse)", value=payload["text"], max_chars=8000)
                edit = st.form_submit_button("Update note")
            if edit:
                try:
                    perform(store, "save_workout_note", {"day": day, "source": payload["source"],
                            "text": revised, "note_id": note_id, "expected_revision": note["revision"]},
                            uuid.uuid4().hex)
                    st.session_state["workout_log_receipt"] = "Note updated. Review the revised exercise list."
                    st.rerun()
                except ValueError:
                    st.error("Could not update the note. Refresh to check its latest revision.")
            if not candidates or not entries:
                continue
            pair = st.selectbox("Warmup → cooldown", candidates, format_func=pair_label,
                                index=None, placeholder="Choose the recorded activities", key=f"pair_{note_id}")
            if pair:
                st.caption(" · ".join(pair.get("evidence", [])))
                st.caption("Saving links the note to these session boundaries. Individual set times remain open for review.")
            if st.button("Confirm workout", disabled=pair is None, key=f"confirm_{note_id}", type="primary"):
                try:
                    perform(store, "confirm_workout_note", {"note_id": note_id,
                            "expected_revision": note["revision"], "warmup_id": pair["warmup"]["id"],
                            "cooldown_id": pair["cooldown"]["id"]}, uuid.uuid4().hex)
                    st.session_state["workout_log_receipt"] = "Workout confirmed and available in Workout explorer."
                    st.rerun()
                except ValueError:
                    st.error("Could not confirm the workout. Refresh and review the note and markers.")


def workout_explorer() -> None:
    store = get_store()
    banner(store)
    page_header("Workout explorer", "Review intervals against heart rate and Garmin markers. Corrections create a new record revision.")
    sessions = all_sessions()
    if not sessions:
        empty("No confirmed workout sessions yet.", "Open Workout log to review a note and its Garmin markers.")
        return
    selected = st.selectbox("Workout", sessions, format_func=lambda row:
        f"{local_datetime(row['payload']['at']).strftime('%b %d, %Y · %H:%M')} · {row['payload'].get('name', 'Gym session')}")
    sid = selected["id"]
    try:
        with store.db() as db:
            workout = preview(db, sid)
    except Exception as exc:  # noqa: BLE001 - keep the explorer open if a stored session is malformed
        st.error(f"Could not open workout: {exc}")
        return
    start_dt, end_dt = local_datetime(workout["start"]), local_datetime(workout["end"])
    m1, m2, m3 = st.columns(3)
    m1.metric("Started", start_dt.strftime("%b %d · %H:%M"))
    m2.metric("Elapsed", str(timedelta(seconds=max(0, int((end_dt - start_dt).total_seconds())))))
    m3.metric("Recorded sets", len(workout["sets"]))

    with store.db() as db:
        hr = db.execute("SELECT at,value FROM observations WHERE kind='sample' AND metric='heart_rate' AND at>=? AND at<? ORDER BY at",
                        (workout["start"], workout["end"])).fetchall()
    fig = workout_figure(workout, [dict(row) for row in hr], tz())
    if hr or workout["markers"]:
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        if hr:
            st.caption("Breaks in the heart-rate line mark gaps longer than ten seconds between readings.")
    else:
        empty("No heart rate samples or markers overlap this workout.", "Set details remain available for review below.")

    if not workout["sets"]:
        empty("No sets recorded for this session.")
        return
    display = []
    for item in workout["sets"]:
        detail = item["details"]
        display.append({"Exercise": item["exercise"], "Set": item["set_order"], "Reps": detail.get("reps"),
                        "Load kg": detail.get("kg"), "Convention": detail.get("convention"),
                        "Interval": (f"{local_datetime(item['start']).strftime('%H:%M:%S')}–{local_datetime(item['end']).strftime('%H:%M:%S')}"
                                     if item.get("start") and item.get("end") else "Unmatched"),
                        "Mean HR": item.get("physiology", {}).get("mean_bpm") if item.get("physiology") else None,
                        "HR coverage %": item.get("physiology", {}).get("coverage_pct") if item.get("physiology") else None,
                        "Confidence": item["confidence"], "Method": item["method"]})
    st.dataframe(frame_rows(display), hide_index=True, use_container_width=True)
    st.subheader("Review a set")
    set_item = st.selectbox("Set", workout["sets"], format_func=lambda item:
        f"{item['exercise']} · set {item['set_order']} · {item['confidence']} · rev {item['revision']}")
    details = set_item["details"]
    if set_item.get("discrepancy"):
        st.info(set_item["discrepancy"])
    with st.form("set_correction"):
        weight = st.number_input("Load (kg)", min_value=0.0, max_value=2000.0,
                                 value=float(details.get("kg") or 0), step=0.5)
        convention_options = ["unspecified", "total", "per_dumbbell", "machine", "bodyweight", "assisted"]
        convention = st.selectbox("Load convention", convention_options,
                                  index=convention_options.index(details.get("convention", "unspecified")))
        implements = st.number_input("Implements", min_value=1, max_value=8,
                                     value=int(details.get("implements") or 2), step=1)
        st.caption("Leave load at 0 to preserve an unset load. The convention matters for comparable volume.")
        start_value = local_datetime(set_item["start"]) if set_item.get("start") else start_dt
        end_value = local_datetime(set_item["end"]) if set_item.get("end") else min(end_dt, start_dt + timedelta(minutes=5))
        edit_bounds = st.checkbox("Edit matched time bounds", value=False)
        start_bound = st.datetime_input("Set start (local time)", value=start_value, disabled=not edit_bounds)
        end_bound = st.datetime_input("Set end (local time)", value=end_value, disabled=not edit_bounds)
        reason = st.text_input("Review note", value="Reviewed in dashboard", max_chars=160)
        submitted = st.form_submit_button("Save correction", type="primary")
    if submitted:
        try:
            if edit_bounds and start_bound >= end_bound:
                raise ValueError("Set end must follow its start")
            changes = {"convention": convention}
            if weight > 0:
                changes["kg"] = weight
            if convention == "per_dumbbell" or details.get("implements"):
                changes["implements"] = int(implements)
            if details.get("reps") is not None:
                changes["reps"] = int(details["reps"])
            result = perform(store, "correct_exercise_record", {"id": set_item["set_id"],
                             "expected_revision": set_item["revision"], "changes": changes}, uuid.uuid4().hex)
            if edit_bounds:
                result = perform(store, "confirm_workout_reconciliation", {"session": sid,
                                 "set_id": set_item["set_id"], "expected_revision": result["revision"],
                                 "start": iso_local(start_bound), "end": iso_local(end_bound),
                                 "reason": reason or "Reviewed in dashboard"}, uuid.uuid4().hex)
            st.success(f"Saved revision {result['revision']} for set {set_item['set_id']}.")
            st.rerun()
        except Exception as exc:  # noqa: BLE001 - show validation and optimistic-lock errors in context
            st.error(f"Correction was not saved: {exc}")

    with st.expander("Session markers"):
        if workout["markers"]:
            st.dataframe(frame_rows([{"Time": local_datetime(m["at"]).strftime("%Y-%m-%d %H:%M:%S"),
                                      "Marker": m["metric"], "Until": local_datetime(m["until"]).strftime("%H:%M:%S") if m.get("until") else "—",
                                      "Details": json.dumps(m.get("details", {}), sort_keys=True)} for m in workout["markers"]]),
                         hide_index=True, use_container_width=True)
        else:
            empty("No markers were imported for this session.")


def longitudinal() -> None:
    banner(get_store())
    page_header("Longitudinal", "Explore daily health trends and compare same-day values.")
    with get_store().db() as db:
        metrics = [row[0] for row in db.execute(
            "SELECT DISTINCT metric FROM metric_values WHERE kind IN ('daily','sample','body','reported_body') ORDER BY metric"
        )]
    if not metrics:
        empty("No observations available yet.", "Import a Garmin export or sync an account to build a longitudinal history.")
        return
    metric = st.selectbox("Metric", metrics, index=metrics.index("weight") if "weight" in metrics else 0)
    d1, d2 = st.columns(2)
    start = d1.date_input("From", value=period_dates(365)[0], key="long_start")
    end = d2.date_input("Through", value=period_dates(365)[1], key="long_end")
    if start > end:
        st.error("The start date must be on or before the end date.")
        return
    if (end - start).days > 3660:
        st.error("Choose a date range of ten years or less.")
        return
    points = chart_window(get_store(), start, end, [metric])
    if points:
        points.sort(key=lambda row: row["day"])
        unit = points[-1].get("unit") or ""
        trend = chart_days(metric_rows(points, metric))
        fig = go.Figure(go.Scatter(x=[day for day, _ in trend],
                                   y=[v for _, v in trend], mode="lines+markers", name=metric,
                                   line={"color": "#156d5d", "width": 2}, marker={"size": 5}, connectgaps=False))
        fig.update_layout(title=f"{metric} · {len(points)} observed days", height=390,
                          margin={"l": 8, "r": 12, "t": 50, "b": 8},
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          font={"color": "#33413c"}, showlegend=False)
        fig.update_xaxes(showgrid=False)
        fig.update_yaxes(title=unit, gridcolor="#e8eeeb")
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        st.dataframe(frame_rows(points, [("day", "Day"), ("value", "Daily value"), ("unit", "Unit"),
                                         ("source_kind", "Source"), ("samples", "Observations")]),
                     hide_index=True, use_container_width=True)
    else:
        empty(f"No {metric} values in this date range.")
    st.subheader("Compare two metrics")
    other_metrics = [item for item in metrics if item != metric]
    if other_metrics:
        c1, c2 = st.columns(2)
        second = c1.selectbox("Second metric", other_metrics, key="corr_second")
        lag = c2.slider("Lag days", min_value=-90, max_value=90, value=0)
        if st.button("Calculate correlation", key="correlation"):
            result = run_query("analyze_health_correlations", {"first": metric, "second": second,
                           "start": start.isoformat(), "end": end.isoformat(), "lag_days": lag})
            row = (result.get("data") or [{}])[0]
            corr = row.get("pearson_r")
            a, b, c = st.columns(3)
            a.metric("Pearson r", fmt(corr, "", 3))
            b.metric("Paired days", fmt(row.get("paired_days")))
            c.metric("Missing pairs", fmt(row.get("missing_pairs")))
            st.caption("Descriptive association only. A correlation does not establish a cause.")


def goals_page() -> None:
    banner(get_store())
    page_header("Personal goals", "Set targets and due dates. Edits use optimistic revision checks.")
    existing = run_query("get_personal_goals", {}).get("data", [])
    goal_rows = []
    for row in existing:
        payload = row.get("payload")
        if isinstance(payload, str):
            payload = json.loads(payload)
        payload = payload or {}
        goal_rows.append({"id": row.get("id"), "revision": row.get("revision"), **payload})
    if goal_rows:
        st.dataframe(frame_rows([{"Metric": g.get("metric"), "Target": g.get("target"), "Unit": g.get("unit"),
                                 "Due": str(g.get("due", ""))[:10], "Revision": g.get("revision")}
                                for g in goal_rows]), hide_index=True, use_container_width=True)
    else:
        empty("No personal goals yet.", "Create a goal below. Goals are local user-reported targets.")
    labels = ["Create a goal"] + [f"Edit · {g.get('metric')} · rev {g.get('revision')}" for g in goal_rows]
    choice = st.selectbox("Goal", labels)
    selected = goal_rows[labels.index(choice) - 1] if choice != labels[0] else None
    payload = selected or {}
    with st.form("goal_form"):
        c1, c2 = st.columns(2)
        metric = c1.text_input("Metric", value=payload.get("metric", "weekly workouts"), max_chars=160)
        unit = c2.text_input("Unit", value=payload.get("unit", "sessions"), max_chars=160)
        target = st.number_input("Target", value=float(payload.get("target", 3)), step=1.0, format="%.2f")
        due_default = datetime.now(tz()).date() + timedelta(days=30)
        if payload.get("due"):
            due_default = datetime.fromisoformat(payload["due"]).date()
        due = st.date_input("Due date", value=due_default)
        save = st.form_submit_button("Save goal", type="primary")
    if save:
        try:
            raw = {"metric": metric, "target": target, "unit": unit,
                   "due": datetime.combine(due, time(23, 59), tz()).isoformat()}
            if selected:
                raw |= {"id": selected["id"], "expected_revision": selected["revision"]}
            result = perform(get_store(), "set_personal_goal", raw, uuid.uuid4().hex)
            st.success(f"Goal saved at revision {result['revision']}.")
            st.rerun()
        except Exception as exc:  # noqa: BLE001 - show model-validation and stale-revision errors in context
            st.error(f"Goal was not saved: {exc}")


def administration() -> None:
    store = get_store()
    banner(store)
    page_header("Administration & quality", "Inspect ingest coverage, recent jobs and outstanding reconciliation items.")
    availability = run_query("get_data_availability", {})
    status = run_query("get_sync_status", {})
    data = availability.get("data", [])
    files = availability.get("files", [])
    jobs = status.get("data", {}).get("jobs", []) if isinstance(status.get("data"), dict) else []
    pending = status.get("data", {}).get("pending_files", 0) if isinstance(status.get("data"), dict) else 0
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Observed series", len(data))
    c2.metric("Imported files", sum(int(row.get("files", 0) or 0) for row in files))
    c3.metric("Pending files", int(pending or 0))
    pending_sets = run_query("get_pending_reconciliations", {}).get("data", [])
    c4.metric("Sets to reconcile", sum(len(item.get("sets", [])) for item in pending_sets))
    st.subheader("Manual Garmin sync")
    sync_control(store)
    if jobs:
        st.subheader("Recent jobs")
        st.dataframe(frame_rows(jobs, [("id", "Job id"), ("kind", "Kind"), ("status", "Status"),
                                       ("created", "Created"), ("updated", "Updated"), ("detail", "Detail")]),
                     hide_index=True, use_container_width=True)
    else:
        empty("No sync jobs have run yet.")
    if status.get("data", {}).get("watermarks"):
        with st.expander("Sync watermarks"):
            st.dataframe(frame_rows(status["data"]["watermarks"]), hide_index=True, use_container_width=True)
    st.subheader("Observation coverage")
    if data:
        st.dataframe(frame_rows(data, [("kind", "Kind"), ("metric", "Metric"), ("unit", "Unit"),
                                       ("samples", "Samples"), ("earliest", "Earliest"), ("latest", "Latest"),
                                       ("utc_days", "UTC days")]), hide_index=True, use_container_width=True)
    else:
        empty("No observations have been imported yet.", "The app is connected to the local store and ready for a sync or import.")
    gaps = availability.get("gaps", [])
    with st.expander(f"Detected daily gaps ({len(gaps)})"):
        if gaps:
            st.dataframe(frame_rows(gaps), hide_index=True, use_container_width=True)
        else:
            st.caption("No gaps were detected between observed daily dates.")
    if files:
        with st.expander("Import file outcomes"):
            st.dataframe(frame_rows(files), hide_index=True, use_container_width=True)
    st.caption(f"Read from SQLite at {availability.get('as_of', 'unknown')}. Quality checks describe observed coverage; absent days may reflect non-collection.")


store = get_store()
workout_log_page = st.Page(workout_notes, title="Workout log", icon="📝")
page = st.navigation([
    st.Page(overview, title="Overview", icon="🏠", default=True),
    workout_log_page,
    st.Page(sleep_recovery, title="Sleep & recovery", icon="🌙"),
    st.Page(cardiovascular, title="Cardiovascular", icon="❤️"),
    st.Page(strength, title="Strength", icon="🏋️"),
    st.Page(workout_explorer, title="Workout explorer", icon="📈"),
    st.Page(longitudinal, title="Longitudinal", icon="🧭"),
    st.Page(goals_page, title="Personal goals", icon="🎯"),
    st.Page(administration, title="Administration & quality", icon="⚙️"),
])
page.run()
