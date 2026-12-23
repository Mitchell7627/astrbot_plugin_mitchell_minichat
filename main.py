"""MiniChat · QQ 私聊的主动聊天、习惯学习与约定提醒。"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import astrbot.api.star as star
from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.core.config.astrbot_config import AstrBotConfig

from .core import timed_sleep, chat_context, expression
from .core.event_detector import EventRuleStore, extract_message_text
from .core.migrations import migrate_config
from .core.reply_guard import (
    bubble_formatter, clean_final_response, clean_loaded_messages, clean_result_chain,
    response_text, save_bubble_text,
)
from .core.proactive_quality import check_chat_timing, needs_timing_check
from .core.panel_api import PanelPageApi, PanelService
from .core.runner import Runner
from .core.store import Store
from .core.persistence import atomic_write_json
from .core.web_panel import PanelHttpServer

TAG = "[Minichat]"

VERSION = "v0.4.0"


class ProactiveMiniPlugin(star.Star):
    def __init__(self, context: star.Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.context = context
        self.config = config

        self.data_dir = star.StarTools.get_data_dir("astrbot_plugin_mitchell_minichat")
        self.store = Store(self.data_dir)

        engine_cfg = {}
        try:
            engine_cfg = self.config.get("custom_engine") or {}
        except Exception:
            engine_cfg = {}
        self.engine_cfg = engine_cfg if isinstance(engine_cfg, dict) else {}

        try:
            self.engine = EventRuleStore(self.data_dir, self.engine_cfg)
        except Exception as e:
            self.engine = None
            logger.error(f"{TAG} 事件规则初始化失败: {e}")

        self.runner = None
        # 后台任务的强引用：asyncio 只保留弱引用，长时间 LLM 调用可能被 GC 掉
        self._bg_tasks: set = set()
        self._semantic_pending: dict = {}
        from .core.reminder_shadow import ReminderShadow
        self.reminder_shadow = ReminderShadow(self)

        self.plugin_dir = Path(__file__).resolve().parent
        self.version = VERSION

        # Web 面板专属的提示词覆盖（不进 AstrBot 原生配置页，只在 Web 端编辑）
        self._web_overrides_path = Path(self.data_dir) / "web_overrides.json"
        self._web_overrides: dict = {}
        self._load_web_overrides()

        # 面板：先建业务层，再注册官方页面 API（低版本 AstrBot 会自行跳过）
        self.panel_service = None
        self.panel_page_api = None
        self.panel_http = None
        try:
            self.panel_service = PanelService(self)
            self.panel_page_api = PanelPageApi(self, self.panel_service)
            self.panel_page_api.register_routes()
        except Exception as e:
            logger.warning(f"{TAG} 面板 API 初始化失败: {e}")

        if self.panel_service is not None:
            try:
                self.panel_http = PanelHttpServer(self, self.panel_service)
            except Exception as e:
                logger.warning(f"{TAG} 独立面板初始化失败: {e}")

    @property
    def friend_cfg(self) -> dict:
        try:
            cfg = self.config.get("friend_settings") or {}
        except Exception:
            cfg = {}
        return cfg if isinstance(cfg, dict) else {}

    # ------------------------------------------------------------------
    # Web 覆盖的提示词（不进原生 schema，仅 Web 面板编辑）
    # ------------------------------------------------------------------
    def _load_web_overrides(self) -> None:
        try:
            if self._web_overrides_path.exists():
                raw = self._web_overrides_path.read_text(encoding="utf-8-sig")
                data = json.loads(raw) if raw.strip() else {}
                if isinstance(data, dict):
                    self._web_overrides = data
        except Exception as e:
            logger.warning(f"{TAG} 读取 web_overrides 失败: {e}")

    def web_override(self, key: str):
        """取某块提示词的 Web 覆盖值；未设置返回 None（用内置默认）。"""
        val = self._web_overrides.get(key)
        return val if isinstance(val, str) and val.strip() else None

    def web_overrides_all(self) -> dict:
        return dict(self._web_overrides)

    def set_web_overrides(self, patch: dict) -> None:
        updated = dict(self._web_overrides)
        for key, val in (patch or {}).items():
            if isinstance(val, str):
                updated[key] = val
        atomic_write_json(self._web_overrides_path, updated)
        self._web_overrides = updated

    async def initialize(self) -> None:
        # 面板先起：即使插件被关闭，也能打开面板把配置改回来
        await self._start_panel()
        if self.engine is None:
            logger.error(f"{TAG} 事件规则不可用，插件不启动")
            return
        if not self.friend_cfg.get("enable", False):
            logger.info(f"{TAG} 插件未启用")
            return
        # 老配置升级：只把仍是出厂默认的项换成新默认，用户改过的原样保留
        try:
            changed = migrate_config(self.config)
            if changed:
                saver = getattr(self.config, "save_config_async", None)
                if saver is not None:
                    await saver()
                else:
                    self.config.save_config()
                logger.info(f"{TAG} 已升级出厂默认配置：{'、'.join(changed)}")
        except Exception as e:
            logger.warning(f"{TAG} 配置升级失败（不影响启动）: {e}")
        if not self.runner:
            self.runner = Runner(self)
        await self.runner.start()

    async def terminate(self) -> None:
        # 消息入口把语义识别任务放在插件自己的 _bg_tasks 里，
        # runner.stop() 只回收 runner._bg_tasks；不在这里取消，
        # 卸载/重载后旧任务仍会跑完并写回旧 Store（覆盖新实例的数据）。
        await self._cancel_bg_tasks()
        self._semantic_pending.clear()
        if self.runner:
            if getattr(self.runner, 'usage', None):
                self.runner.usage.save()
            await self.runner.stop()
            self.runner = None
        await self._stop_panel()

    async def _cancel_bg_tasks(self) -> None:
        """取消并等待插件入口创建的后台识别任务。"""
        tasks = [task for task in list(self._bg_tasks) if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._bg_tasks.difference_update(tasks)

    # ------------------------------------------------------------------
    # 面板
    # ------------------------------------------------------------------
    async def _start_panel(self) -> None:
        if self.panel_http is None:
            return
        try:
            await self.panel_http.start()
        except Exception as e:
            logger.error(f"{TAG} 面板启动异常: {e}")

    async def _stop_panel(self) -> None:
        if self.panel_http is None:
            return
        try:
            await self.panel_http.stop()
        except Exception as e:
            logger.debug(f"{TAG} 面板关闭异常: {e}")

    def panel_status(self) -> dict:
        if self.panel_http is None:
            return {
                "enabled": False, "running": False, "host": "", "port": 0,
                "url": "", "has_password": False, "allow_embed": False,
                "error": "面板未初始化", "insecure": False,
            }
        return self.panel_http.status()

    async def restart_panel(self, host: str | None = None, port: int | None = None) -> dict:
        if self.panel_http is None:
            return {"running": False, "error": "面板未初始化"}
        return await self.panel_http.restart(host=host, port=port)

    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE, priority=100)
    async def on_private_message(self, event: AstrMessageEvent):
        """记录消息、更新事件状态、重排下一次主动消息。"""
        if self.runner is None:
            return
        umo = event.unified_msg_origin
        if umo not in self.runner.sessions():
            return

        received_at = time.time()
        runner = self.runner
        has_manager = getattr(runner.context, "conversation_manager", None) is not None
        cid = None
        if has_manager:
            try:
                cid = await runner._conversation_id(umo)
            except Exception as exc:
                logger.debug(f"{TAG} 会话来源读取失败：{type(exc).__name__}")
            if self.runner is not runner or not runner._result_current(umo):
                return
            runner.bind_message_scene(umo, cid)

        # 面板校正或停用/移除会话可以在两条消息之间使旧队列失效。
        # 必须在新消息递增序号前丢弃，不能把旧片段合并后改挂到新序号。
        queued = self._semantic_pending.get(umo)
        if queued and queued['turn_seq'] != self.store.get(umo, 'turn_seq', 0):
            self._semantic_pending.pop(umo, None)
            queued['task'].cancel()
            self.runner.usage.note('batch_invalidated')

        text = extract_message_text(event)
        sleep_context = False
        timed_candidates = tuple(timed_sleep.candidates(text, pending=bool(runner._timed_sleep_at(umo))))
        if (has_manager and cid and any(not hit.explicit and not hit.cancel for hit in timed_candidates)
                and not timed_sleep.is_sleep_topic(text)):
            last_turn = self.store.get(umo, "turn_seq")
            try:
                sleep_context = await asyncio.wait_for(runner.timed_sleep_context(umo, cid, text, received_at), 0.75)
            except Exception as exc:
                logger.debug(f"{TAG} 定点催睡的上下文读取失败：{type(exc).__name__}")
            if (self.runner is not runner or not runner._result_current(umo)
                    or last_turn != self.store.get(umo, "turn_seq")
                    or self.store.get(umo, "last_message_at", 0) > received_at):
                if hasattr(event, "set_extra"):
                    event.set_extra("_minichat_timed_sleep", {"status": "stale"})
                return

        self.store.touch_message(umo, received_at)
        runner.note_proactive_receipt(umo, text, received_at)
        self.store.reset_unanswered(umo)

        pending = None
        before_intent = self.runner._snapshot(umo)
        try:
            self.runner.update_from_message(umo, text, sleep_context=sleep_context)
            timed_result = runner.take_timed_sleep_result()
            if timed_result and hasattr(event, "set_extra"):
                event.set_extra("_minichat_timed_sleep", timed_result)
            if has_manager and not cid and text.strip() and hasattr(event, "set_extra"):
                event.set_extra("_minichat_scene_turn", self.store.get(umo, "turn_seq"))
            # 与 update 同步取走，保留原会话、消息序号及未消费片段。
            pending = self.runner.take_llm_candidate(umo)
        except Exception as e:
            logger.warning(f"{TAG} 事件识别异常: {e}")

        if getattr(self, 'reminder_shadow', None) is not None:
            self.reminder_shadow.capture(umo, text)
        self.store.save()
        # 用户说话了，重新计时
        self.runner.reschedule_after_message(umo)

        # 图片/空文本仍更新活跃时间、计数与排程，但没有新的文本意图。
        # 不得因此丢弃500ms窗口中上一条有效消息。
        if not text.strip():
            return

        after_intent = self.runner._snapshot(umo)
        unchanged = all(before_intent.get(k) == after_intent.get(k)
                        for k in ('active_event', 'away', 'together', 'sleep_state'))

        if pending:
            try:
                # 明确改口时，旧消息中的活动不能和最新有效片段一并送回模型。
                queued = self._semantic_pending.get(umo)
                if queued and (not unchanged or any(w in text for w in ('不', '没', '别', '取消', '算了', '改成', '改为'))):
                    self._semantic_pending.pop(umo, None)
                    queued['task'].cancel()
                    self.runner.usage.note('batch_invalidated')
                self._queue_semantic(umo, pending)
            except Exception as e:
                logger.debug(f"{TAG} 语义识别任务创建失败: {e}")
        else:
            queued = self._semantic_pending.get(umo)
            neutral = self.runner.neutral_turn(umo)
            if queued and neutral and unchanged:
                queued['turn_seq'] = self.store.get(umo, 'turn_seq')
                if queued.get('gray_fallback'):
                    queued['gray_fallback'] = {**queued['gray_fallback'], 'turn_seq': queued['turn_seq']}
            elif queued:
                self._semantic_pending.pop(umo, None)
                queued['task'].cancel()
                self.runner.usage.note('batch_invalidated')
            # 关键词命中但被判灰区的句子，才是真的「语义层能帮上忙」的场合。
            # 关键词明确否决（reject）的不再问模型——那正是省 token 的地方。
            gray = self.runner.take_gray_review()
            if gray:
                try:
                    task = asyncio.create_task(self.runner.review_gray(umo, gray))
                    self._bg_tasks.add(task)
                    task.add_done_callback(self._bg_tasks.discard)
                except Exception as e:
                    logger.debug(f"{TAG} 灰区复核任务创建失败: {e}")

        # 约定灰度与上面两条并列：模糊句（「快十二点下课」「还有十分钟」）才走到这里
        appt_gray = self.runner.take_appointment_review()
        if appt_gray:
            try:
                task = asyncio.create_task(
                    self.runner.review_appointment_gray(umo, appt_gray)
                )
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)
            except Exception as e:
                logger.debug(f"{TAG} 约定灰度任务创建失败: {e}")

    def _queue_semantic(self, umo: str, candidate: dict):
        queued = self._semantic_pending.get(umo)
        if queued:
            if candidate['text'] not in queued['parts']:
                queued['parts'].append(candidate['text'])
            queued['turn_seq'] = candidate['turn_seq']
            fallback = candidate.get('gray_fallback') or queued.get('gray_fallback')
            queued['gray_fallback'] = {**fallback, 'turn_seq': candidate['turn_seq']} if fallback else None
            self.runner.usage.note('batch_merged')
            return
        queued = {**candidate, 'parts': [candidate['text']]}
        self._semantic_pending[umo] = queued

        async def classify_batch():
            await asyncio.sleep(0.5)  # 从首条起最多500ms，不因后续消息无限延长。
            if self._semantic_pending.get(umo) is not queued:
                return
            self._semantic_pending.pop(umo, None)
            if self.runner is not None:
                await self.runner.classify_with_llm(
                    umo, '，'.join(queued['parts']), queued['turn_seq'],
                    **({'gray_fallback': queued['gray_fallback']} if queued.get('gray_fallback') else {}),
                )
        task = asyncio.create_task(classify_batch())
        queued['task'] = task
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _timed_sleep_reply_result(self, event):
        getter = getattr(event, "get_extra", None)
        result = getter("_minichat_timed_sleep", None) if getter else None
        if result and result["status"] == "saved" and (
                not self.runner or self.runner._timed_sleep_at(event.unified_msg_origin) != result["at"]):
            return {"status": "stale"}
        return result

    async def timed_sleep_request(self, event, req):
        result = self._timed_sleep_reply_result(event)
        if result:
            req.system_prompt = (req.system_prompt or "") + (
                "\n[定点催睡实际结果] " + timed_sleep.confirmation(result) +
                " 用当前角色语气简短说明这个结果。只有保存成功才可承诺到点催。"
            )

    @filter.on_llm_request()
    async def reminder_shadow_request(self, event, req):
        await self.timed_sleep_request(event, req)
        try:
            self.reminder_shadow.attach(event, req)
        except Exception as exc:
            logger.warning(f"{TAG} 提醒影子预检未附加: {type(exc).__name__}")

    @filter.on_llm_response()
    async def reminder_shadow_response(self, event, response):
        try:
            self.reminder_shadow.response(event, response)
        except Exception as exc:
            logger.warning(f"{TAG} 提醒影子统计未保存: {type(exc).__name__}")

    # The historical test harness predates the 4.29 agent hooks.
    @getattr(filter, "on_agent_begin", lambda **_: lambda method: method)()
    async def guard_chat_history(self, event, run_context):
        if self.runner and self.runner._result_current(event.unified_msg_origin):
            getter = getattr(event, "get_extra", None)
            seq = getter("_minichat_scene_turn", None) if getter else None
            if seq is not None:
                try:
                    await self.runner.adopt_new_conversation(event.unified_msg_origin, seq)
                except Exception as exc:
                    logger.debug(f"{TAG} 新会话来源读取失败：{type(exc).__name__}")
            chat_context.prepare(event, run_context, meow=bool(self.friend_cfg.get("meow_bubbles")))
            originals = clean_loaded_messages(run_context.messages)
            if originals:
                event.set_extra("_minichat_history_originals", originals)

    @getattr(filter, "on_agent_done", lambda **_: lambda method: method)()
    async def guard_chat_reply(self, event, run_context, response):
        getter = getattr(event, "get_extra", None)
        if getter:
            chat_context.restore(event, run_context)
            originals = getter("_minichat_history_originals", ())
            for message, content in originals:
                message.content = content
            if originals:
                event.set_extra("_minichat_history_originals", ())
        if self.runner is None or not self.runner._result_current(event.unified_msg_origin):
            return
        refine = None
        timed_result = self._timed_sleep_reply_result(event)
        if timed_result:
            def refine(text):
                return timed_sleep.refine_confirmation(text, self._timed_sleep_reply_result(event))
        elif needs_timing_check(response_text(response)):
            from .core.wall_time import wall_time

            now = wall_time()
            event_text = getattr(event, "message_str", "") or ""
            try:
                turns, appointments = await asyncio.wait_for(self.runner.chat_timing_evidence(
                    event.unified_msg_origin, event_text, now), timeout=0.75)
            except asyncio.TimeoutError:
                turns = ((event_text, now),) if event_text else ()
                appointments = self.runner._appointments(event.unified_msg_origin)

            def refine(text):
                return check_chat_timing(text, turns, appointments, now)

        current = getattr(event, "message_str", "") or ""
        prior_action = bool(getter and getter("_minichat_prior_action", False))
        if not timed_result and expression.intent_signal(current):
            prior = refine

            def refine(text):
                checked, reason = prior(text) if prior else (text, None)
                if reason:
                    return checked, reason
                if not prior_action:
                    checked, tail = expression.trim_command(checked, current)
                    if tail:
                        return checked, tail
                return expression.trim_commentary(checked, current=current)

        reason = clean_final_response(run_context, response, refine=refine)
        if not timed_result and self.friend_cfg.get("meow_bubbles"):
            try:
                await save_bubble_text(self._voice_splitter(), event, response, run_context, current)
            except Exception as exc:
                logger.warning(f"{TAG} 气泡历史预览失败：{type(exc).__name__}")
        if reason:
            self.runner.usage.note("chat_" + reason)
            self.runner.usage.save()
            logger.info(f"{TAG} 普通回复已处理：{reason}")

    def _voice_splitter(self):
        lookup = getattr(self.context, "get_registered_star", None)
        meta = lookup("astrbot_plugin_splitter") if lookup else None
        return getattr(meta, "star_cls", None) if getattr(meta, "activated", True) else None

    @getattr(filter, "on_decorating_result", lambda **_: lambda method: method)(priority=10000)
    async def guard_intermediate_chat_reply(self, event):
        if self.runner is None or not self.runner._result_current(event.unified_msg_origin):
            return
        result = event.get_result()
        if result and result.chain and result.is_model_result():
            # 4.30 can freeze a separate MessageCompleted before on_agent_done.
            # Check the actual output as well, before Splitter consumes it.
            current = getattr(event, "message_str", "") or ""
            timed = self._timed_sleep_reply_result(event)
            getter = getattr(event, "get_extra", None)
            reason = clean_result_chain(
                result.chain, current="" if timed else current,
                prior_action=bool(getter and getter("_minichat_prior_action", False)),
            )
            kind = getattr(getattr(result, "result_content_type", None), "name", "LLM_RESULT")
            if not timed and kind == "LLM_RESULT" and self.friend_cfg.get("meow_bubbles"):
                formatter = bubble_formatter(result.chain, current)
                if formatter:
                    splitter = self._voice_splitter()
                    if getattr(splitter, "preview_bubbles", None) and splitter.accepts_bubbles(event, result):
                        setattr(result, "__minichat_finish_bubbles", formatter)
                    else:
                        formatter([result.chain])
            if reason:
                self.runner.usage.note("chat_delivery_" + reason if reason == "interaction_commentary" else "chat_" + reason)
                self.runner.usage.save()

    @filter.after_message_sent()
    async def on_after_message_sent(self, event: AstrMessageEvent):
        """她（AstrBot）刚把回复发出去：把下一次主动开口往后挪。

        不这么做的话，用户说完话→她回完（常常以表情收尾）→ 一分钟后插件又发
        一条，看起来像她在自问自答。这里只在她自己就是那条消息的发送方时生效，
        插件自己发的主动消息走 context.send_message，不会触发这个钩子。
        """
        if self.runner is None:
            return
        try:
            self.runner.note_bot_reply(event.unified_msg_origin)
        except Exception as e:
            logger.debug(f"{TAG} 回复后重排失败: {e}")
