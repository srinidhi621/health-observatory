"""Produce a safe, self-contained design review from the isolated synthetic store."""

import math
import tempfile
from datetime import date, timedelta
from pathlib import Path

from health_observatory.demo import create_demo
from health_observatory.progress import render, snapshot
from health_observatory.store import PROJECT_ROOT, Store


def preview():
    # Always start fresh so a previously edited demo cannot leak into a release.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "demo"
        create_demo(root)
        store = Store(root)
        if not store.synthetic:
            raise ValueError("Synthetic data required")
        data = snapshot(store)
    end = date.fromisoformat(max(data["days"]))
    for i, d in enumerate(data["days"].values()):
        d["sleep_score"] = round(78 + 8 * math.cos(i * 1.9) + 5 * math.sin(i / 3))
        d["steps"] += round(2400 + 1800 * math.sin(i * 1.6))
    data["sessions"] = []
    for i in range(9):
        day = str(end - timedelta(days=33 - 4 * i))
        data["sessions"].append(
            {
                "day": day,
                "time": "07:00",
                "minutes": 42 + i,
                "exercises": [
                    {
                        "name": "Barbell row",
                        "sets": [{"reps": 8, "kg": 22 + i * 2 + (i % 3), "convention": "total"}] * 3,
                    },
                    {
                        "name": "Assisted chin-up",
                        "sets": [{"reps": 5, "kg": 48 - i * 2, "convention": "assisted"}] * 3,
                    },
                    {"name": "Plank", "sets": [{"hold_s": 25 + i * 3}] * 2},
                ],
            }
        )
        if i != 8:
            data["activities"].append(
                {"day": day, "time": "07:00", "name": "Strength training", "seconds": (42 + i) * 60}
            )
    data["sync"]["status"] = "demo"
    data["goals"] = [
        {"metric": "Plank", "target": 75, "unit": "seconds", "due": str(end + timedelta(days=90))}
    ]
    dialog = Path(__file__).with_name("unlock.html").read_text().split("<script>")[0]
    dialog = dialog[: dialog.index('<dialog id="gate"')] + dialog[dialog.index('<dialog id="compose"') :]
    dialog = dialog.replace(
        "The Mac imports it for review after syncing.", "Preview only. Nothing is saved or sent."
    ).replace("Send to Mac", "Preview entry")
    js = """<script>
    const get=id=>document.getElementById(id);
    get('log-workout').onclick=()=>{get('dateInput').value=get('date').value;get('compose').showModal()};
    get('cancel').onclick=()=>get('compose').close();
    get('entry').onsubmit=e=>{e.preventDefault();get('receipt').textContent='Preview only · '+get('dateInput').value+' · '+get('noteInput').value};
    </script>"""
    out = PROJECT_ROOT / "Health-Observatory-Preview.html"
    page = render(data).replace("</body>", dialog + js + "</body>")
    policy = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'"
    out.write_text(page.replace("<head>", f'<head><meta http-equiv="Content-Security-Policy" content="{policy}">'))
    print(out)


if __name__ == "__main__":
    preview()
