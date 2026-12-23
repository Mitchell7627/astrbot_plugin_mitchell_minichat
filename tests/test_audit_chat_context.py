from datetime import datetime
from types import SimpleNamespace

import pytest
from astrbot.core.agent.message import Message, TextPart
try:
    from astrbot.core.agent.message import dump_messages
except ImportError:  # AstrBot 4.29
    from astrbot.core.agent.message import dump_messages_with_checkpoints as dump_messages
from astrbot.core.provider.entities import LLMResponse
from astrbot_plugin_mitchell_minichat.core import chat_context, proactive_quality, outreach_context


def msg(role, text):
    return Message(role=role, content=[TextPart(text=text)])


def event(umo, text):
    extra = {}
    return SimpleNamespace(
        unified_msg_origin=umo, message_str=text, get_extra=extra.get, set_extra=extra.__setitem__
    )


@pytest.mark.parametrize("aborted", [False, True])
async def test_model_window_does_not_trim_saved_history(plugin, umo, aborted):
    history = [msg("system", "persona")]
    for i in range(160):
        history.extend([msg("user", f"吃什么 {i}"), msg("assistant", "坐着等我来弄")])
    history.append(msg("user", "吃点什么呀"))
    original = dump_messages(history)
    ctx = SimpleNamespace(messages=history)
    ev = event(umo, "吃点什么呀")
    await plugin.guard_chat_history(ev, ctx)
    assert ctx.messages[0] is history[0]
    assert sum(m.role == "user" for m in ctx.messages) == 16
    assert ctx.messages[1].role == "user"
    assert "坐等" in ctx.messages[-1].content[-1].text
    assert "坐着等我来弄" not in ctx.messages[-1].content[-1].text
    if aborted:
        ctx.messages.append(msg("user", "中断"))
    ctx.messages.append(msg("assistant", "换道菜吧"))
    await plugin.guard_chat_reply(ev, ctx, LLMResponse(role="assistant", completion_text="换道菜吧"))
    assert dump_messages(ctx.messages[: len(history)]) == original
    assert len(ctx.messages) == len(history) + 1 + int(aborted)
    assert "本轮表达提示" not in str(dump_messages(ctx.messages))
    chat_context.restore(ev, ctx)
    assert len(ctx.messages) == len(history) + 1 + int(aborted)


async def test_other_session_unchanged(plugin):
    ctx = SimpleNamespace(messages=[msg("user", "吃饭") for _ in range(110)])
    await plugin.guard_chat_history(event("other", "吃饭"), ctx)
    assert len(ctx.messages) == 110 and len(ctx.messages[-1].content) == 1


@pytest.mark.parametrize("text", ["不知道呢", "没想好", "我也不清楚呀"])
def test_unanswered_suggestion(text):
    now = datetime(2026, 12, 12, 17, 49)
    turns = [(text, now)]
    assert not proactive_quality.has_topic(("unknown", "", "", ""), turns, [], now)
    assert "指代" in chat_context.guidance(text, [msg("assistant", "下午干嘛呀")])
    assert "谁想吃" in chat_context.guidance(text, [msg("assistant", "想吃什么")])
    reply = "炒饭的事还没个结论呢\n想来陪你"
    assert outreach_context.finish(reply, set(), outreach_context.Cues(), turns, [], now) == (
        "想来陪你",
        {"unconfirmed_proposal"},
    )
    assert (
        outreach_context.finish(reply, set(), outreach_context.Cues(), [("我在考虑炒饭", now)], [], now)[0]
        == reply
    )
    assert (
        outreach_context.finish(
            reply,
            set(),
            outreach_context.Cues(),
            turns,
            [{"label": "做炒饭", "at": now.timestamp() + 60}],
            now,
        )[0]
        == reply
    )


@pytest.mark.parametrize(
    "prompt,prior,feature",
    [
        ("洗澡了", "给你拿毛巾", "毛巾"),
        ("晚安", "盖被子", "被子"),
        ("抱抱", "靠过来", "靠过来"),
        ("吃完了", "把碗收了", "收碗"),
    ],
)
def test_style_cues_are_local(prompt, prior, feature):
    note = chat_context.guidance(prompt, [msg("user", prompt), msg("assistant", prior)])
    assert feature in note
    assert not chat_context.guidance("想聊电影", [msg("user", prompt), msg("assistant", prior)])


def test_recent_rhythm_not_raw_history():
    sample = "那就做饭\n先切菜\n记得洗手喵"
    cue = chat_context.style_signal([sample] * 36)
    assert "三行30次" in cue and "那就开头30次" in cue and "喵收尾" not in cue
    assert "先切菜" not in cue
    assert not chat_context.style_signal([sample] * 5)
    assert not chat_context.style_signal([sample] + ["行"] * 12)
    assert not chat_context.intent_signal("抱抱，帮我看看明天几点出门")
    assert "亲昵" in chat_context.intent_signal("mua")
    assert "重复" in chat_context.older_context([msg("user", "别总重复")])
    assert not chat_context.older_context([msg("assistant", "别总重复")])


@pytest.mark.parametrize("replied", [True, False, None])
@pytest.mark.parametrize("body", [
    "哥哥 洗完怎么没吭声，我都快等睡着了",
    "哥哥\n洗完怎么没吭声，我都快等睡着了",
    "哥哥，洗完怎么没吭声\n我都快等睡着了",
])
def test_stale_silence(body, replied):
    now = datetime(2026, 12, 13, 2, 22)
    clean, why = proactive_quality.check_proactive_assumptions(
        body, [("mua", now)], [], now, replied, outreach="catch_up"
    )
    assert not clean and "reply_pressure" in why
    assert "催回" in chat_context.guidance("怎么会没吭声", [msg("assistant", body)])


def test_stale_hair_and_recent_hair():
    from datetime import timedelta
    now = datetime(2026, 12, 13, 2, 29)
    check = proactive_quality.check_proactive_assumptions
    body = "头发擦干了没，湿着睡明天会头疼"
    for evidence in [
        [("怎么会没吭声", now)],
        [("洗完咯", now - timedelta(hours=2))],
        [("吹干了", now), ("洗完咯", now)],
    ]:
        text, reasons = check(body + "\n想来抱抱你", evidence, [], now, True)
        assert text == "想来抱抱你" and "unconfirmed_hair" in reasons
    for line in ["洗完咯", "头发还湿着"]:
        assert check(body, [(line, now)], [], now, True)[0] == body
    for line in ["如果头发还湿就先擦干吧", "你说「头发擦干了没」好像在问我", "耳机怎么没动静了", "我头发还湿着"]:
        assert check(line, [], [], now, True)[0] == line


async def test_pre_split_segments_are_not_intercepted_twice(plugin, umo, monkeypatch):
    from unittest.mock import AsyncMock

    ctx = plugin.runner.context
    wrapped = AsyncMock(return_value=True)
    original = AsyncMock(return_value=True)
    monkeypatch.setattr(ctx, "send_message", wrapped, raising=False)
    monkeypatch.setattr(ctx, "_splitter_send_wrapper", wrapped, raising=False)
    monkeypatch.setattr(ctx, "_splitter_original_send_message", original, raising=False)
    assert plugin.runner._segment_sender() is original
    outer = AsyncMock(return_value=True)
    monkeypatch.setattr(ctx, "send_message", outer)
    assert plugin.runner._segment_sender() is outer


async def test_new_history_writer_keeps_role_and_session(plugin, umo, monkeypatch):
    from unittest.mock import AsyncMock

    writer = SimpleNamespace(append_message=AsyncMock())

    class Manager:
        async def create_event_writer(self, *, conversation_id, unified_msg_origin):
            assert (conversation_id, unified_msg_origin) == ("here", umo)
            return writer

    monkeypatch.setattr(plugin.runner.context, "conversation_manager", Manager(), raising=False)
    await plugin.runner._append_assistant_history(umo, "想你", cid="here", sent_at=1_800_000_000)
    writer.append_message.assert_awaited_once()
    message = writer.append_message.await_args.args[0]
    assert message["role"] == "assistant" and message["content"].startswith("想你\n<system_reminder>")
