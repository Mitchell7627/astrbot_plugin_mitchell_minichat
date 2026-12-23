"""Request optimization: count real requests, preserve batching semantics and privacy."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from astrbot.core.message.components import Plain
from astrbot_plugin_mitchell_minichat.core.model_usage import ModelUsage


async def message(plugin,umo,text):
    await plugin.on_private_message(SimpleNamespace(unified_msg_origin=umo,message_str=text,get_messages=lambda:[Plain(text)]))


async def drain(plugin):
    if plugin._bg_tasks:
        results = await asyncio.gather(*list(plugin._bg_tasks),return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError):
                raise result


@pytest.mark.parametrize("text",["我知道了","知道啦","收到啦","明白了","好的"])
async def test_confirmation_saves_request(plugin,umo,clock,text):
    chat=AsyncMock(return_value=SimpleNamespace(completion_text='{"event":"none","done":false}'))
    plugin.context.get_using_provider=lambda **kw:SimpleNamespace(text_chat=chat)
    await message(plugin,umo,text)
    await drain(plugin)
    chat.assert_not_awaited()


async def test_burst_only_one_request_and_order_preserved(plugin,umo,clock,monkeypatch):
    classify=AsyncMock(return_value={"name":"shower","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备埋头码字了")
    await message(plugin,umo,"我准备去冲个澡了")
    await drain(plugin)
    classify.assert_awaited_once()
    assert classify.await_args.args[1]=="我准备埋头码字了，我准备去冲个澡了"
    assert plugin.store.get(umo,"active_event")["name"]=="shower"


@pytest.mark.parametrize("tail",["我知道了","你好","嗯"])
async def test_activity_not_lost_before_neutral_tail(plugin,umo,clock,monkeypatch,tail):
    classify=AsyncMock(return_value={"name":"shower","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备去冲个澡了")
    await message(plugin,umo,tail)
    await drain(plugin)
    classify.assert_awaited_once()
    assert classify.await_args.args[1]=="我准备去冲个澡了"
    assert plugin.store.get(umo,"active_event")["name"]=="shower"


@pytest.mark.parametrize("new",["我正在吃饭","我去睡觉了","我不去冲个澡"])
async def test_new_intent_invalidates_unsent_request(plugin,umo,clock,monkeypatch,new):
    classify=AsyncMock(return_value={"name":"shower","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备去冲个澡了")
    await message(plugin,umo,new)
    await drain(plugin)
    classify.assert_not_awaited()
    assert (plugin.store.get(umo,"active_event") or {}).get("name")!="shower"


async def test_social_and_unknown_activity_still_can_use_model(plugin,umo,clock,monkeypatch):
    classify=AsyncMock(return_value={"name":"none","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我要抱抱")
    await drain(plugin)
    classify.assert_awaited_once()


async def test_late_result_cannot_overwrite_new_state(plugin,umo,clock,monkeypatch):
    start,release=asyncio.Event(),asyncio.Event()
    async def classify(*args):
        start.set();await release.wait();return {"name":"shower","done":False}
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备去冲个澡了")
    await asyncio.wait_for(start.wait(),2)
    await message(plugin,umo,"我正在吃饭")
    release.set()
    await drain(plugin)
    assert plugin.store.get(umo,"active_event")["name"]=="eating"


async def test_metrics_known_unknown_and_no_payload_leaks(tmp_path):
    meter=ModelUsage(tmp_path)
    chat=AsyncMock(side_effect=[
        SimpleNamespace(usage=SimpleNamespace(input_other=10,input_cached=100,output=5)),
        SimpleNamespace(completion_text="none"),
    ])
    provider=SimpleNamespace(text_chat=chat)
    for _ in range(2):
        await meter.call(provider,"classification",prompt="PRIVATE_TEXT",system_prompt="PRIVATE_PERSONA")
    data=json.loads(meter.path.read_text())
    row=data["purposes"]["classification"]
    assert row["requests"]==2 and row["usage_reported"]==1 and row["usage_missing"]==1
    assert row["input_other"]==10 and row["input_cached"]==100 and row["output"]==5
    assert "PRIVATE" not in meter.path.read_text()


async def test_correction_drops_superseded_fragment(plugin,umo,clock,monkeypatch):
    classify=AsyncMock(return_value={"name":"none","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备去冲个澡了")
    await message(plugin,umo,"我不去冲个澡了，我准备埋头码字了")
    await drain(plugin)
    classify.assert_awaited_once()
    submitted=classify.await_args.args[1]
    assert "埋头码字" in submitted and "冲个澡" not in submitted


async def test_sessions_never_merge(plugin,umo,clock,monkeypatch):
    other="test:FriendMessage:2"
    monkeypatch.setattr(plugin.runner,"sessions",lambda:[umo,other])
    classify=AsyncMock(return_value={"name":"none","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备埋头码字了")
    await message(plugin,other,"我准备去冲个澡了")
    await drain(plugin)
    assert classify.await_count==2
    submitted={call.args[0]:call.args[1] for call in classify.await_args_list}
    assert submitted=={umo:"我准备埋头码字了",other:"我准备去冲个澡了"}


async def test_keyword_with_unknown_clause_preserves_immediate_state(plugin,umo,clock,monkeypatch):
    classify=AsyncMock(return_value={"name":"none","done":False})
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    await message(plugin,umo,"我准备去冲个澡了")
    await message(plugin,umo,"我正在吃饭，我准备埋头码字了")
    assert plugin.store.get(umo,"active_event")["name"]=="eating"
    await drain(plugin)
    classify.assert_not_awaited()
    assert plugin.store.get(umo,"active_event")["name"]=="eating"


async def test_custom_keyword_review_not_skipped_as_confirmation(plugin,umo,clock,monkeypatch):
    rule=next(r for r in plugin.runner.engine._rules if r["name"]=="shower")
    rule["keywords"].append("知道了")
    classify=AsyncMock(return_value={"name":"none","done":False})
    review=AsyncMock()
    monkeypatch.setattr(plugin.runner,"classify_text",classify)
    monkeypatch.setattr(plugin.runner,"review_gray",review)
    await message(plugin,umo,"我知道了")
    await drain(plugin)
    review.assert_awaited_once()
    classify.assert_not_awaited()


async def test_metrics_errors_and_cancellation(tmp_path):
    meter=ModelUsage(tmp_path)
    provider=SimpleNamespace(text_chat=AsyncMock(side_effect=RuntimeError("failed")))
    with pytest.raises(RuntimeError):
        await meter.call(provider,"classification",prompt="private")
    entered=asyncio.Event()
    async def blocked(**kw):
        entered.set()
        await asyncio.Event().wait()
    provider.text_chat=blocked
    task=asyncio.create_task(meter.call(provider,"event_gray",prompt="private"))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    loaded=ModelUsage(tmp_path).data["purposes"]
    assert loaded["classification"]["errors"]==1
    assert loaded["event_gray"]["cancelled"]==1
