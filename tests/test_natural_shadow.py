import copy
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from astrbot.core.provider.entities import ProviderRequest, LLMResponse
from astrbot_plugin_mitchell_minichat.core.reminder_shadow import NAME, NOTICE


@pytest.fixture
def shadow(plugin,umo,clock):
    plugin.engine_cfg['reminder_shadow']={'enable':True,'mode':'shadow','session_list':[umo],'max_offers_per_hour':20}
    return plugin.reminder_shadow


def message(p,s,u,text):
    p.runner.update_from_message(u,text)
    s.capture(u,text)


def attach(s,u):
    e=SimpleNamespace(unified_msg_origin=u);r=ProviderRequest(system_prompt='PRIVATE')
    s.attach(e,r)
    return e,r


async def preview(s,u,request,task):
    e,req=attach(s,u)
    assert req.func_tool and req.func_tool.get_tool(NAME)
    result=json.loads(await req.func_tool.get_tool(NAME).handler(e,request=request,task=task))
    return e,result


@pytest.mark.parametrize('text',[
 '明天下午要做汉堡，一起吃哦',
 '明天下午要做汉堡\n一起吃哦',
 '我准备明天下午做汉堡，一起吃哦',
])
async def test_natural_invitation_records_window_without_inventing_clock(plugin,umo,clock,shadow,text):
    message(plugin,shadow,umo,text)
    before=copy.deepcopy(plugin.store.data)
    e,out=await preview(shadow,umo,text,'做汉堡')
    assert out['status']=='window_only' and out['date']=='2026-11-03' and out['period']=='下午'
    assert out['time'] is None and out['scheduled'] is False
    assert shadow.data['candidates'][-1]['at'] is None
    assert plugin.store.data==before
    plugin.context.send_message.assert_not_awaited()
    response=LLMResponse(role='assistant',completion_text='好呀，明天一起吃~')
    shadow.response(e,response)
    assert response.completion_text=='好呀，明天一起吃~' and NOTICE not in response.completion_text


async def test_separate_raw_messages_can_be_copied_as_natural_sentence(plugin,umo,shadow):
    message(plugin,shadow,umo,'明天下午要做汉堡')
    message(plugin,shadow,umo,'一起吃哦')
    e,out=await preview(shadow,umo,'明天下午要做汉堡\n一起吃哦','做汉堡')
    assert out['status']=='window_only'


@pytest.mark.parametrize('reply,hour,minute',[
 ('两点半',14,30),('那就两点半吧',14,30),('上午十点吧',10,0),
])
async def test_natural_time_reply_completes_prior_invitation(plugin,umo,clock,shadow,reply,hour,minute):
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text)
    await preview(shadow,umo,text,'做汉堡')
    message(plugin,shadow,umo,reply)
    before=copy.deepcopy(plugin.store.data)
    e,out=await preview(shadow,umo,reply,'做汉堡')
    assert out['status']=='preview_only'
    assert datetime.fromisoformat(out['time']).replace(tzinfo=None)==datetime(2026,11,3,hour,minute)
    assert plugin.store.data==before and out['scheduled'] is False


async def test_original_relative_date_survives_midnight(plugin,umo,clock,shadow):
    clock.now=datetime(2026,11,2,23,59).timestamp()
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text);await preview(shadow,umo,text,'做汉堡')
    clock.now+=120
    message(plugin,shadow,umo,'两点半')
    e,out=await preview(shadow,umo,'两点半','做汉堡')
    assert datetime.fromisoformat(out['time']).replace(tzinfo=None)==datetime(2026,11,3,14,30)


@pytest.mark.parametrize('barrier',[
 '算了不做了','取消了','换个话题吧','我下午两点半开会',
])
async def test_new_intent_cannot_reuse_old_invitation(plugin,umo,shadow,barrier):
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text);await preview(shadow,umo,text,'做汉堡')
    message(plugin,shadow,umo,barrier)
    message(plugin,shadow,umo,'两点半')
    e,req=attach(shadow,umo)
    assert not req.func_tool or req.func_tool.get_tool(NAME) is None


@pytest.mark.parametrize('barrier',['clear','remove_add','expire'])
async def test_manual_barrier_or_expiry_stops_time_refinement(plugin,umo,clock,shadow,barrier):
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text);await preview(shadow,umo,text,'做汉堡')
    if barrier=='clear':plugin.panel_service.task_action({'action':'clear_appointment','umo':umo})
    elif barrier=='remove_add':
        for a in ('remove','add'):plugin.panel_service.task_action({'action':a,'umo':umo})
    else:clock.now+=301
    message(plugin,shadow,umo,'两点半')
    e,req=attach(shadow,umo)
    assert not req.func_tool or req.func_tool.get_tool(NAME) is None


@pytest.mark.parametrize('text',[
 '明天要下雨了','明天汉堡要涨价了','以后陪着我','今天汉堡挺好吃',
])
def test_ordinary_future_topics_do_not_offer_trial(plugin,umo,clock,shadow,text):
    message(plugin,shadow,umo,text)
    e,req=attach(shadow,umo)
    assert not req.func_tool


@pytest.mark.parametrize('text',[
 '昨天要做汉堡，一起吃哦','如果明天要做汉堡，一起吃哦',
 '他说他明天要做汉堡','你明天要做汉堡吗',
 '明天或后天要做汉堡，一起吃哦','明天要做汉堡，但取消了',
])
async def test_invalid_or_nonself_window_is_not_recorded(plugin,umo,clock,shadow,text):
    message(plugin,shadow,umo,text)
    e,req=attach(shadow,umo)
    if req.func_tool:
        out=json.loads(await req.func_tool.get_tool(NAME).handler(e,request=text,task='做汉堡'))
        assert out['status']=='rejected'
    assert not shadow.data['candidates']


async def test_time_reply_does_not_need_model_to_repeat_task_field(plugin,umo,clock,shadow):
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text);await preview(shadow,umo,text,'做汉堡')
    message(plugin,shadow,umo,'两点半')
    e,req=attach(shadow,umo)
    out=json.loads(await req.func_tool.get_tool(NAME).handler(e,request='两点半'))
    assert out['task']=='做汉堡' and out['status']=='preview_only'


async def test_wrong_task_cannot_replace_pending_invitation(plugin,umo,shadow):
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text);await preview(shadow,umo,text,'做汉堡')
    message(plugin,shadow,umo,'两点半')
    e,req=attach(shadow,umo)
    out=json.loads(await req.func_tool.get_tool(NAME).handler(e,request='两点半',task='吃火锅'))
    assert out['status']=='rejected'


async def test_acknowledgement_does_not_spend_second_tool_offer(plugin,umo,shadow):
    text='明天下午要做汉堡，一起吃哦'
    message(plugin,shadow,umo,text);await preview(shadow,umo,text,'做汉堡')
    n=shadow.data['events']['offers']
    message(plugin,shadow,umo,'好呀')
    e,req=attach(shadow,umo)
    assert req.func_tool is None and shadow.data['events']['offers']==n
