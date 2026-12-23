from datetime import UTC, datetime, timedelta

from garmin_fit_sdk import Encoder
from garmin_fit_sdk.util import convert_datetime_to_timestamp, convert_timestamp_to_datetime

from health_observatory.fit_wellness import monitoring_times
from health_observatory.normalize import fit_records
from health_observatory.store import stamp


def test_activity_fit_session_uses_measured_elapsed_seconds():
    start = datetime(2024, 3, 2, 10, tzinfo=UTC)
    encoder = Encoder()
    encoder.write_mesg(
        {
            "mesg_num": 18,
            "start_time": start,
            "timestamp": start,
            "sport": "running",
            "sub_sport": "treadmill",
            "total_elapsed_time": 330.125,
            "total_timer_time": 315,
        }
    )
    rows = [row for _, row in fit_records(encoder.close()) if row]
    assert len(rows) == 1
    assert rows[0]["at"] == stamp(start)
    assert rows[0]["until"] == stamp(start + timedelta(seconds=330.125))


def test_monitoring_times_require_unique_full_timestamp_anchors():
    left = convert_timestamp_to_datetime((1 << 30) - 3)
    low = 2  # Five seconds after left, across a 16-bit rollover.
    assert list(
        monitoring_times(
            [
                {"timestamp_16": low},
                {"timestamp": left},
                {"timestamp_16": low},
                {"timestamp": left + timedelta(seconds=10)},
                {"timestamp_16": 14},
            ]
        )
    ) == [None, left, left + timedelta(seconds=5), left + timedelta(seconds=10), None]
    for end in (3, (1 << 16) + 5):
        result = list(
            monitoring_times(
                [{"timestamp": left}, {"timestamp_16": low}, {"timestamp": left + timedelta(seconds=end)}]
            )
        )
        assert result[1] is None


def test_wellness_fit_units_missing_values_and_set_timing():
    start = datetime(2024, 3, 2, 10, tzinfo=UTC)
    sensor_time = start + timedelta(seconds=8)
    encoder = Encoder()
    for message in [
        {"mesg_num": 55, "timestamp": start},
        {
            "mesg_num": 55,
            "timestamp_16": convert_datetime_to_timestamp(sensor_time) % 65536,
            "heart_rate": 81,
        },
        {"mesg_num": 55, "timestamp": start + timedelta(seconds=25)},
        {"mesg_num": 227, "stress_level_time": sensor_time, "stress_level_value": 32},
        {"mesg_num": 227, "stress_level_time": start, "stress_level_value": -1},
        {"mesg_num": 297, "timestamp": sensor_time, "respiration_rate": 16.25},
        {"mesg_num": 371, "timestamp": sensor_time, "value": 33.5},
        {"mesg_num": 371, "timestamp": start, "value": 0},
        {
            "mesg_num": 225,
            "start_time": start,
            "timestamp": start + timedelta(seconds=40),
            "duration": 40,
            "repetitions": 6,
            "set_type": "active",
            "weight": 2.5,
        },
    ]:
        encoder.write_mesg(message)
    rows = [row for _, row in fit_records(encoder.close()) if row]
    samples = {
        row["metric"]: (row["value"], row["unit"], row["at"]) for row in rows if row["kind"] == "sample"
    }
    assert samples == {
        "heart_rate": (81, "bpm", stamp(sensor_time)),
        "respiration": (16.25, "breaths/min", stamp(sensor_time)),
        "stress": (32, "score", stamp(sensor_time)),
        "hrv": (33.5, "ms", stamp(sensor_time)),
    }
    (marker,) = (row for row in rows if row["kind"] == "marker")
    assert marker["at"] == stamp(start)
    assert marker["until"] == stamp(start + timedelta(seconds=40))
    assert marker["extra"]["repetitions"] == 6
    assert marker["extra"]["weight_kg"] == 2.5
