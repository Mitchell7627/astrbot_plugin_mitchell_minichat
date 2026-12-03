from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_mitchell_minichat.core import proactive_quality as quality
from astrbot_plugin_mitchell_minichat.core.reply_guard import inspect_proactive_text


@pytest.mark.parametrize("text", [
    "[[SEND:HELLO]]\n[[REVIEW:RECALL/GREET|随口打个招呼]]\n要不要听首歌",
    "[[SEND:HELLO]]\n正文：要不要听首歌",
    "[[SEND:GREETING]]\n[[REVIEW:话题不明确]]\n正文：要不要听首歌",
])
def test_bad_label_with_clear_body_is_recovered(text):
    clean, model, _, _, reason = inspect_proactive_text(text)
    assert clean == "要不要听首歌"
    assert model in {"model_unreported", "model_greeting"}
    assert reason == "review_metadata_removed"


@pytest.mark.parametrize("text", [
    "[[SEND:HELLO]]\n作者可能想问近况",
    "[[NO_SEND:UNVERIFIED]]\n正文：要不要听首歌",
    "[[SEND:PRIVATE_THOUGHT]]\n正文：要不要听首歌",
    "[[SEND:HELLO]]\n正文：\n推理：先分析用户意图",
    "[[SEND:HELLO]]\n正文：要不要听首歌\n[[REVIEW:遗漏的标签]]",
])
def test_ambiguous_body_or_skip_stays_blocked(text):
    assert not inspect_proactive_text(text)[0]


def test_self_status_requires_user_confirmation_and_keeps_normal_questions():
    now = datetime(2026, 11, 5, 10, 43)
    title = "小星这边刚忙完一段"
    near = now - timedelta(minutes=4)
    assert quality.check_outreach_continuity(title, (), now, False, ("小星",))[0] == ""
    assert quality.check_outreach_continuity(title, (("我刚忙完了", near),), now, False, ("小星",))[0] == ""
    assert quality.check_outreach_continuity(title, (("小星刚忙完了", near),), now, False, ("小星",))[0] == title
    safe = "你读的那本书讲了什么？\n我想找你说两句"
    assert quality.check_outreach_continuity(safe, (), now, True) == (safe, set())


async def test_actual_previous_send_guides_one_call_and_safe_recovered_body_is_delivered(plugin, umo, clock):
    now = datetime(2026, 11, 5, 10, 43)
    prior = now - timedelta(minutes=85)
    clock.now = now.timestamp()
    plugin.engine_cfg["bot_nicknames"] = "小星"
    runner = plugin.runner
    runner.store.set(umo, "last_proactive_delivery", {"cid": "cid", "at": prior.timestamp() + 0.1})
    history = [{"role": "assistant", "content": f"哥哥？在忙吗\n<system_reminder>Current datetime: {prior:%Y-%m-%d %H:%M:%S}</system_reminder>"}]
    plugin.context.conversation_manager = SimpleNamespace(
        get_curr_conversation_id=AsyncMock(return_value="cid"),
        get_conversation=AsyncMock(return_value=SimpleNamespace(history=history)),
        update_conversation=AsyncMock(),
    )
    model = AsyncMock(return_value=SimpleNamespace(completion_text=
        "[[SEND:HELLO]]\n[[REVIEW:RECALL/GREET|随口打个招呼]]\n哥哥在干嘛呢\n小星这边刚忙完一段\n想来陪你听首歌"))
    plugin.context.get_using_provider = lambda **_: SimpleNamespace(text_chat=model)
    result = await runner._fire(umo)
    model.assert_awaited_once()
    assert "上次主动已经问过" in model.await_args.kwargs["prompt"]
    assert result["delivered_segments"] == 1
    assert plugin.context.send_message.await_args.args[1].get_plain_text() == "想来陪你听首歌"
    assert set(runner.proactive_review.recent()[0]["checks"]) == {
        "review_metadata_removed", "repeated_status_opening", "unconfirmed_experience",
    }
