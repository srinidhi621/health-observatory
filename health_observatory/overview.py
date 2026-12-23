"""Portable, offline view of the local Garmin activity and daily history."""

import json
from datetime import datetime
from pathlib import Path

from plotly.offline import get_plotlyjs

from .analytics import rows
from .bookends import candidates
from .store import atomic, tz


def marker_label(item, zone):
    at = datetime.fromisoformat(item["at"]).astimezone(zone)
    return f"{item['machine'].capitalize()} · {at:%H:%M} · {item['duration_s'] / 60:.1f} min"


def export_overview(store) -> Path:
    zone = tz()
    records = {}
    visits = []
    with store.db() as conn:
        as_of = datetime.now(zone)
        for item in conn.execute("""
            SELECT at,metric,value FROM observations WHERE kind='daily' AND value IS NOT NULL
            AND metric IN ('steps','resting_hr','sleep_score') ORDER BY at,metric
        """):
            day = datetime.fromisoformat(item["at"]).astimezone(zone).date()
            records.setdefault(day.isoformat(), {})[item["metric"]] = item["value"]
        activities = rows(
            conn,
            """SELECT metric,at,until FROM observations
                                    WHERE kind='activity' ORDER BY at,id""",
        )
        for row in activities:
            start = datetime.fromisoformat(row["at"])
            row["start_local"] = start.astimezone(zone)
            row["seconds"] = (
                (datetime.fromisoformat(row["until"]) - start).total_seconds() if row["until"] else None
            )
        for day in dict.fromkeys(row["start_local"].date() for row in activities):
            for pair in candidates(conn, day)["candidates"]:
                start = datetime.fromisoformat(pair["work_start"]).astimezone(zone)
                end = datetime.fromisoformat(pair["work_end"]).astimezone(zone)
                visits.append(
                    {
                        "day": day.isoformat(),
                        "warmup": marker_label(pair["warmup"], zone),
                        "cooldown": marker_label(pair["cooldown"], zone),
                        "between": f"{start:%H:%M}–{end:%H:%M}",
                    }
                )
    data = {
        "days": records,
        "visits": visits,
        "activities": [
            {
                "day": str(row["start_local"].date()),
                "time": row["start_local"].strftime("%H:%M"),
                "name": row["metric"].replace("_", " ").capitalize(),
                "seconds": row["seconds"],
            }
            for row in activities
        ],
        "zone": str(zone),
        "asOf": as_of.strftime("%d %b %Y, %H:%M"),
        "synthetic": store.synthetic,
    }
    encoded = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("overview.html").read_text(encoding="utf-8")
    output = store.root / "exports" / "overview.html"
    output.parent.mkdir(exist_ok=True, mode=0o700)
    page = template.replace("/*PLOTLY_BUNDLE*/", get_plotlyjs(), 1).replace("/*HISTORY_DATA*/", encoded, 1)
    atomic(output, page.encode("utf-8"))
    return output
