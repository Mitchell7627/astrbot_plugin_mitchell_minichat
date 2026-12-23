from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_mitchell_minichat.core.appointment import parse
from astrbot_plugin_mitchell_minichat.core.habits import HKT, Habits, local_now


def hk(hour, minute=0, day=20):
    return datetime(2026, 11, day, hour, minute, tzinfo=HKT)


def enabled_lunch(runner, umo, now, **changes):
    lunch = {"enabled": True, "mode": "manual", "start": "12:00", "end": "12:50",
             "lead_minutes": 10, **changes}
    runner.habits.save_settings(umo, {"meals": {"lunch": lunch}}, now)


def clock_at(clock, hour, minute=0):
    clock.now = hk(hour, minute).timestamp()
    return datetime.fromtimestamp(clock.now)


@pytest.mark.parametrize("body", ["12点多再吃饭喵", "中午十二点多再吃午饭呀", "十二点多再吃饭，下午三点开会"])
def test_loose_meal_clock_never_becomes_exact_appointment(plugin, umo, clock, body):
    clock_at(clock, 11, 45)
    r = plugin.runner
    cfg = r._appointment_cfg()
    parsed = parse(body, datetime.fromtimestamp(clock.now), cfg, force=True)
    assert (parsed["hit"] or {}).get("label") == ("开会" if "开会" in body else None)
    r.update_from_message(umo, body)
    assert [(item["time_text"], item["label"]) for item in r._appointments(umo)] == (
        [("15:00", "开会")] if "开会" in body else []
    )
    row = r.habit_view(umo)["meals"][1]
    assert row["today_window"] == ["12:05", "12:55"]
    assert not row["enabled"] and not row["next_at"]
    assert not r._active_event(umo)


def test_exact_meal_keeps_valid_natural_model_wording(plugin, umo, clock):
    now = clock_at(clock, 12, 0)
    r = plugin.runner
    r.update_from_message(umo, "12点半提醒我吃饭")
    item, = r._appointments(umo)
    assert item["time_text"] == "12:30"
    original = "先歇一会儿嘛。\n午饭可以慢慢吃呀"
    assert r._ground_appointment_reply(item, "lead", original, now) == original
    for incorrect in ("十三点啦，该吃午饭", "来吃晚饭呀", "明天的午餐别忘啦"):
        assert r._ground_appointment_reply(item, "lead", incorrect, now) != incorrect


def test_learn_only_one_explicit_start_per_day_and_require_cluster(tmp_path):
    h = Habits(tmp_path)
    now = hk(15)
    turns = [("我刚开吃了", hk(12, minute, day))
             for day, minute in zip((15, 16, 17, 18), (0, 10, 20, 35))]
    turns += [("我开始吃午饭了", hk(13, 55, 18))]
    turns += [(body, hk(13, 40 + i)) for i, body in enumerate((
        "我午饭吃完咯", "我还没吃完", "我要开始吃饭", "想吃面", "我准备吃午饭",
        "她开吃了", "示例：『我刚开吃了』", "如果饿了，我就开吃了", "明天中午开始吃饭",
    ))]
    h.learn("a", turns, now)
    assert h.suggestion("a", "lunch", now) == ((720, 765), 4, "learned")
    assert h.suggestion("a", "breakfast", now)[1] == 0
    # Added starts more than an hour away make the cluster less than 60%.
    h.learn("a", [("我开吃了", hk(14, 10, day)) for day in (11, 13, 14)], now)
    assert h.suggestion("a", "lunch", now) == (None, 7, "")
    assert h.suggestion("b", "lunch", now) == (None, 0, "")


def test_declared_routine_and_style_feedback_store_only_summary(tmp_path):
    h = Habits(tmp_path)
    h.learn("a", [("我平时上午八点吃早餐", hk(8, 50)),
                  ("喜欢你逗我", hk(9, 0)), ("别老戳我", hk(9, 1)),
                  ("哥哥在干嘛呀", hk(9, 2)), ("我饿坏了私密内容", hk(9, 3))], hk(10))
    assert h.suggestion("a", "breakfast", hk(10)) == ((465, 495), 0, "declared")
    counts, votes = h.style("a", hk(10))
    assert votes == {"tease": True, "gesture": False} and counts["smalltalk"] == 1
    assert "我饿坏了私密内容" not in h.path.read_text(encoding="utf-8")
    assert Habits(tmp_path).style("a", hk(10)) == (counts, votes)
    assert h.style("a", hk(10) + timedelta(days=15))[0] == {}


def test_today_window_has_no_lead_and_expires_at_hong_kong_midnight(plugin, umo, clock):
    clock_at(clock, 11, 45)
    r = plugin.runner
    r.update_from_message(umo, "12点多再吃饭喵")
    enabled_lunch(r, umo, hk(11, 46), lead_minutes=30)
    today = r.habits.slot(umo, "lunch", hk(11).date(), hk(11, 46))
    assert (today.opens, today.closes) == (hk(12, 5).timestamp(), hk(12, 56).timestamp())
    assert r._habit_times(umo)[0] == (today.opens, today)
    clock_at(clock, 23, 58)
    tomorrow = r._habit_times(umo)[0]
    assert local_now(tomorrow[0]) == hk(11, 30, day=21)
    r.habits.learn(umo, [("还没吃饭", hk(0, 1, day=21))], hk(0, 1, day=21))
    assert not r.habits.view(umo, hk(0, 1, day=21))["meals"][1]["today_window"]


def test_today_pause_later_explicitly_reopened_and_finished_meal(tmp_path):
    h = Habits(tmp_path)
    day = hk(18).date()
    h.save_settings("a", {"meals": {"dinner": {"enabled": True, "mode": "manual",
        "start": "18:00", "end": "19:00"}}}, hk(16))
    h.learn("a", [("晚饭再说吧", hk(16, 5))], hk(17))
    assert h.paused("a", hk(17)) == ("dinner",)
    assert h.slot("a", "dinner", day, hk(17)) is None
    h.learn("a", [("晚饭吃什么呢", hk(18))], hk(18))
    assert not h.paused("a", hk(18))
    h.learn("a", [("吃完咯", hk(18, 10))], hk(18, 10))
    assert h.slot("a", "dinner", day, hk(18, 10)) is None
    h.learn("a", [("刚说错了，我还没吃晚饭", hk(18, 15))], hk(18, 15))
    assert h.slot("a", "dinner", day, hk(18, 15))


def fake_generation(plugin, response):
    main = AsyncMock(return_value=SimpleNamespace(completion_text=response))
    plugin.context.get_using_provider = lambda **_: SimpleNamespace(text_chat=main)
    return main


async def test_habit_fires_once_with_existing_limits_and_review(plugin, umo, clock, monkeypatch):
    clock_at(clock, 11, 50)
    r = plugin.runner
    monkeypatch.setattr(r, "should_remind_sleep", lambda u: False)
    enabled_lunch(r, umo, hk(11, 50))
    model = fake_generation(plugin, "[[SEND:CONFIRMED_TOPIC]]\n[[REVIEW:MEAL/NUDGE|刚好到了午饭前。]]\n哥哥，要不要先吃点东西呀？")
    result = await r._fire(umo)
    assert result["delivered_segments"] == 1
    assert "香港时间" in model.await_args.kwargs["prompt"] and "已开启的午餐习惯提醒" in model.await_args.kwargs["prompt"]
    assert model.await_count == 1
    plugin.context.send_message.assert_awaited_once()
    assert r.proactive_review.recent()[0]["outline"] == "MEAL/NUDGE"
    assert r.proactive_review.recent()[0]["route"] == "meal_habit"
    assert r.habit_view(umo)["meals"][1]["today_attempt"] == "sent"
    assert r._habit_times(umo)[0][1].day == hk(11, 50, 21).date()


@pytest.mark.parametrize("change", ["new_turn", "settings", "expired", "bad_text"])
async def test_changed_or_incorrect_meal_draft_is_not_sent(plugin, umo, clock, monkeypatch, change):
    clock_at(clock, 12, 5)
    r = plugin.runner
    monkeypatch.setattr(r, "should_remind_sleep", lambda u: False)
    enabled_lunch(r, umo, hk(12, 0))

    async def generate(*args, **kwargs):
        if change == "new_turn":
            r.update_from_message(umo, "刚刚吃完咯")
        elif change == "settings":
            await plugin.panel_service.habits_save({"umo": umo, "patch": {"meals": {"lunch": {"pause_today": True}}}})
        elif change == "expired":
            clock_at(clock, 12, 51)
        return "吃晚饭啦" if change == "bad_text" else "哥哥，要不要先吃点东西呀？"

    model = AsyncMock(side_effect=generate)
    monkeypatch.setattr(r, "_generate", model)
    result = await r._fire(umo)
    assert result["reason"] == ("habit_not_grounded" if change == "bad_text" else "stale_generation")
    assert not result["delivered_segments"] and not plugin.store.get(umo, "unanswered")
    assert r.proactive_review.recent()[0]["route"] == "meal_habit"
    model.assert_awaited_once()
    plugin.context.send_message.assert_not_awaited()


def test_same_meal_appointment_blocks_habit_until_that_day_passes(plugin, umo, clock):
    clock_at(clock, 11, 50)
    r = plugin.runner
    enabled_lunch(r, umo, hk(11, 40))
    r.update_from_message(umo, "12点半提醒我吃饭")
    item, = r._appointments(umo)
    assert r._habit_times(umo)[0][1].day == hk(12, day=21).date()
    r.habits.note_appointment_delivery(umo, item)
    r._save_appointments(umo, [])
    assert r._habit_times(umo)[0][1].day == hk(12, day=21).date()


async def test_panel_save_rearms_and_restores_ordinary_schedule(plugin, umo, clock):
    clock_at(clock, 11, 45)
    r = plugin.runner
    r.started = True
    r.reschedule(umo, delay_minutes=60)
    before = r.store.get(umo, "next_at")
    body = {"umo": umo, "patch": {"meals": {"lunch": {
        "enabled": True, "mode": "manual", "start": "12:00", "end": "12:30", "lead_minutes": 10}}}}
    panel = plugin.panel_service
    view = await panel.habits_save(body)
    assert view["meals"][1]["next_at"] == hk(11, 50).isoformat()
    assert r.store.get(umo, "next_at") == hk(11, 50).timestamp()
    await panel.habits_save({"umo": umo, "patch": {"meals": {"lunch": {"pause_today": True}}}})
    assert r.store.get(umo, "next_at") == before
    assert panel.habits({"umo": umo})["meals"][1]["pause_today"]


@pytest.mark.parametrize("message,route", [
    ("我在你旁边喵", "together"), ("我们现在在一起", "together"),
    ("我回来咯", "topic"), ("你在我旁边吗", "persona_greeting"),
    ("我在你身边，我正写代码", "topic"), ("晚饭再说吧", "persona_greeting"),
])
async def test_outreach_uses_confirmed_presence_and_paused_topics(plugin, umo, clock, monkeypatch, message, route):
    now = clock_at(clock, 16, 18)
    r = plugin.runner
    r.update_from_message(umo, message)
    history = [{"role": "user", "content": f"{message}\n<system_reminder>Current datetime: {now:%Y-%m-%d %H:%M:%S}</system_reminder>"}]
    # Presence questions are not co-location, regardless of whether they are otherwise worth answering.
    if message.endswith("吗"):
        history = []
    dialogue = await r._proactive_input(umo, None, now, dialogue=history)
    assert dialogue.outreach == route
    snapshot = r._delivery_snapshot(umo)
    if route == "together":
        assert r.ground_proactive_reply("（戳戳哥哥）", snapshot, dialogue, umo=umo)[0]
        assert not r.ground_proactive_reply("把哥哥戳醒了", snapshot, dialogue, umo=umo)[0]
    elif message == "晚饭再说吧":
        text, reasons = r.ground_proactive_reply("今晚要吃什么？\n想和你说一句呀", snapshot, dialogue, umo=umo)
        assert text == "想和你说一句呀" and "meal_topic_paused" in reasons
    elif route == "persona_greeting" or message == "我回来咯":
        assert not dialogue.together
        assert not r.ground_proactive_reply("（戳戳哥哥）", snapshot, dialogue, umo=umo)[0]
        assert r.ground_proactive_reply("可以戳戳你吗？", snapshot, dialogue, umo=umo)[0]


async def test_paused_nonmeal_topic_and_new_user_reopen(plugin, umo, clock):
    from astrbot_plugin_mitchell_minichat.core.proactive_quality import deferred_topics

    now = clock_at(clock, 16, 18)
    r = plugin.runner
    style = "我们现在在一起"
    r.update_from_message(umo, style)
    history = [{"role": "user", "content": f"电影晚点再聊吧\n<system_reminder>Current datetime: {now:%Y-%m-%d %H:%M:%S}</system_reminder>"}]
    dialogue = await r._proactive_input(umo, None, now, dialogue=history)
    assert dialogue.deferred_topics == ("电影",) and dialogue.outreach == "together"
    assert r.ground_proactive_reply("要看哪部电影呀？\n（戳戳哥哥）", r._delivery_snapshot(umo),
                                   dialogue, umo=umo) == ("（戳戳哥哥）", {"topic_deferred"})
    assert not deferred_topics([("电影晚点再聊吧", now - timedelta(minutes=2)), ("电影选哪部？", now)], now)
    assert not deferred_topics([("她说「电影晚点再说」", now)], now)
    r.update_from_message(umo, "我现在不在你身边")
    assert not r._co_located(umo, None, clock.now)
