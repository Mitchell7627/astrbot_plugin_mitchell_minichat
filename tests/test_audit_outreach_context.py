"""Synthetic dialogue fixtures for the final ordinary-message checks."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_mitchell_minichat.core import outreach_context as context
from astrbot_plugin_mitchell_minichat.core import proactive_quality as quality


NOW = datetime(2026, 12, 9, 15, 15)
UNKNOWN = ("unknown", "", "", "")


def turns(*messages):
    return tuple((msg, NOW - timedelta(minutes=i + 1)) for i, msg in enumerate(messages))


@pytest.mark.parametrize("body", ["吃了哦", "我吃了", "吃过了喵", "已经吃了呀"])
def test_answer_is_completion_without_activity_boost(plugin, umo, body, clock):
    clock.now = NOW.timestamp()
    runner = plugin.runner
    runner.update_from_message(umo, body)
    assert not runner.store.get(umo, "active_event")
    assert runner.store.get(umo, "latest_activity_signal")["label"] == "已经吃完"
    assert quality.meal_context(turns(body), NOW).phase == "finished"


@pytest.mark.parametrize(
    "body", ["吃了？", "他吃了哦", "吃了没", "如果吃了", "我没吃", "我正在吃饭", "「我吃了」"]
)
def test_ambiguous_completion(body):
    assert quality.meal_context(turns(body), NOW).phase != "finished"


def test_skipped_meal_assumption_after_completion():
    wish = quality.meal_context(turns("吃了哦", "想吃三明治"), NOW)
    assert wish.phase == "finished" and not wish.dish
    meal = quality.meal_context(turns("吃了哦", "我在吃三明治"), NOW)
    assert meal.dish == "三明治"
    offer = "你要是还没吃 我给你做个三明治"
    assert quality.check_scene_facts(offer, UNKNOWN, (), meal=meal, now=NOW)[0] == ""
    for text in ("要是晚饭还没吃，我给你做饭", "要是明天还没吃，我就给你带饭", "我还没吃，要不要一起吃？"):
        assert quality.check_scene_facts(text, UNKNOWN, (), meal=meal, now=NOW)[0] == text
    assert quality.meal_context(turns("我正在吃饭", "我吃了"), NOW).phase == "eating"


@pytest.mark.parametrize(
    "evidence,expected",
    [
        ((), False),
        (("想买帽子",), False),
        (("他说我们下周一起买帽子",), False),
        (("我们下周一起买手套",), False),
        (("我们这周一起买帽子",), False),
        (("下周一起买帽子吗？",), False),
        (("下周一起买帽子",), True),
        (("帽子不买了", "下周一起买帽子"), False),
        (("我们下周一起买帽子", "帽子不买了"), True),
    ],
)
def test_claim_needs_matching_action_object_time_and_no_later_retraction(evidence, expected):
    text = "说好下周去买帽子的，还算数吧"
    assert bool(context.finish(text, set(), context.Cues(), turns(*evidence), (), NOW)[0]) == expected


def test_real_appointment_supports_claim_and_respects_date():
    text = "说好明天一起买帽子的"
    for offset, allowed in [(1, True), (-1, False), (2, False)]:
        item = {"label": "买帽子", "at": (NOW + timedelta(days=offset)).timestamp()}
        assert bool(context.finish(text, set(), context.Cues(), (), [item], NOW)[0]) == allowed


def test_plans_do_not_imply_preparation():
    plan = "那碗粥说好了要留着的，还算数吧"
    evidence = turns("给你留着那碗粥")
    text = plan + "\n我刚热了一遍\n想和你一起听首歌"
    assert context.finish(text, set(), context.Cues(), evidence, (), NOW)[0] == plan + "\n想和你一起听首歌"
    assert context.finish(text, set(), context.Cues(), (), (), NOW)[0] == "想和你一起听首歌"


@pytest.mark.parametrize(
    "body",
    [
        "你是不是忘了人家",
        "忙完记得回来找我",
        "你再不出来我就推门啦",
        "昨晚那块蛋糕你还补不补给我",
        "我这有蛋糕，分你一块吗",
    ],
)
def test_unsupported_or_pressuring_sentence_keeps_independent_line(body):
    assert context.finish(body + "\n想你啦", set(), context.Cues(), (), (), NOW)[0] == "想你啦"


@pytest.mark.parametrize(
    "body",
    [
        "你说的「你是不是忘了人家」我记得",
        "我想去买帽子",
        "要不要一起吃蛋糕？",
        "如果我们说好去买帽子，我就提前出发",
        "我想先陪你",
        "哥哥好呀",
    ],
)
def test_free_expression(body):
    assert context.finish(body, set(), context.Cues(), (), (), NOW) == (body, set())


def test_recent_disclosure_ends_on_recovery_and_expires():
    for evidence, needed in [
        (turns("嗯", "我很难过"), True),
        (turns("好多了", "我很难过"), False),
        (turns("他说「我很难过」"), False),
        ((("我很难过", NOW - timedelta(minutes=31)),), False),
    ]:
        assert context.cues(evidence, NOW, {}, "cid", None).comfort == needed


def test_delivered_style_cues_are_scoped():
    row = {"cid": "a", "at": NOW.timestamp() - 50, **context.delivery_cues("姐姐，在忙吗")}
    cues = context.cues((), NOW, row, "a", False)
    assert cues.varied_opening and cues.unanswered_question
    assert not context.cues((), NOW, row, "b", False).varied_opening
    assert not context.cues((), NOW, row, "a", True).unanswered_question
    assert not context.cues((), NOW + timedelta(hours=10), row, "a", False).varied_opening


def attach(plugin, history, body):
    manager = SimpleNamespace(
        get_curr_conversation_id=AsyncMock(return_value="cid"),
        get_conversation=AsyncMock(return_value=SimpleNamespace(history=history)),
        update_conversation=AsyncMock(),
    )
    plugin.context.conversation_manager = manager
    model = AsyncMock(return_value=SimpleNamespace(completion_text="[[SEND:FOLLOW_UP]]\n" + body))
    plugin.context.get_using_provider = lambda **_: SimpleNamespace(text_chat=model)
    return model, manager


async def test_filtered_tail_never_enters_history_or_count(plugin, umo, clock):
    clock.now = NOW.timestamp()
    model, manager = attach(plugin, [], "冰箱里还有蛋糕\n姐姐，是给我留的吗")
    result = await plugin.runner._fire(umo)
    model.assert_awaited_once()
    assert not result["sent"]
    plugin.context.send_message.assert_not_awaited()
    manager.update_conversation.assert_not_awaited()
    assert not plugin.runner.store.get(umo, "unanswered")
    assert "orphan_followup" in plugin.runner.proactive_review.recent()[0]["checks"]


async def test_supportive_prompt_and_independent_line_survives(plugin, umo, clock):
    clock.now = NOW.timestamp()
    history = [
        {
            "role": "user",
            "content": "我很难过\n<system_reminder>Current datetime: 2026-12-09 15:12:00</system_reminder>",
        }
    ]
    model, manager = attach(plugin, history, "以后记得把我放在第一位\n我陪你坐一会儿")
    result = await plugin.runner._fire(umo)
    model.assert_awaited_once()
    assert "倾诉" in model.await_args.kwargs["prompt"]
    assert result["delivered_segments"] == 1
    assert plugin.context.send_message.await_args.args[1].get_plain_text() == "我陪你坐一会儿"
    assert "第一位" not in manager.update_conversation.await_args.kwargs["history"][-1]["content"]
    assert "comfort_mismatch" in plugin.runner.proactive_review.recent()[0]["checks"]


def test_phone_reminder_has_to_be_grounded():
    text = "别再刷手机啦，早点休息"
    assert context.clean_sleep(text, (), NOW) == "早点休息"
    assert context.clean_sleep(text, turns("我在刷手机"), NOW) == text
    assert context.clean_sleep(text, turns("手机放下了", "我在刷手机"), NOW) == "早点休息"


async def test_sleep_reminder_keeps_independent_phrase(plugin, umo, clock):
    clock.now = NOW.replace(hour=23, minute=47).timestamp()
    plugin.engine_cfg.update(
        enable_sleep_reminder=True, remind_window_start="23:30", remind_window_end="00:20", wake_time="07:25"
    )
    model, manager = attach(plugin, [], "")
    model.return_value = SimpleNamespace(completion_text="别再刷手机啦，一起休息吧")
    result = await plugin.runner._fire(umo)
    assert result["sent"]
    model.assert_awaited_once()
    assert plugin.context.send_message.await_args.args[1].get_plain_text() == "一起休息吧"
    assert "手机" not in manager.update_conversation.await_args.kwargs["history"][-1]["content"]


def test_time_in_claim_is_not_compared_by_character_offset():
    claim = "说好了明天下午两点一起买帽子"
    assert context.supported(claim, turns("明天下午两点我们一起买帽子"), (), NOW)
    assert not context.supported(claim, turns("明天下午三点我们一起买帽子"), (), NOW)


async def test_unsupported_followup_does_not_repeat_prior_question(plugin, umo, clock):
    clock.now = NOW.timestamp()
    runner = plugin.runner
    runner.store.set(
        umo,
        "last_proactive_delivery",
        {"cid": "cid", "at": NOW.timestamp() - 300, **context.delivery_cues("姐姐，醒了没？")},
    )
    model, _ = attach(plugin, [], "姐姐，你醒了没\n有点想和你听听歌")
    result = await runner._fire(umo)
    assert result["sent"]
    assert "别连续发问" in model.await_args.kwargs["prompt"]
    assert "称呼起头" in model.await_args.kwargs["prompt"]
    assert plugin.context.send_message.await_args.args[1].get_plain_text() == "有点想和你听听歌"


def test_dessert_confirmation_and_later_correction():
    text = "我这有蛋糕，分你一块吗"
    for evidence, supported in [
        (turns("我给你买了蛋糕"), True),
        (turns("蛋糕已经吃完", "我给你买了蛋糕"), False),
        (turns("我想给你买蛋糕"), False),
        (turns("我给你买了冰淇淋"), False),
    ]:
        assert bool(context.finish(text, set(), context.Cues(), evidence, (), NOW)[0]) == supported


def test_cooking_observations_have_separate_evidence():
    body = "粥还热着\n我刚把厨房收拾完"
    assert context.finish(body, set(), context.Cues(), turns("粥还热着"), (), NOW)[0] == "粥还热着"


@pytest.mark.parametrize("tail,minute", [("一起出发", 0), ("一块吃饭", 0), ("一分出门", 1), ("一刻到", 15)])
def test_clock_keeps_following_phrase(tail, minute):
    clock = quality.find_clock("两点" + tail)
    assert (clock["h"], clock["m"]) == (2, minute)
    assert clock["length"] == (2 if minute == 0 else 4)
