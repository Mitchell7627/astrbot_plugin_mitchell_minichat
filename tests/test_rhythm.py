"""Synthetic cases for room exits, recurring preferences and delivered messages."""

from datetime import datetime
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest

from astrbot_plugin_mitchell_minichat.core import rhythm
from astrbot_plugin_mitchell_minichat.core.proactive_review import ProactiveReview


@pytest.mark.parametrize(
    "text",
    [
        "先擦干了出去吧",
        "从浴室出去吧",
        "穿好衣服出去啦",
        "我从房间出去拿毛巾",
        "把消息发出去",
        "文件没发出去",
        "出去吧",
        "上课真累，明天才出去上课",
        "我不喜欢上课",
        "我讨厌上课",
        "你出去了吗",
        "我没出门",
        "明早我要上课",
        "那就擦干了，出去吧",
        "我洗完了出去拿衣服",
    ],
)
def test_no_departure(plugin, umo, clock, text):
    r = plugin.runner
    r.update_from_message(umo, text)
    assert not (plugin.store.get(umo, "away") or {}).get("active")


@pytest.mark.parametrize(
    "text",
    [
        "我出门了",
        "我出去买菜",
        "我去上班了",
        "我已经在外面了，我刚出门",
        "我擦干了出去买菜",
        "我洗完了，我出门啦",
    ],
)
def test_departure(plugin, umo, clock, text):
    plugin.runner.update_from_message(umo, text)
    assert (plugin.store.get(umo, "away") or {}).get("active")


def test_mixed(plugin, umo, clock):
    r = plugin.runner
    r._touch_together(umo, clock.now, "一起")
    r.update_from_message(umo, "擦干了出去吧，我正在吃饭")
    assert plugin.store.get(umo, "together")["active"]
    assert plugin.store.get(umo, "active_event")["name"] == "eating"
    assert not plugin.store.get(umo, "away")


@pytest.mark.parametrize(
    "name,start,end",
    [
        ("eating", "我正在吃饭", "吃完啦"),
        ("shower", "去洗澡", "洗完咯"),
        ("study", "我去上课", "下课了"),
        ("gaming", "我在玩游戏", "游戏结束"),
        ("working", "上班啦", "下班了"),
        ("cooking", "我在做饭", "饭做好了"),
        ("meeting", "开会", "散会"),
        ("movie", "看电影", "电影结束"),
        ("commute", "出发了", "到家啦"),
    ],
)
def test_learn_robust_pairs(plugin, umo, clock, name, start, end):
    now = clock.now
    observations = []
    for index, minutes in enumerate((24, 25, 26, 112)):
        at = now - (index + 1) * 86400
        observations.extend([(start, at), (start, at + 60), (end, at + 60 * minutes)])
    rhythm.learn(plugin.store, umo, observations, now)
    row = plugin.store.get(umo, "rhythm")
    assert rhythm.estimate(row, name, now) == (25, 3)
    assert rhythm.estimate(row, name, now + 50 * 86400) == (0, 0)
    assert rhythm.window(row, name, now, 10) == (15, 3)
    assert rhythm.estimate(row, name, now - 2 * 86400)[0] == 0


@pytest.mark.parametrize(
    "text",
    [
        "想吃饭",
        "明天吃饭",
        "准备做饭",
        "她在吃饭",
        "如果我在吃饭",
        "一起吃饭吗",
        "「我在吃饭」",
        "吃完啦",
    ],
)
def test_do_not_infer_duration(plugin, umo, clock, text):
    rhythm.learn(
        plugin.store, umo, [(text, clock.now - 600), ("吃完啦", clock.now)], clock.now
    )
    assert not plugin.store.get(umo, "rhythm").get("spans")


def test_same_event_not_restarted_and_end_wins(plugin, umo, clock):
    now = clock.now
    rows = [
        (v, now - i * 86400 + d)
        for i in range(1, 5)
        for v, d in [("我在吃饭", 0), ("吃完啦", 2100)]
    ]
    rhythm.learn(plugin.store, umo, rows, now)
    r = plugin.runner
    r.update_from_message(umo, "我在吃饭")
    event = plugin.store.get(umo, "active_event")
    assert event["learned_days"] == 4
    assert event["expires_at"] == now + 2100
    clock.now += 600
    r.update_from_message(umo, "我在吃饭")
    assert plugin.store.get(umo, "active_event")["expires_at"] == now + 2100
    r.update_from_message(umo, "吃完啦")
    assert not r._active_event(umo)


def test_preference_and_negative_feedback(plugin, umo, clock):
    store = plugin.store
    now = clock.now
    rhythm.learn(store, umo, [("mua～", now - 86400 * i) for i in (1, 2, 3, 4)], now)
    row = store.get(umo, "rhythm")
    prompt, ev = rhythm.context(row, "x", None, (), now, True)
    assert "亲亲" in prompt and ev["preference_days"] == 4
    assert "mua" not in str(row)
    assert "亲亲" not in rhythm.context(row, "x", None, (), now, False)[0]
    rhythm.learn(store, umo, [("不要再亲亲", now)], now)
    assert rhythm.check("亲亲你", row, "x", now, True) == "disliked_gesture"
    assert not rhythm.report(row, now)["habits"]


@pytest.mark.parametrize("example", ["云朵糖", "我喜欢看星星", "抱抱", "摸摸头"])
def test_varied_habits(plugin, umo, clock, example):
    now = clock.now
    rhythm.learn(plugin.store, umo, [(example, now - i * 86400) for i in range(4)], now)
    row = plugin.store.get(umo, "rhythm")
    assert (
        rhythm.context(row, "x", None, [(example, now)], now, True)[1][
            "preference_days"
        ]
        == 4
    )


def test_only_sent_in_this_conversation(plugin, umo, clock):
    now = clock.now
    rhythm.remember(plugin.store, umo, "a", "今天一起散散步呀", now)
    row = plugin.store.get(umo, "rhythm")
    assert "散散步" not in str(row)
    assert (
        rhythm.check("今天一起散散步喵", row, "a", now + 86400, True) == "recent_line"
    )
    assert not rhythm.check("今天一起散散步", row, "b", now + 86400, True)
    assert not rhythm.check("今天一起散散步", row, "a", now + 8 * 86400, True)


async def test_review_evidence_and_one_request(plugin, umo, clock):
    r = plugin.runner
    clock.now = datetime(2026, 6, 1, 16).timestamp()
    mgr = SimpleNamespace(
        get_curr_conversation_id=AsyncMock(return_value="cid"),
        get_conversation=AsyncMock(return_value=SimpleNamespace(history=[])),
        update_conversation=AsyncMock(),
    )
    plugin.context.conversation_manager = mgr
    plugin.engine_cfg["enable_sleep_reminder"] = False
    r.bind_message_scene(umo, "cid")
    rhythm.learn(
        plugin.store,
        umo,
        [("mua", clock.now - i * 86400) for i in range(1, 5)],
        clock.now,
    )
    r.update_from_message(umo, "我正在吃饭")
    provider = AsyncMock(
        return_value=SimpleNamespace(
            completion_text="[[SEND:FOLLOW_UP]]\n今天有没有遇到有趣的事呀"
        )
    )
    plugin.context.get_using_provider = lambda **kw: SimpleNamespace(text_chat=provider)
    r._load_persona = AsyncMock(return_value="TEST_PERSONA")
    assert (await r._fire(umo))["sent"]
    provider.assert_awaited_once()
    sent = provider.await_args.kwargs
    assert "亲亲" in sent["prompt"] and "参考窗口" in sent["prompt"]
    assert sent["system_prompt"] == "TEST_PERSONA"
    rec = r.proactive_review.recent()[0]
    assert (
        rec["evidence"]["preference"] == "kiss"
        and rec["evidence"]["activity"] == "eating"
    )
    assert "TEST_PERSONA" not in str(rec)
    assert "private" not in str(
        ProactiveReview._safe(
            {**rec, "evidence": {"private": "private", "activity": "private"}}
        )
    )


def test_feedback_scope_and_recency(plugin, umo, clock):
    now = clock.now
    turns = [("不想出门，想要亲亲", now - 86400 * i) for i in range(1, 4)]
    rhythm.learn(plugin.store, umo, turns, now)
    row = plugin.store.get(umo, "rhythm")
    assert ("kiss", 3) in rhythm.recurring(row, now)
    rhythm.learn(plugin.store, umo, [("现在不要亲亲", now)], now)
    assert not rhythm.recurring(row, now)
    assert ("kiss", 3) in rhythm.recurring(row, now + 8000)
    rhythm.learn(plugin.store, umo, [("以后别再亲亲了", now + 10)], now + 10)
    assert not rhythm.recurring(row, now + 8000)


@pytest.mark.parametrize("raw", ["平时吃饭要40分钟", "我通常吃饭大概四十分钟左右"])
def test_declared_duration(plugin, umo, clock, raw):
    rhythm.learn(plugin.store, umo, [(raw, clock.now)], clock.now)
    row = plugin.store.get(umo, "rhythm")
    assert rhythm.window(row, "eating", clock.now, 25) == (40, -1)
    assert rhythm.window(row, "eating", clock.now + 46 * 86400, 25) == (25, 0)


def test_history_can_arrive_after_live_messages(plugin, umo, clock):
    now = clock.now
    store = plugin.store
    rhythm.learn(store, umo, [("以后别再亲亲了", now)], now)
    old = [("我喜欢亲亲", now - i * 86400) for i in (1, 2, 3)]
    rhythm.seed(store, umo, old, now)
    rhythm.seed(store, umo, old, now)
    row = store.get(umo, "rhythm")
    assert sum(row["signals"]["kiss"].values()) == 3
    assert row["through"] == now
    assert not rhythm.recurring(row, now)


@pytest.mark.parametrize("text", ["那就出去吧", "出门吧", "出去好吗"])
def test_proposal_does_not_start_commute(plugin, umo, clock, text):
    r = plugin.runner
    r.update_from_message(umo, text)
    assert not plugin.store.get(umo, "active_event")
    assert not r._gray_candidate
    assert not r.take_llm_candidate(umo)
    clock.now += 17 * 60
    r.update_from_message(umo, "出门咯")
    assert plugin.store.get(umo, "active_event")["started_at"] == clock.now


def test_manual_position_uses_away_ttl(plugin, umo, clock):
    plugin.engine_cfg["away_ttl_hours"] = 2
    panel = plugin.panel_service
    panel.task_action({"action": "mark_away", "umo": umo})
    assert plugin.store.get(umo, "away")["expires_at"] == clock.now + 7200
    panel.task_action({"action": "clear_away", "umo": umo})
    assert not plugin.store.get(umo, "away")
    assert not plugin.store.get(umo, "together")


def test_disabling_followup_after_delivery(plugin, umo, clock):
    from astrbot_plugin_mitchell_minichat.core.appointment import stage_of

    r = plugin.runner
    plugin.engine_cfg.update(appointment_followup_enabled=False, appointment_lead_enabled=False)
    done = dict(stage="due", at=clock.now - 420, due_sent_at=clock.now - 420, follow_up_at=clock.now)
    upcoming = dict(stage="pending", at=clock.now + 1800)
    plugin.store.set(umo, "appointments", [done, upcoming])
    assert stage_of(done, clock.now, r._appointment_cfg()) is None
    view = plugin.panel_service._appointment_view(r, umo)
    assert view["at"] == upcoming["at"] and view["pending"] == 1 and view["lead_at"] is None
