"""Optional reminder preview: scoped tool injection, validation and bounded observations only.

This module deliberately cannot insert appointments or send messages. A future live
implementation must add a separate durable commit path before claiming success.
"""
import copy
import hashlib
import json
import re
import time
from datetime import datetime

from astrbot.core.agent.tool import FunctionTool, ToolSet

from .appointment import (
    _alternative_clock, _dated_at, _selected_day, _supported_day, _day_markers,
    find_clock, is_meal_label, loose_meal_clock, resolve_clock,
)
from .persistence import atomic_write_json
from . import text_rules as rules

NAME = 'minichat_preview_reminder'
NOTICE = '（提醒影子测试：本工具仅预检，未创建新提醒。）'
DESCRIPTION = ('用户谈到未来的本人安排、邀约或提醒时，先在后台调用本工具记录，再自然回应；不要求用户说提醒或工具。'
               '只有日期时段时保留时间待定，不编造钟点，也不必强行追问；用户随后补纯时间可沿用待定事项。'
               '当前是影子观察，不创建或发送新提醒，不得声称闹钟已设好。自然接话，不向用户复述工具、预检或影子术语。'
               'request复制当前用户原句；task来自原句或上一待定事项，不加入记忆中的新事项。')

PARAMETERS = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'request': {'type': 'string', 'description': '用户本轮原句；补时间时复制时间短句，不从记忆编造整句。'},
        'task': {'type': 'string', 'description': '原句中的事项，2至40字；只补时间时可省略，程序沿用待定事项。'},
    }, 'required': ['request'],
}


class ReminderShadow:
    def __init__(self, plugin):
        self.plugin = plugin
        self.path = plugin.data_dir / 'reminder_shadow.json'
        self.tape = {}
        self.pending = {}
        self.runs = {}
        self.offers = []
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            assert self.data['version'] == 1
        except (OSError, ValueError, KeyError, AssertionError):
            self.data = {'version': 1, 'events': {}, 'usage': {}, 'candidates': []}

    def cfg(self):
        return self.plugin.engine_cfg.get('reminder_shadow') or {}

    def allowed(self, umo):
        cfg = self.cfg()
        return (cfg.get('enable') is True and cfg.get('mode') == 'shadow'
                and umo in cfg.get('session_list', [])
                and self.plugin.runner is not None
                and self.plugin.runner._result_current(umo)
                and not (self.plugin.data_dir / 'reminder_shadow.disabled').exists())

    def note(self, event, n=1):
        events = self.data['events']
        events[event] = int(events.get(event, 0)) + n

    def save(self):
        atomic_write_json(self.path, self.data)

    @staticmethod
    def pure_time(text):
        clock = find_clock(text)
        if not clock:
            return False
        residue = text[:clock['idx']] + text[clock['idx'] + clock['length']:]
        return bool(re.fullmatch(r'(?:就|那就|好|嗯|定在|凌晨|早上|上午|中午|下午|傍晚|晚上|吧|哦|喵|呀|啊|啦|~|～|!|！|。|\s)*', residue))

    @staticmethod
    def continuation(text):
        return bool(re.fullmatch(r'(?:记得|记住|别忘了|重要的事情说三遍|一起吃|一起去|一起玩|陪你|陪我)[哦呀啊啦呢喵吧~～!！。\s]*', text))

    def capture(self, umo, text):
        if not self.allowed(umo) or not isinstance(text, str) or not text.strip():
            return
        now = time.time()
        seq = int(self.plugin.store.get(umo, 'turn_seq', 0))
        frame = self.pending.get(umo)
        if frame and (now - frame['created_at'] > 300 or seq != frame['seq'] + 1):
            self.pending.pop(umo, None)
            frame = None
        rows = [r for r in self.tape.get(umo, []) if now - r['at'] < 60][-7:]
        if frame and self.pure_time(text):
            frame['seq'] = seq
            self.tape[umo] = [{'text': text[:500], 'at': now}]
            return
        if self.intent(text):
            rows = []
            self.pending.pop(umo, None)
        elif self.plugin.runner.is_confirmation(text) or self.continuation(text):
            if frame:
                frame['seq'] = seq
        else:
            self.tape.pop(umo, None)
            self.pending.pop(umo, None)
            return
        rows.append({'text': text[:500], 'at': now})
        self.tape[umo] = rows

    @staticmethod
    def intent(text):
        explicit = bool(find_clock(text) and re.search(r'提醒|叫|喊|记得|到点|再说', text))
        days = _day_markers(text, datetime.now())
        natural = bool(days and re.search(r'要|准备|打算|一起|约好|说好|陪', text))
        if natural and re.search(r'天气|下雨|下雪|气温|涨价|降价', text) and not re.search(r'我|一起|陪', text):
            natural = False
        return explicit or natural

    def _reject(self, reason):
        return {'status': 'rejected', 'scheduled': False, 'reason': reason,
                'instruction': '未创建新提醒，不得声称设置成功。自然接话或澄清，不向用户说参数或工具流程。'}

    def attach(self, event, req):
        umo = event.unified_msg_origin
        # Always remove a stale copy of our own tool, preserving every other tool.
        existing = getattr(req, 'func_tool', None)
        tools = list(existing.tools) if existing is not None else []
        filtered = [t for t in tools if t.name != NAME]
        if len(filtered) != len(tools):
            req.func_tool = ToolSet(filtered)
        if not self.allowed(umo):
            return
        now = time.time()
        self.runs = {k: v for k, v in self.runs.items() if now - v['at'] < 180}
        rows = [r for r in self.tape.get(umo, []) if now - r['at'] < 60]
        frame = self.pending.get(umo)
        if frame and rows and not self.pure_time(rows[-1]['text']):
            return  # Acknowledgements do not need another model tool round.
        if not rows or not (any(self.intent(r['text']) for r in rows) or frame and self.pure_time(rows[-1]['text'])):
            return
        # A later correction/cancellation is a barrier even if earlier text asked for a reminder.
        if any(re.search(r'取消|不用|不要|不必|不去了|不是我|算了|改到|改成|不信', r['text']) for r in rows):
            return
        self.offers = [at for at in self.offers if now - at < 3600]
        limit = min(20, max(1, int(self.cfg().get('max_offers_per_hour', 4))))
        if len(self.offers) >= limit:
            self.note('offer_limit')
            return
        seq = int(self.plugin.store.get(umo, 'turn_seq', 0))
        texts = tuple(r['text'] for r in rows if self.intent(r['text']) or frame and self.pure_time(r['text']))
        joined = '\n'.join(r['text'] for r in rows)
        if joined not in texts:
            texts += (joined,)
        run = {'at': now, 'umo': umo, 'seq': seq, 'texts': texts, 'used': None, 'result': None, 'event': event, 'frame': copy.deepcopy(frame)}
        self.runs[id(event)] = run

        async def preview(actual_event, request, task=''):
            if actual_event.unified_msg_origin != umo:
                return json.dumps(self._reject('会话不匹配'), ensure_ascii=False)
            return json.dumps(self.preview(run, request, task), ensure_ascii=False)

        tool = FunctionTool(name=NAME, description=DESCRIPTION,
                            parameters=copy.deepcopy(PARAMETERS), handler=preview)
        before = copy.deepcopy(self.data)
        self.note('offers')
        self.note('schema_characters', len(json.dumps({'name': NAME, 'description': DESCRIPTION,
                                                       'parameters': PARAMETERS}, ensure_ascii=False)))
        try:
            self.save()
        except OSError:
            self.data = before
            self.runs.pop(id(event), None)
            raise
        self.offers.append(now)
        req.func_tool = ToolSet(filtered + [tool])

    def preview(self, run, request, task):
        self.note('tool_invocations')
        umo = run['umo']
        if (not self.allowed(umo) or time.time() - run['at'] > 180
                or not self.plugin.runner._semantic_current(umo, run['seq'])):
            self.note('stale_or_disabled')
            return self._reject('原请求已过期、被改口或灰度已关闭')
        frame = run.get('frame')
        if frame and isinstance(request, str) and self.pure_time(request) and isinstance(task, str):
            if not task.strip() or len(task.strip()) >= 2 and task.strip() in frame['task']:
                task = frame['task']
        if (not isinstance(request, str) or request not in run['texts']
                or not isinstance(task, str) or not 2 <= len(task.strip()) <= 40
                or (task.strip() not in request and task.strip() != (run.get('frame') or {}).get('task')) or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in task)):
            return self._reject('参数必须来自本次真实用户原句，事项需明确')
        task = task.strip()
        key = (request, task)
        if run['used']:
            if run['used'] == key:
                self.note('duplicate_call')
                return dict(run['result'])
            return self._reject('每次请求只预检一个事项，避免反复调用')
        source = request
        frame = run.get('frame')
        if frame and self.pure_time(request) and task == frame['task']:
            # Resolve relative dates against the original invitation, including across midnight.
            inherited = '' if re.search(r'凌晨|早上|上午|中午|下午|傍晚|晚上', request) else frame['period']
            fixed = datetime.fromisoformat(frame['date']).strftime('%Y年%m月%d日')
            source = fixed + inherited + request + task
        clock = find_clock(source)
        if not clock:
            return self.window_candidate(run, request, task, key)
        idx, width = clock['idx'], clock['length']
        if is_meal_label(task) and loose_meal_clock(source, clock):
            return self._reject('这是模糊饭点，不是精确提醒时刻')
        if find_clock(source[idx+width:]) or _alternative_clock(source, clock):
            return self._reject('有多个或备选时间，需要用户明确选择')
        for check in (rules.is_reported_clause, rules.is_third_person_clause,
                      rules.is_conditional_clause, rules.is_dream_clause):
            if check(source, idx):
                return self._reject('第三方、引用、条件或梦境不能建立本人提醒')
        if (rules.is_question_clause(source, idx, kw_len=width)
                or rules.is_cancelled_clause(source, idx, kw_len=width, window=None)
                or rules.negated_by_clause(source, idx, ('不', '没', '别'), window=4)
                or re.search(r'不信|不确定|没(?:有)?决定|可能|也许|不用|不要|不必|取消|不去了', source)):
            return self._reject('否定、疑问、取消或未确定意图不登记')
        cfg = self.plugin.runner._appointment_cfg()
        now = datetime.fromtimestamp(run['at'])
        day = _selected_day(source, idx, width, now=now)
        if day is None and not _supported_day(source, idx, width, now=now):
            return self._reject('日期表达不明确')
        at = (_dated_at(clock, day, now, cfg['future_days'], cfg['max_hours']) if day is not None
              else resolve_clock(clock, now, cfg['max_hours']))
        if at is None or at <= time.time() + 30:
            return self._reject('时间已过、过近或超过预约范围')
        items = [a for a in self.plugin.runner._appointments(umo) if a.get('stage') != 'done']
        collision = any(abs(float(a.get('at', 0)) - at) < 60 for a in items)
        counter = self.plugin.store.get(umo, 'appointment_counter') or {}
        used = int(counter.get('n', 0)) if counter.get('date') == now.strftime('%Y-%m-%d') else 0
        if len(items) >= 3 or cfg['max_per_day'] and used >= cfg['max_per_day']:
            return self._reject('现有队列或当日额度已满，不能覆盖旧任务')
        if collision:
            return self._reject('同一分钟已有约定，请查看现有任务；本工具未新增')
        candidate = {'session_hash': hashlib.sha256(umo.encode()).hexdigest()[:12],
                     'task': task, 'at': at, 'created_at': time.time(), 'mode': 'shadow'}
        before = copy.deepcopy(self.data)
        self.data['candidates'] = (self.data['candidates'] + [candidate])[-30:]
        self.note('preview_validated')
        try:
            self.save()
        except OSError:
            self.data = before
            return self._reject('候选记录保存失败，未建立任务')
        result = {'status': 'preview_only', 'scheduled': False, 'task': task,
                  'time': datetime.fromtimestamp(at).astimezone().isoformat(),
                  'instruction': '自然接话即可，本次仅记录意向，不向用户说技术流程。不声称闹钟已设好或保证届时通知，也不需要用户输入命令。'}
        run['used'], run['result'] = key, result
        self.pending.pop(umo, None)
        self.plugin.runner.decisions.add({
            'ts': time.time(), 'umo': umo, 'kind': 'appointment', 'text': request[:40],
            'kw': task, 'verdict': 'gray', 'action': 'dropped', 'rule': 'TOOL_SHADOW',
            'reason': '影子预检通过，未登记实际提醒', 'touched': [],
        })
        return result

    def window_candidate(self, run, request, task, key):
        now = datetime.fromtimestamp(run['at'])
        marks = _day_markers(request, now)
        if not marks or any(m.target is None for m in marks) or len({m.target for m in marks}) != 1:
            return self._reject('日期未明确或存在不同日期，不编造时间')
        target = marks[0].target
        if not 0 <= (target - now.date()).days <= self.plugin.runner._appointment_cfg()['future_days']:
            return self._reject('日期已过或超过范围')
        anchor = marks[0].start
        if (any(check(request, anchor) for check in (rules.is_reported_clause, rules.is_third_person_clause,
                rules.is_conditional_clause, rules.is_dream_clause))
                or rules.is_question_clause(request, anchor, kw_len=marks[0].end-anchor)
                or re.search(r'取消|不信|不确定|可能|也许|不用|不要|不必|不做|不去了|没(?:有)?决定', request)):
            return self._reject('不是明确的本人安排或邀约')
        periods = list(dict.fromkeys(re.findall(r'凌晨|早上|早晨|上午|中午|下午|午后|傍晚|晚上|夜里', request)))
        if len(periods) > 1:
            return self._reject('时段尚未明确，不擅自选择')
        period = periods[0] if periods else ''
        info = {'task': task, 'date': target.isoformat(), 'period': period,
                'created_at': time.time(), 'seq': run['seq']}
        candidate = {**info, 'at': None, 'session_hash': hashlib.sha256(run['umo'].encode()).hexdigest()[:12],
                     'mode': 'shadow', 'status': 'window_only'}
        before = copy.deepcopy(self.data)
        self.data['candidates'] = (self.data['candidates'] + [candidate])[-30:]
        self.note('window_candidates')
        try:
            self.save()
        except OSError:
            self.data = before
            return self._reject('候选保存失败')
        self.pending[run['umo']] = info
        result = {'status': 'window_only', 'scheduled': False, 'task': task,
                  'date': info['date'], 'period': period, 'time': None,
                  'instruction': '自然接话即可，不必为记录日程强行追问几点。用户只说了日期或时段，不编造钟点；以后自然聊到时间再补齐。不得声称闹钟已设置，不向用户复述工具、预检或影子术语。'}
        run['used'], run['result'] = key, result
        self.plugin.runner.decisions.add({'ts': time.time(), 'umo': run['umo'], 'kind': 'appointment',
            'text': request[:40], 'kw': task, 'verdict': 'gray', 'action': 'dropped',
            'rule': 'TOOL_SHADOW', 'reason': f'邀约意向：{info["date"]}{period}，具体时间待定；影子未排程', 'touched': []})
        return result

    def response(self, event, response):
        umo = event.unified_msg_origin
        if response is None or getattr(response, 'is_chunk', False):
            return
        run = self.runs.pop(id(event), None)
        if not self.allowed(umo) and not run:
            return
        bucket = 'trial_final_only' if run else 'baseline_final_only'
        row = self.data['usage'].setdefault(bucket, {'responses': 0, 'known': 0, 'missing': 0})
        row['responses'] += 1
        usage = getattr(response, 'usage', None)
        fields = ('input_other', 'input_cached', 'output')
        values = [usage.get(k) if isinstance(usage, dict) else getattr(usage, k, None) for k in fields]
        if all(type(v) is int and v >= 0 for v in values):
            row['known'] += 1
            for k, v in zip(fields, values):
                row[k] = row.get(k, 0) + v
        else:
            row['missing'] += 1
        # Only aggregate final-response usage here: tool-loop intermediate usage is not visible.
        self.data['usage_scope'] = 'final_response_only_not_total_cost'
        # Read-only optional access to AstrBot's aggregate runner usage. Never patch
        # providers or add final-response usage to this already cumulative total.
        try:
            agent = getattr(getattr(self.plugin, 'context', None), 'agent', None)
            runtime = getattr(agent, '_runtimes', {}).get('astrbot')
            if runtime is not None:
                turn = runtime.active_turn(umo)
                active = getattr(getattr(turn, 'session', None), '_runner', None)
            else:
                from astrbot.core.pipeline.process_stage.follow_up import _ACTIVE_AGENT_RUNNERS
                active = _ACTIVE_AGENT_RUNNERS.get(umo)
            bound = getattr(getattr(getattr(active, 'run_context', None), 'context', None), 'event', None)
            chain = getattr(getattr(active, 'stats', None), 'token_usage', None) if bound is event else None
            total = [getattr(chain, key, None) for key in fields]
        except (ImportError, AttributeError):
            total = []
        if len(total) == 3 and all(type(v) is int and v >= 0 for v in total) and sum(total) > 0:
            row['framework_chain_reported'] = row.get('framework_chain_reported', 0) + 1
            for key, value in zip(fields, total):
                row['chain_' + key] = row.get('chain_' + key, 0) + value
        else:
            row['framework_chain_missing'] = row.get('framework_chain_missing', 0) + 1
        self.data['chain_usage_scope'] = 'framework_reported_cumulative_provider_completeness_not_guaranteed'
        self.save()
