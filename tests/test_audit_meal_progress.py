from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_mitchell_minichat.core import proactive_quality as quality

NOW = datetime(2026, 11, 2, 17, 5)
UNKNOWN = ("unknown", "", "", "")


@pytest.mark.parametrize("wording", [
    "姐姐～三个多小时都没理我 我都有点困了",
    "你人都去哪了，怎么一直不吭声",
    "一直等不到你说话呢",
    "午饭后就没动静了",
])
@pytest.mark.parametrize("replied", [True, False, None])
def test_reply_pressure_is_removed_with_or_without_receipt(wording, replied):
    text = wording + "。\n想来跟你聊两句"
    clean, checks = quality.check_proactive_assumptions(text, (), (), NOW, replied)
    assert clean == "想来跟你聊两句"
    assert checks & {"reply_pressure", "reply_received", "no_reply_unverified"}


@pytest.mark.parametrize("text", [
    "刚才耳机两个多小时都没声音，调一下音量试试？",
    "你提过「怎么一声不吭的」这句话",
    "如果他一直不吭声，就先问问有没有听见吧",
    "有空再聊呀",
])
def test_safe_sound_quotations_and_greetings(text):
    assert quality.check_proactive_assumptions(text, (), (), NOW, True) == (text, set())


def test_only_pressure_clause_is_removed_in_mixed_message():
    clean, reasons = quality.check_proactive_assumptions(
        "新耳机半天都没声音，你怎么一声不吭的，我想和你聊聊", (), (), NOW, True)
    assert clean == "新耳机半天都没声音，我想和你聊聊"
    assert reasons == {"reply_pressure"}


def test_meal_completion_outlives_dialogue_and_has_scope():
    turns = (("刚吃完面条呢\n等下想听歌", NOW.replace(hour=14, minute=29)),
             ("那就煮面条吧", NOW.replace(hour=13, minute=4)))
    meal = quality.meal_context(turns, NOW, ())
    assert (meal.name, meal.phase, meal.dish) == ("lunch", "finished", "面")
    clean, reasons = quality.check_scene_facts("姐姐～面吃完了没呀\n想来听你说会儿话", UNKNOWN, (),
                                               meal=meal, now=NOW)
    assert clean == "想来听你说会儿话"
    assert reasons == {"closed_meal_followup"}
    for text in ("晚上想吃什么？", "晚饭吃了没呀？", "饺子想不想吃？", "我去给你煮点面吧"):
        assert quality.check_scene_facts(text, UNKNOWN, (), meal=meal, now=NOW) == (text, set())

    restarted = quality.meal_context((("我刚开始吃晚饭", NOW), *turns), NOW, ())
    assert (restarted.name, restarted.phase) == ("dinner", "eating")


def test_assignment_is_not_evidence_of_preparation():
    now = NOW.replace(hour=13, minute=50)
    turns = (("来了来了", now - timedelta(minutes=68)),
             ("小星炒吧", now - timedelta(minutes=98)),
             ("小星想吃什么呀？", now - timedelta(minutes=99)))
    meal = quality.meal_context(turns, now, ("小星",))
    assert meal.owner == "bot" and meal.phase == ""
    text = "那个炒饭还炒不炒呀。\n再拖一会我就自己先吃了。\n想来陪你说会儿话"
    clean, reasons = quality.check_scene_facts(text, UNKNOWN, (), meal=meal, now=now)
    assert clean == "想来陪你说会儿话" and reasons == {"meal_already_assigned"}
    invented = "饭菜还热着，先帮你端菜"
    assert quality.check_scene_facts(invented, UNKNOWN, (), meal=meal, now=now) == (
        "", {"unconfirmed_scene_detail", "unsupported_followup"})
    assert quality.check_scene_facts(invented, UNKNOWN, (("饭菜还热着", now),), meal=meal, now=now) == (
        invented, set())
    assert quality.check_scene_facts("我去炒饭吧", UNKNOWN, (), meal=meal, now=now) == ("我去炒饭吧", set())


@pytest.mark.parametrize("body", ["他吃完了", "如果吃完咯就过来", "吃完了吗？", "「吃完咯」是她说的", "我还没吃完"])
def test_no_fabricated_completion_from_ambiguous_turn(body):
    assert quality.meal_context(((body, NOW),), NOW, ()).phase != "finished"


async def test_old_completed_meal_is_in_model_hint_and_filtered_from_actual_delivery(plugin, umo, clock):
    clock.now = NOW.timestamp()
    prior = [
        {"role": "user", "content": "那就煮面条吧\n<system_reminder>Current datetime: 2026-11-02 13:04:00</system_reminder>"},
        {"role": "user", "content": "刚吃完面条呢\n等下想听歌\n<system_reminder>Current datetime: 2026-11-02 14:29:00</system_reminder>"},
    ]
    plugin.context.conversation_manager = SimpleNamespace(
        get_curr_conversation_id=AsyncMock(return_value="cid"),
        get_conversation=AsyncMock(return_value=SimpleNamespace(history=prior)),
        update_conversation=AsyncMock(),
    )
    model = AsyncMock(return_value=SimpleNamespace(
        completion_text="[[SEND:CONFIRMED_TOPIC]]\n姐姐～面吃完了没呀\n想来跟你聊两句",
    ))
    plugin.context.get_using_provider = lambda **_: SimpleNamespace(text_chat=model)
    result = await plugin.runner._fire(umo)
    assert result["delivered_segments"] == 1
    model.assert_awaited_once()
    assert "用户已确认午饭吃完" in model.await_args.kwargs["prompt"]
    assert plugin.context.send_message.await_args.args[1].get_plain_text() == "想来跟你聊两句"
    assert "closed_meal_followup" in plugin.runner.proactive_review.recent()[0]["checks"]
