import copy
import json
from types import SimpleNamespace

import pytest
from astrbot.core.agent.tool import ToolSet, FunctionTool
from astrbot.core.provider.entities import LLMResponse, ProviderRequest, TokenUsage
from astrbot_plugin_mitchell_minichat.core.reminder_shadow import NAME, NOTICE, ReminderShadow


@pytest.fixture
def shadow(plugin,umo,clock):
    plugin.engine_cfg['reminder_shadow']={'enable':True,'mode':'shadow','session_list':[umo],'max_offers_per_hour':20}
    return plugin.reminder_shadow


def prepare(p,s,u,text):
    p.runner.update_from_message(u,text)
    s.capture(u,text)
    e=SimpleNamespace(unified_msg_origin=u)
    req=ProviderRequest(prompt='modified memory context',system_prompt='PRIVATE_PERSONA')
    p.reminder_shadow.attach(e,req)
    return e,req


async def call(req,e,request,task):
    tool=req.func_tool.get_tool(NAME)
    return json.loads(await tool.handler(e,request=request,task=task))


@pytest.mark.parametrize('text,task',[
 ('12点叫我做汉堡吧','做汉堡'),('中午12点提醒我炒菜','炒菜'),
 ('明天下午三点提醒我取快递','取快递'),('后天中午十二点提醒我拿文件','拿文件'),
])
async def test_preview_never_schedules_or_sends(plugin,umo,clock,shadow,text,task):
    e,req=prepare(plugin,shadow,umo,text)
    before=copy.deepcopy(plugin.store.data)
    out=await call(req,e,text,task)
    assert out['status']=='preview_only' and out['scheduled'] is False
    assert plugin.store.data==before
    plugin.context.send_message.assert_not_awaited()
    assert ReminderShadow(plugin).data['candidates'][-1]['task']==task


@pytest.mark.parametrize('mode',['off','not_allowlisted','live','disabled_file'])
def test_off_and_unapproved_modes_do_not_offer(plugin,umo,shadow,mode):
    if mode=='off':plugin.engine_cfg['reminder_shadow']['enable']=False
    elif mode=='not_allowlisted':plugin.engine_cfg['reminder_shadow']['session_list']=[]
    elif mode=='live':plugin.engine_cfg['reminder_shadow']['mode']='live'
    else:(plugin.data_dir/'reminder_shadow.disabled').write_text('off')
    e,req=prepare(plugin,shadow,umo,'12点提醒我炒菜')
    assert not req.func_tool or req.func_tool.get_tool(NAME) is None


@pytest.mark.parametrize('text',['我知道了','今天天气很好','我正在洗澡','以后陪着我','记得提醒我','十二点天气不错'])
def test_ordinary_chat_does_not_add_tools_or_touch_prompt(plugin,umo,shadow,text):
    e,req=prepare(plugin,shadow,umo,text)
    assert req.func_tool is None and req.system_prompt=='PRIVATE_PERSONA'


@pytest.mark.parametrize('text,task',[
 ('昨天12点提醒我炒菜','炒菜'),('十五天后12点提醒我炒菜','炒菜'),
 ('11月31日12点提醒我炒菜','炒菜'),('我不信12点会提醒我炒菜','炒菜'),
 ('如果12点提醒我炒菜','炒菜'),('他说12点提醒我炒菜','炒菜'),
 ('12点提醒我炒菜吗','炒菜'),('12点或13点提醒我炒菜','炒菜'),
 ('12点提醒我炒菜，13点提醒我取快递','炒菜'),('明天12点可能提醒我炒菜','炒菜'),
])
async def test_unsafe_or_ambiguous_candidates_rejected(plugin,umo,shadow,text,task):
    e,req=prepare(plugin,shadow,umo,text)
    if req.func_tool is not None:
        out=await call(req,e,text,task)
        assert out['status']=='rejected'
    assert not shadow.data['candidates']


async def test_arguments_must_come_from_real_user_not_injected_prompt(plugin,umo,shadow):
    text='12点提醒我炒菜'
    e,req=prepare(plugin,shadow,umo,text)
    for request,task in [('明天12点提醒我打游戏','打游戏'),(text,'买机票'),(text,'炒菜\n'),(text,'\ud800')]:
        assert (await call(req,e,request,task))['status']=='rejected'


async def test_duplicate_and_different_second_calls(plugin,umo,shadow):
    text='12点提醒我炒菜'
    e,req=prepare(plugin,shadow,umo,text)
    one=await call(req,e,text,'炒菜')
    assert await call(req,e,text,'炒菜')==one
    assert len(shadow.data['candidates'])==1
    assert (await call(req,e,text,'提醒我'))['status']=='rejected'


@pytest.mark.parametrize('action',['new_message','clear','remove','disable','timeout','cross_session'])
async def test_stale_or_invalid_calls_never_record(plugin,umo,clock,shadow,action):
    text='12点提醒我炒菜'
    e,req=prepare(plugin,shadow,umo,text)
    if action=='new_message':plugin.runner.update_from_message(umo,'取消了')
    elif action=='clear':plugin.panel_service.task_action({'action':'clear_appointment','umo':umo})
    elif action=='remove':plugin.panel_service.task_action({'action':'remove','umo':umo})
    elif action=='disable':plugin.engine_cfg['reminder_shadow']['enable']=False
    elif action=='timeout':clock.now+=181
    else:e=SimpleNamespace(unified_msg_origin='other:FriendMessage:2')
    assert (await call(req,e,text,'炒菜'))['status']=='rejected'
    assert not shadow.data['candidates']


async def test_write_failure_does_not_claim_success(plugin,umo,shadow,monkeypatch):
    text='12点提醒我炒菜'
    e,req=prepare(plugin,shadow,umo,text)
    monkeypatch.setattr(shadow,'save',lambda:(_ for _ in ()).throw(OSError('disk full')))
    out=await call(req,e,text,'炒菜')
    assert out['status']=='rejected' and not shadow.data['candidates']


def test_copy_toolset_keeps_other_tools_and_prompt(plugin,umo,shadow):
    text='12点提醒我炒菜'
    plugin.runner.update_from_message(umo,text);shadow.capture(umo,text)
    other=FunctionTool(name='other',description='another tool',parameters={'type':'object','properties':{}})
    original=ToolSet([other])
    e=SimpleNamespace(unified_msg_origin=umo)
    req=ProviderRequest(func_tool=original,system_prompt='PRIVATE')
    shadow.attach(e,req)
    assert len(original.tools)==1 and len(req.func_tool.tools)==2
    assert req.func_tool.get_tool('other') is other and req.system_prompt=='PRIVATE'


@pytest.mark.parametrize('follow',['我知道了','记得哦~','重要的事情说三遍'])
def test_confirmation_after_debounce_preserves_request(plugin,umo,shadow,follow):
    text='12点提醒我炒菜'
    plugin.runner.update_from_message(umo,text);shadow.capture(umo,text)
    plugin.runner.update_from_message(umo,follow);shadow.capture(umo,follow)
    req=ProviderRequest();e=SimpleNamespace(unified_msg_origin=umo)
    shadow.attach(e,req)
    assert req.func_tool and req.func_tool.get_tool(NAME)


@pytest.mark.parametrize('follow',['换个话题吧','取消了','明天吧','我去睡觉了'])
def test_new_topic_or_correction_does_not_offer_old_intent(plugin,umo,shadow,follow):
    text='12点提醒我炒菜'
    plugin.runner.update_from_message(umo,text);shadow.capture(umo,text)
    plugin.runner.update_from_message(umo,follow);shadow.capture(umo,follow)
    req=ProviderRequest();e=SimpleNamespace(unified_msg_origin=umo)
    shadow.attach(e,req)
    assert not req.func_tool


async def test_response_usage_is_partial_and_shadow_notice(plugin,umo,shadow):
    text='12点提醒我炒菜'
    e,req=prepare(plugin,shadow,umo,text)
    await call(req,e,text,'炒菜')
    resp=LLMResponse(role='assistant',completion_text='收到',usage=TokenUsage(input_other=10,input_cached=20,output=3))
    shadow.response(e,resp)
    assert NOTICE not in resp.completion_text and resp.completion_text == '收到'
    assert shadow.data['usage']['trial_final_only']['input_other']==10
    assert shadow.data['usage_scope']=='final_response_only_not_total_cost'
    shadow.response(SimpleNamespace(unified_msg_origin=umo),LLMResponse(role='assistant',completion_text='hi'))
    assert shadow.data['usage']['baseline_final_only']['missing']==1
    assert 'PRIVATE_PERSONA' not in shadow.path.read_text(encoding='utf-8')


def test_hourly_cap(plugin,umo,shadow):
    plugin.engine_cfg['reminder_shadow']['max_offers_per_hour']=1
    prepare(plugin,shadow,umo,'12点提醒我炒菜')
    e,req=prepare(plugin,shadow,umo,'13点提醒我取快递')
    assert req.func_tool is None


async def test_actual_astrbot_tool_executor_adapter(plugin,umo,shadow):
    try:
        from astrbot.core.star.tool_execution import call_local_llm_tool
    except ImportError:
        from astrbot.core.astr_agent_tool_exec import call_local_llm_tool
    text='12点提醒我炒菜'
    e,req=prepare(plugin,shadow,umo,text)
    ctx=SimpleNamespace(context=SimpleNamespace(event=e))
    results=[r async for r in call_local_llm_tool(context=ctx,handler=req.func_tool.get_tool(NAME).handler,
             method_name='decorator_handler',request=text,task='炒菜')]
    assert any('preview_only' in str(r) for r in results)


@pytest.mark.parametrize('reason',['full','quota','collision'])
async def test_old_schedule_conflicts_are_not_overwritten(plugin,umo,clock,shadow,reason):
    if reason=='full':
        for t in ('明天15点开会','明天16点下课','明天17点到家'):
            plugin.runner.update_from_message(umo,t)
    elif reason=='collision':plugin.runner.update_from_message(umo,'中午12点吃饭')
    else:plugin.store.set(umo,'appointment_counter',{'date':'2026-11-02','n':100})
    text='12点提醒我炒菜';e,req=prepare(plugin,shadow,umo,text)
    old=copy.deepcopy(plugin.store.data)
    out=await call(req,e,text,'炒菜')
    assert out['status']=='rejected' and plugin.store.data==old


def test_failed_attach_does_not_leave_a_tool(plugin,umo,shadow,monkeypatch):
    text='12点提醒我炒菜'
    plugin.runner.update_from_message(umo,text);shadow.capture(umo,text)
    monkeypatch.setattr(shadow,'save',lambda:(_ for _ in ()).throw(OSError('disk full')))
    e=SimpleNamespace(unified_msg_origin=umo);req=ProviderRequest()
    with pytest.raises(OSError):shadow.attach(e,req)
    assert req.func_tool is None and not shadow.runs and not shadow.offers


@pytest.mark.parametrize('same_event',[True,False])
def test_framework_chain_usage_is_separate_and_bound_to_event(plugin,umo,shadow,monkeypatch,same_event):
    e=SimpleNamespace(unified_msg_origin=umo)
    bound=e if same_event else SimpleNamespace(unified_msg_origin=umo)
    active=SimpleNamespace(run_context=SimpleNamespace(context=SimpleNamespace(event=bound)),
                           stats=SimpleNamespace(token_usage=TokenUsage(input_other=30,input_cached=60,output=9)))
    from astrbot.core.pipeline.process_stage import follow_up
    if hasattr(follow_up, "_ACTIVE_AGENT_RUNNERS"):
        monkeypatch.setitem(follow_up._ACTIVE_AGENT_RUNNERS,umo,active)
    else:
        turn = SimpleNamespace(session=SimpleNamespace(_runner=active))
        runtime = SimpleNamespace(active_turn=lambda key: turn if key == umo else None)
        monkeypatch.setattr(plugin.context, "agent", SimpleNamespace(_runtimes={"astrbot": runtime}), raising=False)
    shadow.response(e,LLMResponse(role='assistant',completion_text='ok',usage=TokenUsage(input_other=10,input_cached=20,output=3)))
    row=shadow.data['usage']['baseline_final_only']
    assert row['input_other']==10
    if same_event:assert row['chain_input_other']==30 and row['framework_chain_reported']==1
    else:assert 'chain_input_other' not in row and row['framework_chain_missing']==1


async def test_native_config_save_enables_live_object_without_changing_other_settings(plugin,umo):
    shadow=plugin.reminder_shadow
    assert not shadow.allowed(umo)
    before=copy.deepcopy(dict(plugin.config))
    setting={'enable':True,'mode':'shadow','session_list':[umo],'max_offers_per_hour':2}
    await plugin.panel_service.config_save({'patch':{'custom_engine':{'reminder_shadow':setting}}})
    assert shadow.allowed(umo)
    assert plugin.panel_service.config_get()['custom_engine']['reminder_shadow']==setting
    after=copy.deepcopy(dict(plugin.config))
    before['custom_engine'].pop('reminder_shadow',None)
    after['custom_engine'].pop('reminder_shadow',None)
    assert before==after
