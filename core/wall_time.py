"""MiniChat scheduling and its panel share UTC+8, independent of the host TZ.

Rule code compares naive wall times. Explicit offsets and epoch timestamps
already refer to instants and must never receive a second offset.
"""
import time
from datetime import datetime, timedelta, timezone

HKT = timezone(timedelta(hours=8), "HKT")


def wall_time(at=None, tz=None):
    instant = time.time() if at is None else at
    if tz is not None:
        return datetime.fromtimestamp(instant, tz)
    return datetime.fromtimestamp(instant, HKT).replace(tzinfo=None)


def epoch(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=HKT)
    return value.timestamp()
