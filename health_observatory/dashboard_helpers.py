"""Pure helpers shared by the Streamlit dashboard and its tests."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from .store import tz

if TYPE_CHECKING:
    import plotly.graph_objects as go


def marker_label(row: dict) -> str:
    name = row["metric"].replace("_", " ").capitalize()
    start = local_datetime(row["at"]).strftime("%H:%M")
    end = local_datetime(row["until"]).strftime("%H:%M") if row.get("until") else "?"
    return f"{start}–{end} · {name}"


def pair_label(candidate: dict) -> str:
    return f"{marker_label(candidate['warmup'])} → {marker_label(candidate['cooldown'])}"


def draft_rows(note: dict) -> list[dict]:
    """Present only details supplied in the workout note."""
    rows = []
    for exercise in note.get("draft", {}).get("exercises", []):
        sets = exercise.get("sets", [])
        notes = exercise.get("notes")
        if not sets:
            load = exercise.get("reported_load") or {}
            rows.append({"Exercise": exercise["name"], "Notes": notes, "Set": None, "Reps": None, "Load (kg)": load.get("kg"),
                         "Convention": load.get("convention"), "Hold (s)": None, "Duration (s)": None})
        for order, detail in enumerate(sets, 1):
            rows.append({"Exercise": exercise["name"], "Notes": notes if order == 1 else None, "Set": order, "Reps": detail.get("reps"),
                         "Load (kg)": detail.get("kg"), "Convention": detail.get("convention"),
                         "Hold (s)": detail.get("hold_s"), "Duration (s)": detail.get("duration_s")})
    return rows


def chart_days(points):
    """Leave breaks between observed days so a line never bridges unobserved dates."""
    result = []
    for day, value in points:
        if result and day > result[-1][0] + timedelta(days=1):
            result.append((result[-1][0] + timedelta(days=1), None))
        result.append((day, value))
    return result


def local_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(tz()) if parsed.tzinfo else parsed.replace(tzinfo=tz())


def iso_local(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=tz())
    return value.isoformat(timespec="seconds")


def metric_rows(data: list[dict], metric: str) -> list[tuple[date, float]]:
    result = []
    for row in data:
        if row.get("metric") == metric and row.get("value") is not None:
            day = row["day"]
            if isinstance(day, str):
                day = date.fromisoformat(day[:10])
            result.append((day, float(row["value"])))
    return sorted(result)


def rolling_avg(data: list[dict], metric: str, days: int) -> float | None:
    points = metric_rows(data, metric)
    if not points:
        return None
    end = points[-1][0]
    values = [value for day, value in points if end - timedelta(days=days - 1) <= day <= end]
    return sum(values) / len(values) if values else None


def fmt(value: float | None, unit: str = "", digits: int = 0) -> str:
    if value is None:
        return "—"
    number = f"{value:,.{digits}f}"
    return f"{number} {unit}".strip()


def workout_figure(workout: dict, heart_rate: list[dict], timezone=None) -> go.Figure:
    """Build the workout timeline while keeping annotation placement Plotly-version safe."""
    import plotly.graph_objects as go

    timezone = timezone or tz()
    fig = go.Figure()
    if heart_rate:
        times, values = [], []
        previous = None
        for row in heart_rate:
            at = datetime.fromisoformat(row["at"]).astimezone(timezone)
            if previous is not None and at - previous > timedelta(seconds=10):
                times.append(None)
                values.append(None)
            times.append(at)
            values.append(row["value"])
            previous = at
        fig.add_trace(go.Scatter(
            x=times, y=values, mode="lines+markers", name="Heart rate",
            line={"color": "#b85443", "width": 1.8}, marker={"size": 2}, connectgaps=False,
        ))
    palette = {"set": "#156d5d", "lap": "#6887a8", "event": "#a46a25"}
    for index, marker in enumerate(workout["markers"]):
        marker_start = datetime.fromisoformat(marker["at"]).astimezone(timezone)
        label = marker["metric"]
        details = marker.get("details", {})
        if details.get("event_type"):
            label += f" · {details['event_type']}"
        elif details.get("set_type"):
            label += f" · {details['set_type']}"
        fig.add_vline(x=marker_start, line_width=1, line_dash="dot",
                      line_color=palette.get(marker["metric"], "#80908a"))
        if index < 24:
            fig.add_annotation(x=marker_start, xref="x", y=1.02, yref="paper", text=label,
                               showarrow=False, textangle=-90, xanchor="left", yanchor="bottom")
    for item in workout["sets"]:
        if item.get("start") and item.get("end"):
            fig.add_vrect(x0=datetime.fromisoformat(item["start"]).astimezone(timezone),
                          x1=datetime.fromisoformat(item["end"]).astimezone(timezone),
                          fillcolor="#159276", opacity=.09, line_width=0)
    fig.update_layout(title="Heart rate with Garmin event markers and matched set intervals", height=390,
                      margin={"l": 8, "r": 12, "t": 58, "b": 8},
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font={"color": "#33413c"}, showlegend=False, hovermode="x unified")
    fig.update_xaxes(showgrid=False, title="Local time")
    fig.update_yaxes(title="bpm", gridcolor="#e8eeeb")
    return fig
