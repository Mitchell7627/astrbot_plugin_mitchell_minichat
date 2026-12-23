"""Verify actual UTC instants without relying on the machine's clock zone."""
import time
from datetime import datetime, timezone

import pytest

from astrbot_plugin_mitchell_minichat.core import companion
from astrbot_plugin_mitchell_minichat.core.wall_time import wall_time, epoch


def utc(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc).timestamp()


@pytest.fixture(params=["UTC0", "EST5", "HKT-8"])
def host_zone(request):
    # tzset isn't exposed on Windows. The explicit UTC expectations still run.
    if not hasattr(time, "tzset"):
        yield
        return
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("TZ", request.param)
            time.tzset()
            if request.param == "UTC0":
                assert datetime.fromtimestamp(utc(2, 2)).hour == 2
            yield
    finally:
        time.tzset()


def test_cross_day_and_meal(plugin, umo, clock, host_zone):
    r = plugin.runner
    clock.now = utc(2, 2)
    assert wall_time() == datetime(2026, 11, 2, 10)
    for stamp in ("02:00 (UTC)", "10:00 (HKT)", "10:00"):
        msg = {"content": f"<system_reminder>Current datetime: 2026-11-02 {stamp}</system_reminder>"}
        assert r._message_time(msg) == wall_time()
    r.update_from_message(umo, "我明天下午四点下课")
    item, = r._appointments(umo)
    assert item["at"] == utc(3, 8)
    assert wall_time(item["at"]) == datetime(2026, 11, 3, 16)
    r._clear_appointment(umo)
    clock.now = utc(2, 3, 45)
    lunch = {"enabled": True, "mode": "manual", "start": "12:00", "end": "12:50", "lead_minutes": 10}
    r.habits.save_settings(umo, {"meals": {"lunch": lunch}}, wall_time(clock.now, companion.HK))
    r.update_from_message(umo, "12点半提醒我吃饭")
    item, = r._appointments(umo)
    assert item["at"] == utc(2, 4, 30)
    assert r._habit_times(umo)[0][1].day.isoformat() == "2026-11-03"
    text = "先歇一会儿嘛。\n午饭可以慢慢吃呀"
    assert r._ground_appointment_reply(item, "lead", text, wall_time()) == text


def test_midnight_and_daily_quota(plugin, umo, clock, host_zone):
    r = plugin.runner
    plugin.engine_cfg.update(enable_sleep_reminder=True, night_start_time="18:00")
    clock.now = utc(23, 13, 59)
    r.update_from_message(umo, "凌晨十二点催我睡觉")
    assert r._timed_sleep_at(umo) == utc(23, 16)
    assert epoch(datetime(2026, 11, 24)) == utc(23, 16)
    assert epoch(datetime(2026, 11, 23, 16, tzinfo=timezone.utc)) == utc(23, 16)
    row = {"mode": "smart"}
    companion.reserve(row, utc(23, 10), [("a", {}), ("c", {})])
    assert not companion.quota(row, utc(23, 15, 59), [("b", {}), ("c", {})])
    assert companion.quota(row, utc(23, 16), [("b", {}), ("c", {})])
