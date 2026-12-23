from types import SimpleNamespace
from unittest.mock import AsyncMock
from datetime import datetime
import json

import pytest
from astrbot_plugin_mitchell_minichat.core import companion as cp, rhythm


def learn(plugin, umo, now, *turns):
    rhythm.learn(plugin.store, umo, turns, now)
    return plugin.store.get(umo, "rhythm")


def test_distinct_and_reload(plugin, umo, clock):
    n = clock.now
    row = learn(
        plugin,
        umo,
        n,
        ("我去吃饭", n - 2400),
        ("吃完了", n - 500),
        ("mua", n - 200),
        ("mua", n),
    )
    rhythm.learn(
        plugin.store, umo, [("mua", n + 55), ("吃饭", n + 35)], n + 60, replay=True
    )
    assert sum(row["signals"]["kiss"].values()) == 1
    assert not row["pending"]
    assert len(row["starts"]["eating"]) == 1
    assert "mua" not in str(row)


@pytest.mark.parametrize(
    "text",
    [
        "明天我去吃饭",
        "她说去吃饭",
        "我们之后再吃饭",
        "我不去吃饭",
        "你在吃饭吗",
        "如果我去吃饭",
        "明天考试吗",
        "如果明天考试",
        "她说明天考试",
        "我想吃汉堡",
    ],
)
def test_unsupported(plugin, umo, clock, text):
    row = learn(plugin, umo, clock.now, (text, clock.now))
    assert not row["starts"] and not row["notes"]


def test_midnight_and_outlier(clock):
    n = clock.now
    vals = {cp.date(n - i * cp.DAY): m for i, m in enumerate((1437, 3, 0, 720))}
    assert cp.cluster(vals, n) == ("00:00", 3)
    assert cp.cluster(vals, n + 50 * cp.DAY)[0] == ""
    assert cp.cluster(vals, n + 100 * cp.DAY) == ("", 0)


def test_regular_hours_vs_active(clock):
    n = clock.now
    row = {}
    for i in range(1, 9):
        cp.observe(row, "嗯", n - i * cp.DAY)
    assert cp.timing(row, n) == "often"
    assert cp.adjust(row, n, 30, 5, 100, 0) == 30
    row["adapt"] = True
    assert cp.adjust(row, n, 30, 5, 100, 0) == 27
    assert cp.adjust(row, n, 30, 5, 100, 1) == 30
    assert cp.adjust(row, n, 5, 5, 100, 0) == 5
    assert cp.adjust(row, n + 3600, 30, 5, 32, 0) == 32
    assert cp.adjust(row, n + 10 * cp.DAY, 30, 5, 100, 0) == 30


def test_avoid_and_temporary(plugin, umo, clock):
    n = clock.now
    row = learn(
        plugin,
        umo,
        n,
        ("我喜欢看星星", n - 200),
        ("我不喜欢看星星了", n - 180),
        ("我想静静", n),
    )
    assert cp.tone(row, n) == "quiet"
    assert rhythm.check("玩不玩呀", row, "scene", n, True) == "quiet_request"
    assert not cp.tone(row, n + 7201)
    assert (
        rhythm.check("去看星星吧", row, "scene", n + 7201, True) == "disliked_gesture"
    )
    assert not rhythm.check("睡醒啦", row, "scene", n + 7201, True)
    learn(plugin, umo, n + 1, ("可以聊了", n + 1))
    assert not cp.tone(row, n + 2)


@pytest.mark.parametrize(
    "text", ["哥哥在干嘛喵", "这会儿忙什么呢", "又在偷偷做什么", "现在在做什么呀"]
)
def test_sent_only(plugin, umo, clock, text):
    n = clock.now
    rhythm.remember(plugin.store, umo, "x", "在忙什么呢", n - 100)
    row = plugin.store.get(umo, "rhythm")
    assert rhythm.check(text, row, "x", n, True) == "recent_intent"
    assert not rhythm.check(text, row, "y", n, True)
    assert not rhythm.check("刚才问「在做什么」", row, "x", n, True)


def test_note_does_not_schedule(plugin, umo, clock):
    n = datetime(2026, 11, 2, 12, tzinfo=cp.HK).timestamp()
    row = learn(plugin, umo, n, ("明天下午要做汉堡，一起吃哦", n))
    assert not plugin.runner._appointments(umo)

    def evidence(t, formal=False):
        return rhythm.context(row, "x", None, (), t, True, formal)[1].get("note")

    assert not evidence(n) and evidence(n + cp.DAY) and not evidence(n + cp.DAY, True)
    rhythm.remember(plugin.store, umo, "x", "汉堡想吃什么味道的呀", n + cp.DAY)
    assert not evidence(n + cp.DAY + 3)
    assert not evidence(n + 2 * cp.DAY)


def test_note_cancel(plugin, umo, clock):
    n = clock.now
    row = learn(plugin, umo, n, ("明天有考试", n - 20), ("今天考试取消了", n - 15))
    assert "考试" in row["notes"]
    learn(plugin, umo, n + 1, ("明天考试取消了", n + 1))
    assert not row["notes"]


def test_promote_atomic(plugin, umo, clock, monkeypatch):
    r = plugin.runner
    r.cfg["enable"] = True
    plugin.engine_cfg.update(enable_appointment=True, appointment_future_days=14)
    learn(plugin, umo, clock.now, ("明天要考试", clock.now))
    change = dict(action="remind", key="考试", time="09:30")
    with monkeypatch.context() as m:
        m.setattr(r.store, "save", lambda: False)
        with pytest.raises(OSError):
            r.edit_profile(umo, change)
        assert not r._appointments(umo) and not r.store.get(umo, "appointment_counter")
    assert r.habit_view(umo)["profile"]["notes"]
    r.edit_profile(umo, change)
    assert len(r._appointments(umo)) == 1
    assert cp.local(r._appointments(umo)[0]["at"]).strftime("%H:%M") == "09:30"
    assert not r.habit_view(umo)["profile"]["notes"]
    assert r.store.get(umo, "appointment_counter")["n"] == 1
    with pytest.raises(ValueError):
        r.edit_profile(umo, change)


@pytest.mark.asyncio
async def test_control(plugin, umo, clock):
    r = plugin.runner
    n = clock.now
    learn(plugin, umo, n, *[("mua", n - i * cp.DAY) for i in range(3)])

    async def update(action, key):
        return (
            await plugin.panel_service.habits_save(
                dict(umo=umo, patch={"profile": dict(action=action, key=key)})
            )
        )["profile"]

    assert (await update("pin", "kiss"))["items"][0]["pinned"]
    await update("avoid", "kiss")
    assert not rhythm.recurring(r.store.get(umo, "rhythm"), n)
    assert (await update("forget", "kiss"))["items"][0]["days"] == 0
    await update("mode", "basic")
    await update("clear", "all")
    rhythm.learn(r.store, umo, [("mua", n - 100)], n, replay=True)
    assert not r.store.get(umo, "rhythm").get("signals")
    assert r.habit_view(umo)["profile"]["mode"] == "basic"
    assert not plugin.context.send_message.await_count


@pytest.mark.parametrize(
    "raw", ["1.0", "true", "null", "-1", "2", "选1", "[0]", "0\n解释", "{}"]
)
def test_strict(raw):
    assert not cp.select(raw, [("a", {}), ("b", {})])


def test_quota_reload(clock):
    n = clock.now
    options = [("a", {}), ("b", {})]
    row = {"mode": "deep"}
    for i in range(3):
        t = n + i * 14400
        options[0][1]["new"] = i
        assert cp.quota(row, t, options)
        cp.reserve(row, t, options)
        row = json.loads(json.dumps(row))
        assert not cp.quota(row, t + 14400, options)
    assert not cp.quota(row, t + 14400, [("c", {}), ("b", {})])
    assert not cp.quota({"mode": "basic"}, n, options)


@pytest.mark.asyncio
@pytest.mark.parametrize("stale", [False, True])
async def test_model_bounded(plugin, umo, clock, monkeypatch, stale):
    r = plugin.runner
    r.cfg["enable"] = True
    r.bind_message_scene(umo, "x")
    n = clock.now
    row = learn(plugin, umo, n, *[("mua，抱抱", n - i * cp.DAY) for i in range(3)])

    row["mode"] = "smart"

    async def reply(**kw):
        assert "mua" not in str(kw) and not kw["contexts"]
        if stale:
            r.invalidate_turn(umo)
        return SimpleNamespace(completion_text="1")

    provider = SimpleNamespace(text_chat=AsyncMock(side_effect=reply))
    monkeypatch.setattr(r, "_resolve_provider", AsyncMock(return_value=provider))
    monkeypatch.setattr(r, "_conversation_id", AsyncMock(return_value="x"))
    for _ in range(2):
        await r._review_habits(umo, r.store.get(umo, "turn_seq"), delay=0)
    assert provider.text_chat.await_count == 1
    assert ("pick" in row) == (not stale)
    assert r.habit_view(umo)["profile"]["used"] == 1
    assert plugin.context.send_message.await_count == 0


@pytest.mark.asyncio
async def test_public_profile_requires_opt_in_for_model_review(plugin, umo, clock):
    r = plugin.runner
    r.cfg["enable"] = True
    r.bind_message_scene(umo, "example")
    n = clock.now
    row = learn(plugin, umo, n, *[("mua，抱抱", n - i * cp.DAY) for i in range(3)])
    assert r.habit_view(umo)["profile"]["mode"] == "basic"
    assert not cp.quota(row, n, [("a", {}), ("b", {})])
    provider = AsyncMock()
    plugin.context.get_using_provider = lambda **kw: provider
    await r._review_habits(umo, r.store.get(umo, "turn_seq"), delay=0)
    provider.text_chat.assert_not_called()
