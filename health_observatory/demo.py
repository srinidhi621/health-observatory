"""Build a labelled, isolated example using the regular import and write paths."""

import json
import math
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .ingest import historical
from .store import PROJECT_ROOT, Store, atomic, packed, stamp, tz
from .workouts import perform


def create_demo(destination):
    root = Path(destination).expanduser().resolve()
    if root == PROJECT_ROOT / "personal-data":
        raise ValueError("Use a separate demo directory such as .runtime/demo")
    if root.exists() and not (root / "state/SYNTHETIC").is_file():
        raise ValueError("Choose a new demo directory to keep personal and synthetic records separate")
    store = Store(root)
    (root / "state/SYNTHETIC").touch(mode=0o600)
    with store.lock("seed"):
        receipt = root / "state/demo-receipt.json"
        if receipt.exists():
            return json.loads(receipt.read_text())
        anchor = root / "state/demo-date"
        if not anchor.exists():
            atomic(anchor, datetime.now(tz()).date().isoformat().encode())
        end_day = date.fromisoformat(anchor.read_text())
        base = datetime.combine(end_day - timedelta(days=1), time(7), tz())
        observations = []
        for i in range(92):
            day = end_day - timedelta(days=91 - i)
            phase = math.sin(i / 4)
            observations.append(
                {
                    "calendarDate": day.isoformat(),
                    "totalSteps": int(6200 + 1100 * phase),
                    "restingHeartRate": round(62 + 3 * phase),
                    "sleepTimeSeconds": round(26400 + 1600 * phase),
                    "deepSleepSeconds": round(5800 + 400 * phase),
                    "remSleepSeconds": round(4800 - 200 * phase),
                    "lightSleepSeconds": round(15800 + 1400 * phase),
                    "averageStressLevel": round(36 - 5 * phase),
                    "lastNightAvg": round(52 + 6 * phase),
                    "bodyBatteryMostRecentValue": round(65 + 9 * phase),
                }
            )

        def instant(seconds):
            return stamp(base + timedelta(seconds=seconds))

        for sport, start, finish in (
            ("elliptical", 0, 300),
            ("strength_training", 300, 900),
            ("treadmill", 900, 1200),
        ):
            observations.append(
                {
                    "kind": "activity",
                    "metric": sport,
                    "at": instant(start),
                    "until": instant(finish),
                    "device": "synthetic",
                }
            )
        for start in (350, 520, 750):
            observations.append(
                {
                    "kind": "marker",
                    "metric": "set",
                    "at": instant(start),
                    "until": instant(start + 30),
                    "extra": {"set_type": "active"},
                }
            )
        for second in range(0, 1200, 5):
            observations.append(
                {
                    "kind": "sample",
                    "metric": "heart_rate",
                    "at": instant(second),
                    "value": round(100 + 16 * math.sin(second / 70)),
                    "unit": "bpm",
                    "device": "synthetic",
                }
            )
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "synthetic-workout.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr("synthetic-observations.json", json.dumps(observations))
            job = historical(store, archive)
        session = perform(
            store,
            "start_workout_session",
            {"at": instant(0), "until": instant(1200), "name": "Synthetic strength session"},
            "demo-session",
        )["id"]
        perform(
            store,
            "submit_workout_narration",
            {
                "session": session,
                "text": "elliptical 5 min warm-up; deadlift 2x8 at 30 kg total; dead hang 12 s; treadmill 5 min cool-down",
            },
            "demo-narration",
        )
        result = {"synthetic": True, "directory": str(root), "session": session, "import_job": job}
        atomic(receipt, packed(result).encode())
        return result
