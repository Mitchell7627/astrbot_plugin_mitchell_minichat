"""Synthetic checks for time, continuity, and tails after filtering."""
from datetime import datetime, timedelta
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_mitchell_minichat.core import proactive_quality as q
from astrbot_plugin_mitchell_minichat.core import outreach_flow, proactive_review


NOW = datetime(2026, 6, 3, 14, 30)


async def send(plugin, umo, clock, generated, *turns, now=NOW, cid="session"):
    clock.now = now.timestamp()
    plugin.engine_cfg.update(enable_sleep_reminder=False, bot_nicknames="小星")
    history = [{"role": "user", "content": f"{value}\n<system_reminder>Current datetime: {now-timedelta(minutes=age)}</system_reminder>"}
               for value, age in reversed(turns)]
    mgr = Obj(get_curr_conversation_id=AsyncMock(return_value=cid),
              get_conversation=AsyncMock(return_value=Obj(history=history)), update_conversation=AsyncMock())
    plugin.context.conversation_manager = mgr
    provider = AsyncMock(return_value=Obj(completion_text="[[SEND:FOLLOW_UP]]\n" + generated))
    plugin.context.get_using_provider = lambda **kw: Obj(text_chat=provider)
    plugin.context.send_message.reset_mock()
    before = plugin.store.get(umo, "unanswered")
    result = await plugin.runner._fire(umo)
    provider.assert_awaited_once()
    sent = [c.args[1].get_plain_text() for c in plugin.context.send_message.await_args_list]
    assert result["sent"] == bool(sent)
    if sent:
        assert all(v in mgr.update_conversation.await_args.kwargs["history"][-1]["content"] for v in sent)
    else:
        mgr.update_conversation.assert_not_awaited()
        assert plugin.store.get(umo, "unanswered") == before
    return "".join(sent), provider.await_args.kwargs["prompt"]



@pytest.mark.parametrize("extra", ["草莓味那个，我选好了", "姐姐的不许偷吃", "再不吃就被小猫吃掉了"])
@pytest.mark.parametrize("prefix", ["", "冰箱里还有蛋糕\n"])
async def test_orphaned_reference(plugin, umo, clock, extra, prefix):
    sent, _ = await send(plugin, umo, clock, prefix + extra + "\n我想给你唱支歌")
    assert sent == "我想给你唱支歌"


@pytest.mark.parametrize("sep", ["，", " ", "\n", "　", "  "])
def test_preserve_independent_clause(sep):
    body = "我这边刚忙完一轮" + sep + "现在想听歌"
    assert q.check_outreach_continuity(body, (), NOW, False)[0] == "现在想听歌"
    assert q.check_outreach_continuity(body, (("你刚忙完一轮", NOW),), NOW, False)[0] == body
    for text in ("「" + body + "」", "如果" + body):
        assert q.check_outreach_continuity(text, (), NOW, False)[0] == text


@pytest.mark.parametrize("text,prior", [
    ("你还没睡，我也不睡\n要是陪我说两句话就好了", ("晚安", 100)),
    ("抱完就走啊\n我还站在原地呢", ("抱抱", 8)),
    ("先拆盒蛋糕吧", ("我想吃蛋糕", 12)),
    ("刚吃完饭就想吃面包啦", ("一会吃完饭再吃点面包", 90)),
    ("昨晚你说不饿，今天呢", ("我不饿", 45)),
])
async def test_unverified_premises(plugin, umo, clock, text, prior):
    assert not (await send(plugin, umo, clock, text, prior))[0]
    assert not plugin.store.get(umo, "proactive_recent")


@pytest.mark.parametrize("text,prior", [
    ("如果还没睡，要听故事吗", ("晚安", 100)),
    ("先拆盒蛋糕吧", ("冰箱里还有蛋糕", 5)),
    ("草莓味那个，我选好了", ("草莓味的蛋糕送你了", 1)),
    ("刚吃完饭就想吃面包啦", ("我吃完啦", 3)),
    ("「抱完就走」这台词挺逗的", ("抱抱", 5)),
    ("你不睡，我也不睡", ("我还不睡", 2)),
    ("如果有蛋糕就拆盒蛋糕吧", ("好呀", 8)),
    ("昨晚你说不饿，今天呢", ("我不饿", 1050)),
])
async def test_grounded_or_hypothetical(plugin, umo, clock, text, prior):
    assert (await send(plugin, umo, clock, text, prior))[0]


async def test_scoped_history(plugin, umo, clock):
    assert (await send(plugin, umo, clock, "好想吃草莓蛋糕", now=NOW-timedelta(minutes=40)))[0]
    sent, prompt = await send(plugin, umo, clock, "我想吃蛋糕啦\n来听听这首歌吧")
    assert sent == "来听听这首歌吧"
    assert "换个话题" in prompt
    assert (await send(plugin, umo, clock, "想吃蛋糕", ("吃点蛋糕吗", 1), now=NOW+timedelta(minutes=8)))[0]
    plugin.store.reset_unanswered(umo)
    plugin.runner.bind_message_scene(umo, "other")
    assert (await send(plugin, umo, clock, "想吃蛋糕", cid="other", now=NOW+timedelta(minutes=20)))[0]


async def test_opening_not_whole_message(plugin, umo, clock):
    text = "姐姐，在忙什么呀\n小星这边有点安静，想和你聊聊"
    assert (await send(plugin, umo, clock, text, now=NOW-timedelta(hours=10)))[0]
    text = "姐姐，在忙什么呀\n小星这边有点安静，想给你讲个笑话"
    assert (await send(plugin, umo, clock, text))[0] == "想给你讲个笑话"


async def test_recall_time(plugin, umo, clock):
    now = NOW.replace(hour=10)
    sent, prompt = await send(plugin, umo, clock, "早呀\n昨晚你说不饿，今天呢", ("我不饿", 42), now=now)
    assert sent == "早呀"
    assert "09:48" in prompt and "我不饿" in prompt


@pytest.mark.parametrize("header,reason", [
    ("[[SEND:GREETING]]\\ntest", "joined_header"),
    ("[[SEND:MISSING]]\ntext", "unknown_label"),
    ("[[REVIEW:RECENT/QUESTION|x]]\ntext", "header_missing"),
    ("[[SEND:GREETING]]\n[[SEND:GREETING]]\ntext", "body_boundary"),
])
def test_format_diagnostics(header, reason):
    assert proactive_review.parse_review(header)[-1] == "review_metadata_blocked"
    assert proactive_review.blocked_format(header) == reason


def test_only_three_current_session_topics():
    rows = []
    for index, name in enumerate(("炒饭", "奶茶", "汉堡", "蛋糕")):
        body = "想吃" + name
        entry = q.fingerprint(body, NOW.timestamp() - (10-index)*60, ("unknown", "", "", ""))
        entry.update(outreach_flow.features(body, "a"))
        rows.append(entry)
    assert outreach_flow.build(rows, "a", (), NOW).dishes == {"奶茶", "汉堡", "蛋糕"}
    assert not outreach_flow.build(rows, "b", (), NOW).dishes
    assert not outreach_flow.build(rows, "a", (), NOW+timedelta(hours=12)).dishes
    assert outreach_flow.build(rows, "a", (("汉堡", NOW),), NOW).dishes == {"蛋糕", "奶茶"}


@pytest.mark.parametrize("subject,closed", [("self", True), ("her", False)])
def test_cooking_completion(plugin, umo, clock, subject, closed):
    event = {"name": "cooking", "subject": subject}
    plugin.store.set(umo, "active_event", event)
    plugin.runner._activity_signal(umo, "饭做好了", event, NOW.timestamp())
    assert bool(plugin.store.get(umo, "active_event")) != closed


def test_recall_checks_each_time_and_ignores_quoted_evidence():
    line = "昨晚你说想吃蛋糕"
    recent = ("我想吃蛋糕", NOW)
    night = NOW - timedelta(hours=17)
    assert not outreach_flow._wrong_time(line, (recent, ("想吃蛋糕", night)), NOW)
    for example in ("朋友说「想吃蛋糕」", "你想吃蛋糕吗", "如果想吃蛋糕", "想吃面包", "我不想吃蛋糕"):
        assert outreach_flow._wrong_time(line, (recent, (example, night)), NOW)


def test_new_day_or_session_releases_greeting():
    from astrbot_plugin_mitchell_minichat.core import outreach_context as context

    prior = {"cid": "a", "at": NOW.timestamp(), **context.delivery_cues("早安")}
    assert context.cues((), NOW, prior, "a", True).morning
    assert not context.cues((), NOW, prior, "b", True).morning
    midnight = NOW.replace(hour=23, minute=55)
    prior["at"] = midnight.timestamp()
    assert not context.cues((), midnight + timedelta(minutes=10), prior, "a", False).morning


@pytest.mark.parametrize("text", ["明天做好了", "他说饭做好了", "饭做好了吗"])
def test_cooking_not_finished(plugin, umo, clock, text):
    event = {"name": "cooking", "subject": "self"}
    plugin.store.set(umo, "active_event", event)
    plugin.runner._activity_signal(umo, text, event, NOW.timestamp())
    assert plugin.store.get(umo, "active_event") == event
