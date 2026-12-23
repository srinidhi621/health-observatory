"""Clock and field definitions for Garmin's FIT monitoring messages."""

from datetime import timedelta

from garmin_fit_sdk.util import convert_datetime_to_timestamp

# The FIT SDK applies field scales before these values reach the adapter.
WELLNESS_SERIES = {
    "respiration_rate_mesgs": ("timestamp", "respiration_rate", "respiration", "breaths/min"),
    "stress_level_mesgs": ("stress_level_time", "stress_level_value", "stress", "score"),
    "hrv_value_mesgs": ("timestamp", "value", "hrv", "ms"),
}


def monitoring_times(rows):
    """Resolve low 16-bit FIT seconds only between two full monitoring timestamps."""
    modulus = 1 << 16
    anchors = (row["timestamp"] for row in rows if row.get("timestamp") is not None)
    right = next(anchors, None)
    left = left_seconds = None
    for row in rows:
        when = row.get("timestamp")
        if when is not None:
            left = when
            left_seconds = convert_datetime_to_timestamp(left)
            right = next(anchors, None)
        elif left is not None and right is not None and row.get("timestamp_16") is not None:
            # Only one instant with matching low bits may lie in this interval.
            delta = (row["timestamp_16"] - left_seconds) % modulus
            span = (right - left).total_seconds()
            if delta <= span < delta + modulus:
                when = left + timedelta(seconds=delta)
        yield when
