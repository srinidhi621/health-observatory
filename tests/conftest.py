from __future__ import annotations

import json
import zipfile
from datetime import datetime, timedelta

import pytest

from health_observatory.store import Store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_TIMEZONE", "Asia/Kolkata")
    root = tmp_path / "observatory"
    result = Store(root)
    (root / "state" / "SYNTHETIC").write_text("synthetic fixture data\n")
    return result


def fit_bytes(start: datetime, *, active_sets=None, pause_at=None, heart_rates=None) -> bytes:
    """Build an actual FIT binary with Garmin's SDK encoder, not a mocked decoder row."""
    from garmin_fit_sdk import Encoder

    active_sets = active_sets if active_sets is not None else [(5, 15), (20, 30)]
    heart_rates = heart_rates if heart_rates is not None else [(6, 100), (12, 112), (24, 128)]
    end = start + timedelta(seconds=120)
    encoder = Encoder()
    encoder.write_mesg(
        {
            "mesg_num": 0,
            "type": "activity",
            "manufacturer": "garmin",
            "product": 1234,
            "time_created": start,
        }
    )
    encoder.write_mesg(
        {
            "mesg_num": 18,
            "timestamp": end,
            "start_time": start,
            "sport": "training",
            "sub_sport": "strength_training",
            "total_elapsed_time": 120,
        }
    )
    for offset, bpm in heart_rates:
        encoder.write_mesg(
            {"mesg_num": 20, "timestamp": start + timedelta(seconds=offset), "heart_rate": bpm}
        )
    for index, (first, last) in enumerate(active_sets):
        encoder.write_mesg(
            {
                "mesg_num": 225,
                "timestamp": start + timedelta(seconds=last),
                "start_time": start + timedelta(seconds=first),
                "duration": last - first,
                "set_type": "active",
                "repetitions": 5 + index,
            }
        )
    if pause_at is not None:
        encoder.write_mesg(
            {
                "mesg_num": 21,
                "timestamp": start + timedelta(seconds=pause_at),
                "event": "timer",
                "event_type": "stop",
            }
        )
    return encoder.close()


def write_fit_archive(path, fit: bytes, member="Garmin/Activities/strength.fit"):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, fit)
    return path


def write_json_export(path, rows):
    path.write_text(json.dumps({"observations": rows}))
    return path


@pytest.fixture
def make_fit():
    return fit_bytes


@pytest.fixture
def make_fit_archive():
    return write_fit_archive


@pytest.fixture
def make_json_export():
    return write_json_export
