"""Local comparison of delivered proactive messages."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from .appointment import _day_markers, find_clock, resolve_clock
from .splitter import split_text
from . import text_rules as rules


NO_SEND = "[[NO_SEND]]"


_TOPICS = {
    "shoulder": re.compile(
        r"(?:借|给|搭|靠|挨).{0,8}肩膀|肩膀.{0,12}(?:借|搭|靠|挨|给你)|"
        r"靠过来|让我挨着|往这边靠"
    ),
    "bed": re.compile(r"(?:挪|卷|抢|分).{0,8}被[子窝]|被[子窝].{0,10}(?:挪|卷|跑|抢)|"
                      r"再.{0,4}(?:眯|闭|赖|睡).{0,6}(?:会|五分钟|眼)|再眯|再五分钟"),
    "waiting": re.compile(r"(?:一直|还在|就在)?等(?:你|哥哥)(?:回[来家]|到家)"),
    "arrival_check": re.compile(r"还没到|走到哪|到(?:教室|店里)了没|离店还远|到了(?:记得|说一声)"),
}
_DESSERT = re.compile(r"布丁|甜点|蛋糕|冰淇淋")
_DESSERT_STATE = re.compile(r"冰箱|还剩|凉着|留(?:着|给)|买好了|摆桌上|拿出来|有得吃")
_DESSERT_PRESSURE = re.compile(r"(?:再不|不来|不吃).{0,16}(?:就|先).{0,16}吃(?:掉|了|完)|(?:就|先).{0,12}把.{0,12}吃(?:掉|了|完)")
_DESSERT_INVITE = re.compile(r"想吃|一起吃|要吃|想来点|吃.{0,10}(?:吧|喵|咯|啦)(?:[。！？!?]|$)")
_DESSERT_RESERVE_CHOICE = re.compile(
    r"(?:(?:我)?(?:还在)?犹豫|要不要|是不是该)(?:把)?(?:这份|那份)?(?:布丁|甜点|蛋糕|冰淇淋)"
    r"(?:要不要|是不是该)?留到.{0,12}(?:再)?吃"
)
_DESSERT_FACTS = {
    "reserved": re.compile(r"留(?:好|了|着|给)|给.{0,6}留"),
    "bought": re.compile(r"买(?:好|了)|刚买"),
    "stock": re.compile(r"还剩|还有|有得吃|凉着|在冰箱|冰箱.{0,5}(?:有|放|里那|里还)|摆桌上|放(?:在|进)?冰箱"
                        r"|(?:手边|这边|这里|这儿)(?:还|正好)?有"),
    "chilled": re.compile(r"冰了|冷藏(?:好|了)"),
    "taken": re.compile(r"(?:摸|拿|掏)出(?:来)?(?:了|[一两]?个)|刚(?:摸|拿|掏)出"),
}
_DESSERT_IN_FRIDGE = re.compile(rf"冰箱(?:里面?|内)?(?:的|还有|有|放着|剩下)(?:那份|那块|那盒)?(?:{_DESSERT.pattern})"
                                rf"|(?:{_DESSERT.pattern})(?:还)?在冰箱")
_MEAL_OFFER_CONDITION = re.compile(r"^(?:你|哥哥|姐姐)?(?:还)?没(?:有)?吃(?:饭)?的话\s*")
_DESSERT_GONE = re.compile(r"吃完|吃光|吃掉了|没有|没剩|没留|没买|不剩|不留")
_DESSERT_ACTOR = re.compile(r"([我你])(?:还|先|也|已经|刚|亲自|特地|帮你|给你|给我){0,4}(?:留|买|冰了|冷藏|摸出|拿出|掏出)")
_CLAUSE_BREAK = re.compile(r"[，,、。！？!?；;\n]+")
_IMAGINED = re.compile(r"如果|假如|要是|假设|假装|想象|的话")
_FICTIONAL = re.compile(r"^(?:我们|我|就|来|不如|一起|再){0,4}(?:假装|想象)")
_QUESTION = re.compile(r"[?？]|要不要|会不会|是不是|(?:吗|么|了没(?:有)?)[喵呀呢啊。！\s]*$")
_SPECULATION = re.compile(r"听说|据说|好像|大概|可能|应该|估计|吧[喵呀呢啊。！\s]*$")
_RECENT_DEED = re.compile(
    r"^(?P<actor>我|你)?\s*(?:这边|那边|手头)?\s*(?:今天|刚才|刚刚|这会儿)?\s*"
    r"(?:已经|刚|才)?\s*(?P<negative>还没|没有|没)?"
    r"(?P<deed>收工|下班|到家|洗完澡|泡完澡)(?P<tail>[^，。！？；\n]*)$"
)
_RECENT_SIGHT = re.compile(
    r"^(?P<actor>我|你)?\s*(?:刚才|刚刚|今天|回来的时候|回家路上|路上|刚)"
    r"(?P<lead>.{0,8}?)(?:看见|看到|瞧见|遇见|遇到|碰见)(?:了)?(?P<object>.{2,32})$"
)

_AFFECTION = r"(?:抱(?:抱|一下)|亲(?:亲|一下)|贴贴|蹭蹭|摸摸头|啵+|么么+|mua+|(?:有点|好|很)?想你了?|喜欢你|爱你)"
_AFFECTIVE_SIGNAL = re.compile(_AFFECTION, re.I)
_SOCIAL_ONLY = re.compile(
    r"(?:(?:好[的呀啊啦喵哦]?|嗯+|哦+|噢+|啊+|喵+|哈+|嘿+|在吗|收到|知道了|我知道了|(?:我也?|还|也)?(?:不知道|不清楚|没想好|没决定|不确定)[呢呀啊喵哦啦嘛]*|明白了|行[呀啊吧]?|"
    rf"可以[呀啊]?|是的|对[呀啊哦]?|没事|谢谢|早安|晚安|你好|{_AFFECTION}|"
    r"你在吗|哥哥|姐姐|宝贝|笨笨(?:的)?|小笨蛋|ok(?:ay)?|yes|yep|lol|hi|hey|hello|3|"
    r"[喔咯呢诶欸呀啦哒呜唔]+))+", re.I,
)
_CHAT_MARKER = re.compile(r"\[CQ:[^\]\n]+\]|\[(?:表情|图片|语音|视频|动画表情|贴纸|戳一戳)(?::[^\]\n]*)?\]")
_USER_OUTSIDE = re.compile(
    r"(?:在(?:外面|外头|外边|路上|回去的路上)|(?:还)?没(?:回家|回来|到家)|"
    r"(?:刚|已经)出门|还没回(?:过?来|去|[呢呀吗喵\s。？！!?]|$)|"
    r"还没到(?:家|学校|教室|店里|公司|宿舍|车站|那儿|那里|(?=[喵呀呢啊哦吗么吧\s]*$))|"
    r"走到哪(?!一步|个阶段)|离店还远|(?:几点|什么时候)(?:才|能|会|可以)?(?:到家|回家|回来)|"
    r"(?:到家|到学校|到教室|到店里|回家|回来)(?:了)?(?:没[有]?|了[吗么]|了吗))"
)
_RETURN_QUERY = re.compile(
    r"^(?:(?:你|哥哥|姐姐|宝宝|宝贝)[ \t]*)?(?:今晚|今天|现在|这会儿|晚上)?"
    r"(?:还|会|能|要|已经|还会|应该|快|该|差不多){0,3}(?:回来|回家|到家)"
    r"(?:了?(?:吧|吗|嘛|么|没|没有)|了没)[呀啊呢喵~～。!！?？]*$"
)
_OUTSIDE_SUBJECT = re.compile(r"(?:你们|你|哥哥|姐姐|他|她|我)(?:现在|这会儿|还|已经|刚|是不是|该不会|一直|都|又){0,4}$")
_AWAY_TAIL = re.compile(r"^(?:(?:要是|如果)(?:你|哥哥|姐姐)?还没回|(?:到(?:家|店里|教室)?|回家)了?(?:再|记得|就|跟我|告诉我)|路上(?:慢点|小心)|(?:先|就先)(?:把|给你).{0,12}(?:焐热|暖好))")
_AWAY_NEGATIVE = re.compile(r"(?:我|咱俩|我们|^)(?:现在|其实|一直|已经|刚|还|早就|都|又){0,4}(?:在家|在一起|回到家|没出门|不在外面|到家[了啦咯喽]|回来了|回家了|在你身边|在你旁边|在一起吗)")
_AWAY_POSITIVE = re.compile(r"^(?:我)?(?:现在|这会儿|还|刚刚|刚|已经|仍然|仍|又){0,3}(?:在外面|在外头|在外边|在路上|在(?:回家|去.{1,12})的路上|没到家|没回家|出门了)")

_STORAGE = (r"冰箱|冷藏(?:柜|室)|冷冻(?:柜|室)|柜子|抽屉|桌(?:子)?上|篮子|烤箱|锅里|厨房")
_EXISTENCE = r"(?:还)?(?:有|剩(?:下|着)?|留着|放着|摆着|躺着)"
_GONE = r"(?:已经)?(?:没有|没剩|不剩|吃完|吃光|用完|扔掉|卖光|空了|没了)"
_AMOUNT = r"(?:(?:那|这|一|两|几|[二三四五六七八九十\d]+)(?:袋|盒|包|份|块|瓶|杯|盘|碗|个|张|颗|条|串|把|本|支|件))"
_ITEM_END = r"(?:还(?:有|剩|在|放|摆|躺|留)|没了|没有|没剩|吃完|吃光|用完|扔掉|放着|摆着|躺着|留着|[了呢喵呀啊哦喔啦咯吧吗么]+$|$)"
_INVENTORY_HEAD = re.compile(
    rf"(?P<place>{_STORAGE})(?:里面|里|内|上)?(?:现在|其实|已经|就|真的|还|都|又){{0,3}}"
    rf"(?P<verb>{_GONE}|{_EXISTENCE}|(?={_AMOUNT}))\s*(?:{_AMOUNT})?"
    rf"(?P<item>[\w\u4e00-\u9fff]{{1,18}}?)(?={_ITEM_END})", re.I,
)
_STOCK_HEAD = re.compile(
    rf"^(?P<place>家里|这儿|这里)?(?:现在|目前)?\s*(?P<verb>还(?:有|剩(?:下|着)?)|没有|没剩)\s*"
    rf"(?P<amount>{_AMOUNT})?(?P<item>[\w\u4e00-\u9fff]{{1,18}}?)(?={_ITEM_END})"
)
_INVENTORY_TAIL = re.compile(
    rf"^(?:{_AMOUNT})?(?P<item>[\w\u4e00-\u9fff]{{1,18}}?)"
    rf"(?P<verb>{_GONE}|(?:还)?(?:在|放在|摆在|放进))(?:(?P<place>{_STORAGE}))?"
    r"(?:里面|里|内|上)?[了喵呀呢吧咯啊吗么啦哦喔]*$"
)
_PREPARATION = r"(?:烤好|煮好|做好|泡好|烧好|热好|准备好|备好|切好|洗好|包好|买好|煮好了?|做了|买了)"
_PREP = re.compile(
    rf"^(?P<actor>我|你|哥哥|姐姐)?(?:今天|刚刚|刚才|刚|已经|早就|都|先|给你|给我|帮你|帮我){{0,5}}"
    rf"(?P<negative>没有|还没|没)?(?:(?P<action>{_PREPARATION})(?:了)?(?:{_AMOUNT})?"
    rf"(?P<item>[\w\u4e00-\u9fff]{{1,18}}?)|(?:{_AMOUNT})?(?P<item_first>[\w\u4e00-\u9fff]{{1,18}}?)"
    rf"(?:(?P<suffix_actor>我|你)(?:刚刚|刚|已经|早就|都|给你|给我){{0,4}})?"
    rf"(?P<action_last>{_PREPARATION}))[了喵呀呢咯啊啦吗么哦喔吧]*$"
)
_FINISH_LEAD = r"(?P<actor>我|你|他|她|哥哥|姐姐)?(?:今天|刚刚|刚才|刚|已经|才|总算|这会儿|刚把|把){0,5}(?P<negative>没有|还没|没)?"
_FINISH = re.compile(
    rf"^{_FINISH_LEAD}(?:(?P<activity>[\w\u4e00-\u9fff]{{1,14}}?)(?P<done>收工|完工|做完|结束|弄完|忙完|录完|拍完|写完)|"
    r"(?P<verb>录制|录|拍|写|剪|画|练|修)完(?:了)?(?P<object>[\w\u4e00-\u9fff]{1,14}?))"
    r"[了喵呀呢咯啊啦吗么吧哦喔]*$"
)
_NOT_FACT = re.compile(r"^(?:我|你|他|她|我们|哥哥|姐姐)?(?:如果|假如|要是|只要|假设|假装|想象|下次|等到|等你|等我|明天|后天|昨天|前天|待会|等会|打算|想要|想吃|想去|提议|刚想到|能不能|要不要)")
_ITEM_META = re.compile(r"^(?:什么|东西|点什么|一点|一些|好吃的|没有|没了|了|呢|啊|呀|吧|喵|咯|吗|么|在|了没|我|你|他|她|它|谁|机会|时间|点困|点饿|点累)$")
_SUPPLY_TAIL = re.compile(r"^(?:(?:那|就|你|我|哥哥|姐姐|来|先|我们|一起|要不|要不要|咱们){0,6}(?:包|拿|端|吃掉|热|煮)(?:来|吧|了|点|一下|那|这个|那个|饺子|还是|不如)|(?:不然|否则|那就|你选一个))")
_WORK_TAIL = re.compile(r"^(?:(?:你|哥哥|姐姐)?(?:听没听|听了没|听了吗|听过没|(?:要不要|想不想|想听|来)听(?:一下|一段|一会|听|吗|么|看)|给你听|(?:要不要|想不想|想)看(?:一下|一段|看)))")

_ARRIVAL_PROMPT = re.compile(
    r"还没到(?:吗|呢|[？?]|$)|走到哪|到(?:家|学校|教室|店里)了没|离店还远|"
    r"到(?:家|学校|教室|店里)?了?.{0,4}(?:说一声|告诉我|报个?平安)"
)
_DESTINATION = re.compile(r"到(家|学校|教室|店里)")
_TRIP_TARGET = re.compile(r"(?:出发去|在去|去|往|赶去)(学校|教室|店里)(?:了|的路上|路上)")
_BATH_CONTEXT = re.compile(r"洗澡|浴缸|浴室|泡澡|出浴|再泡下去|还没洗完澡")
_BATH_EXIT = re.compile(r"还不出来|还没出来|起来吧|快(?:从浴缸)?出来|该出来|再泡.{0,8}晕|出来换|出来吧")
_BATH_NOW = re.compile(r"还没洗完|还在泡|再泡|泡一会儿再出来|出来后.{0,10}(?:擦干|擦头发|换衣)")
_LONG_SOAK = re.compile(r"(?:别|不要)泡(?:得)?(?:太|这么|那么)久|泡(?:了|得)这么久")
_IN_THERE = re.compile(r"还在(?:里头|里面|里边)|还没出来")
_COOL_WATER = re.compile(r"水(?:都|已经|快|有点){0,3}(?:要)?凉")
_OTHER_SOAK = re.compile(r"茶|咖啡|燕麦|泡面|泡脚|泡茶|泡衣服")
_HYPOTHETICAL = re.compile(r"如果|假如|要是|洗澡的话|泡澡的话|洗澡时|泡澡时|下次.{0,8}(?:洗澡|泡澡)")
_BATH_DETAIL = re.compile(r"头发|擦干|毛巾|换衣|水温|别着凉")
_WASH_FINISHED = re.compile(
    r"^(?:我们|我|哥哥)?(?:早就|刚刚|已经|终于|总算|刚)?"
    r"(?:洗完(?:澡)?|泡完(?:澡)?|洗好澡)[了咯啦喵呀哦呢]+(?=$|\s|抱抱|贴贴)"
)
_WASH_STARTED = re.compile(
    r"^(?:我们|我|哥哥)?(?:现在|这会儿)?"
    r"(?:(?:还在|正在|在)(?:洗澡|泡澡)|(?:又去|再去|去)(?:洗澡|泡澡)[了咯啦])"
)
_WASH_PROGRESS_QUESTION = re.compile(
    r"^(?:你|哥哥|姐姐)?\s*(?:现在|这会儿|已经|终于)?"
    r"(?:(?:澡)?(?:洗|泡)(?:完(?:澡)?|好澡)(?:了)?\s*(?:没有|没(?!有)|吗|么|吧)(?!必要|关系|问题|理由)|"
    r"还没(?:洗|泡)完(?:澡)?(?:吗|么|吧|呀))"
)
_BOOKING = re.compile(r"(?:票|座位|行程)(?:都|也|刚|已经|早就|总算|是|已经都|都已经){0,3}"
                      r"(?:订好|定好|买好|买了|已订)|"
                      r"(?:订好|定好|买好)了[^，。！？；\n]{0,5}(?:票|座位)")
_PLAN_OBJECT = re.compile(r"演唱会|音乐会|电影票|电影|车票|机票|饭局|聚会|开会|吃饭|门票")
_PLAN_CLAIM = re.compile(r"有个|有一场|说好了|约好了|定好了|已经安排|已经预约|已经订了|已经定了|安排好了")
_PLAN_DIRECTIVE = re.compile(r"(?:到时候|届时|到时|那天).{0,10}(?:要|得|记得)(?:到|去|在).{1,24}")
_PLAN_TAIL = re.compile(r"^(?:到时候|届时|那天|票|座位|后台|到时|记得去后台)")
_QUOTED = re.compile(r'```[\s\S]*?```|`[^`\n]+`|[「“『][^」”』\n]*[」”』]|"[^"\n]*"')
_UNCONFIRMED = re.compile(r"没|不|取消|如果|假如|打算|想去|要不要|[?？]|吗[呀呢喵\s]*$")
_CONFIRMATION = re.compile(r"说好|约好|确认|就定|确实|要去|会去|去看|去参加|有个|有一场")
_RETRACTED = re.compile(r"取消|不去了|不去看|退票|票退了|改期|改到")


def _normalize(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())


def _bigrams(value):
    return {value[i:i+2] for i in range(len(value)-1)}


def _near_duplicate(first, second):
    if first == second:
        return True
    if min(len(first), len(second)) < 7:
        return False
    a, b = _bigrams(first), _bigrams(second)
    return len(a & b) / len(a | b) >= .78


def _concrete_plan(sentence):
    return not re.search(r"[?？]|^(?:如果|假如|要是)|吗[喵呀呢\s。]*$", sentence.strip()) and bool(
        _BOOKING.search(sentence) or _PLAN_DIRECTIVE.search(sentence)
        or _PLAN_CLAIM.search(sentence) and _PLAN_OBJECT.search(sentence)
    )


def _matched_plan(sentence, user_turns, appointments, now, anchor=""):
    names = set(_PLAN_OBJECT.findall(sentence)) or set(_PLAN_OBJECT.findall(anchor))
    clock = find_clock(sentence)
    dates = {marker.target for marker in _day_markers(sentence, now)}
    booking = bool(_BOOKING.search(sentence))
    directive = _PLAN_DIRECTIVE.search(sentence)
    if None in dates or len(dates) > 1:
        return False
    if not booking and not directive:
        for item in appointments:
            at = item.get("at")
            if not isinstance(at, (float, int)) or item.get("stage") == "done":
                continue
            target = datetime.fromtimestamp(at)
            if (not any(name in str(item.get("label") or "") for name in names)
                    or target < now or dates and target.date() not in dates):
                continue
            if not clock or resolve_clock(clock, target - timedelta(minutes=1), 24) == target.timestamp():
                return True
    for turn, stamp in user_turns:
        turn = _QUOTED.sub(" ", turn)
        matched_object = names.intersection(_PLAN_OBJECT.findall(turn))
        if matched_object and _RETRACTED.search(turn) and not re.search(r"[?？]|如果|假如", turn):
            return False
        if _UNCONFIRMED.search(turn) or not dates.issubset(
            marker.target for marker in _day_markers(turn, stamp or now)
        ):
            continue
        if directive:
            if _normalize(directive.group()) in _normalize(turn):
                return True
            continue
        if not matched_object:
            continue
        other = find_clock(turn)
        if clock and (not other or any(clock.get(k) != other.get(k) for k in ("h", "m", "period"))):
            continue
        evidence = _BOOKING if booking else _CONFIRMATION
        if evidence.search(turn):
            return True
    return False


def _recent_claims(clause, *, user=False, bot_nicknames=()):
    clause = clause.strip()
    name = next((name for name in bot_nicknames if clause.startswith(name)), "")
    if name:
        clause = ("你" if user else "我") + clause[len(name):]
    for pattern, kind in ((_RECENT_DEED, "deed"), (_RECENT_SIGHT, "sight")):
        match = pattern.fullmatch(clause.strip())
        if not match or (match["actor"] != "你" if user else match["actor"] == "你"):
            continue
        if kind == "sight":
            if re.search(r"没|未|不", match["lead"]):
                continue
            detail = re.sub(r"^一?[只个位]", "", match["object"])
            yield (kind, _normalize(re.sub(r"[喵呀呢啊]+$", "", detail))), True
        else:
            tail = match["tail"]
            if re.match(r"\s*(?:了)?(?:的|后|之前|的时候|就|再|告诉|记得)", tail):
                continue
            deed = match["deed"]
            activity = {"到家": "home", "洗完澡": "bath_finished", "泡完澡": "bath_finished"}.get(deed, "off_work")
            if match["negative"] or re.search(r"刚|已经|才", clause[:match.start("deed")]) or re.match(r"\s*[了咯喽啦]", tail):
                yield (kind, activity), not bool(match["negative"])


def _dessert_claims(clause, *, user=False):
    names = _DESSERT.findall(clause)
    if not names or _DESSERT_GONE.search(clause):
        return set()
    actor = _DESSERT_ACTOR.search(clause)
    if actor:
        owner = "bot" if actor[1] == ("你" if user else "我") else "user"
    else:
        owner = ""
    claims = {(kind, name, owner if kind != "stock" else "")
              for name in names for kind, pattern in _DESSERT_FACTS.items() if pattern.search(clause)}
    if _DESSERT_IN_FRIDGE.search(clause):
        claims.update(("cold_stock", name, "") for name in names)
    if not user and (choice := _DESSERT_RESERVE_CHOICE.search(clause)):
        claims.update(("stock", name, "") for name in _DESSERT.findall(choice[0]))
    return claims


def _recent_evidence(user_turns, bot_nicknames):
    personal, desserts, withdrawn = {}, set(), set()
    for body, _ in user_turns:
        body = _QUOTED.sub(" ", body)
        for sentence in reversed(re.split(r"(?<=[。！？!?；;\n])", body)):
            if _QUESTION.search(sentence.strip()) or _IMAGINED.search(sentence):
                continue
            for clause in reversed(_CLAUSE_BREAK.split(sentence)):
                if _SPECULATION.search(clause.strip()):
                    continue
                for claim, affirmed in _recent_claims(clause, user=True, bot_nicknames=bot_nicknames):
                    personal.setdefault(claim, affirmed)
                if _DESSERT_GONE.search(clause):
                    withdrawn.update(_DESSERT.findall(clause))
                desserts.update(claim for claim in _dessert_claims(clause, user=True) if claim[1] not in withdrawn)
    desserts.update((kind, name, "") for kind, name, owner in tuple(desserts) if owner)
    return {claim for claim, affirmed in personal.items() if affirmed}, desserts


def _unconfirmed_dessert(content, evidence):
    if _FICTIONAL.search(content.strip()):
        return False
    known = {name for _, name, _ in evidence}
    for part in _fact_parts(content):
        clause = _MEAL_OFFER_CONDITION.sub("", part.strip())
        if _IMAGINED.search(clause) or _NOT_FACT.search(clause):
            continue
        if _dessert_claims(clause) - evidence:
            return True
        if _DESSERT_PRESSURE.search(clause) and any(name not in known for name in _DESSERT.findall(clause)):
            return True
    return False


def has_topic(scene, user_turns, appointments, now):
    if scene[0] == "away" or scene[1] or any(
        item.get("at", 0) > now.timestamp() and item.get("stage") != "done" for item in appointments
    ):
        return True
    for body, _ in user_turns:
        for clause in _CLAUSE_BREAK.split(_CHAT_MARKER.sub(" ", _QUOTED.sub(" ", body))):
            key = _normalize(clause)
            if key and not _SOCIAL_ONLY.fullmatch(key):
                return True
    return False


def last_wash_completed(user_turns, now):
    """Retain a user's completion as context without replaying the activity."""
    for body, stamp in sorted(user_turns, key=lambda turn: turn[1] or now, reverse=True):
        if stamp is None or not now - timedelta(hours=4) <= stamp <= now:
            continue
        for part in reversed(list(re.finditer(r"[^，,。！？!?；;\n]+", body))):
            clause = part[0].strip()
            if not clause:
                continue
            anchor = part.end() - 1
            if (_SPECULATION.search(clause)
                    or any(guard(body, anchor) for guard in (
                        rules.is_reported_clause, rules.is_conditional_clause, rules.is_dream_clause))
                    or rules.is_future_clause(body, anchor, prev_max=4)
                    or rules.is_question_clause(body, anchor)):
                continue
            if _WASH_FINISHED.match(clause):
                return True
            if _WASH_STARTED.match(clause):
                return False
    return False


def asks_closed_wash(text):
    visible = _QUOTED.sub(" ", text)
    return any(_WASH_PROGRESS_QUESTION.match(clause.strip()) for clause in _CLAUSE_BREAK.split(visible)
               if not _HYPOTHETICAL.search(clause) and not _OTHER_SOAK.search(clause))


_DEFERRED_TOPIC = re.compile(
    r"^(?:至于|关于)?(?:先聊|聊|讨论|看)?(?P<topic>[\u4e00-\u9fffA-Za-z0-9]{2,16}?)"
    r"(?:这件事|的事|的话题)?(?:先|就)?(?:等会儿|待会儿|晚点|回头|改天|下次|以后)?"
    r"(?:再说|再聊|再谈)[啦咯喵呀哦啊呢吧~～\s]*$"
)
_UNNAMED_TOPIC = re.compile(r"^(?:先|现在|晚点|等会|到时|那个|这个|这事|这件|这话题|这些|它|你|我)(?:\W|的?事|的话题)?$|(?:完|了|之后)$")


def deferred_topics(user_turns, now):
    """Use bounded user evidence, and release a topic when the user raises it again."""
    deferred, newer = [], []
    for body, stamp in sorted(user_turns, key=lambda turn: turn[1] or now, reverse=True):
        if stamp and not now - timedelta(hours=4) <= stamp <= now:
            continue
        visible = _QUOTED.sub(lambda match: " " * len(match[0]), body)
        for part in reversed(list(re.finditer(r"[^，,。！？!?；;\n]+", visible))):
            if rules.is_reported_clause(body, part.start()) or rules.is_conditional_clause(body, part.start()):
                continue
            clause = part[0].strip()
            match = _DEFERRED_TOPIC.fullmatch(clause)
            if match:
                topic = match["topic"]
                if (topic not in deferred and not _UNNAMED_TOPIC.search(topic)
                        and not any(topic.casefold() in recent for recent in newer)):
                    deferred.append(topic)
            elif not re.search(r"别|不要|不想聊|先不聊", clause):
                newer.append(clause.casefold())
            if len(deferred) == 3:
                return tuple(deferred)
    return tuple(deferred)


def mentions_deferred_topic(text, topics):
    visible = _QUOTED.sub(" ", text).casefold()
    return any(topic.casefold() in visible for topic in topics)


def affection_turns(user_turns):
    """Only direct affection from the latest two turns, never quotes or scene facts."""
    turns = []
    for body, _ in user_turns[:2]:
        body = _CHAT_MARKER.sub(" ", _QUOTED.sub(" ", body)).strip()
        key = _normalize(body)
        if len(body) <= 80 and _SOCIAL_ONLY.fullmatch(key) and _AFFECTIVE_SIGNAL.search(key):
            turns.append(body)
    return turns


_GESTURES = (
    (re.compile(r"贴贴|贴一下|贴(?:着|紧)"), re.compile(r"^(?P<gesture>贴贴|贴一下)就(?P=gesture)")),
    (re.compile(r"抱抱|抱一下|抱(?:着|紧)"), re.compile(r"^(?P<gesture>抱抱|抱一下)就(?P=gesture)")),
    (re.compile(r"亲亲|亲一下|亲一口"), re.compile(r"^(?P<gesture>亲亲|亲一下)就(?P=gesture)")),
)
# This continuation depends on the invitation that was just discarded.
_ECHO_TAIL = re.compile(r"^谁先松手谁(?:就)?输[了吧呀呗啦喵哦啊。！？!?]*$")


def trim_answered_echo(text, user, replies):
    """Skip a bare repeat of the latest affectionate exchange, not a fresh follow-up."""
    if not text or not replies or not affection_turns([(user, None)]):
        return text, set()
    def split(value):
        return split_text(value, pattern=r"[。！？!?；;\r\n]+", min_length=0,
                          smart=False, balanced=False, trim=True)

    earlier = {_normalize(sentence) for reply in replies for sentence in split(reply)}
    answered = [echo for gesture, echo in _GESTURES if gesture.search(user)
                and any(gesture.search(_QUOTED.sub(" ", reply)) for reply in replies)]
    kept, removed, removed_invitation = [], False, False
    for sentence in split(text):
        head, *rest = re.split(r"[，,]", sentence, maxsplit=1)
        tail = rest[0].strip() if rest else ""
        bare_echo = any(echo.fullmatch(head.strip().rstrip("了吧呀呗啦喵哦啊。！？!?")) for echo in answered)
        key = _normalize(sentence)
        if (bare_echo and (not tail or _ECHO_TAIL.fullmatch(tail))
                or key and key in earlier
                or removed_invitation and _ECHO_TAIL.fullmatch(sentence.strip())):
            removed = True
            removed_invitation = removed_invitation or bare_echo
            continue
        kept.append(sentence)
    return ("\n".join(kept), {"answered_echo"}) if removed else (text, set())


_IDLE_LOCATION = re.compile(
    r"(?:还|仍|继续|正|现在|这会儿|刚才|刚)(?:在|坐在|躺在|窝在|趴在|是在|从)?"
    r"(?:沙发|被窝|床上|浴室|浴缸)(?:上|里|旁|边)?(?:坐|躺|窝|趴|睡)?"
    r"|(?:沙发|被窝|床上)(?:上|里)?(?:睡醒|醒来|爬起来)"
)


def check_idle_scene(text):
    """An older exchange cannot establish where either person is right now."""
    kept, removed = [], False
    for sentence in split_text(text, pattern=r"[。！？!?；;\r\n]+", min_length=0,
                               smart=False, balanced=False, trim=True):
        clause = _QUOTED.sub(" ", sentence)
        if _IDLE_LOCATION.search(clause) and not _IMAGINED.search(clause):
            removed = True
        else:
            kept.append(sentence)
    return ("\n".join(kept) if removed else text), removed


def _item(text):
    key = _normalize(text or "")
    return "" if _ITEM_META.fullmatch(key) else key


def _bot_actor(actor, *, user):
    if actor == "你":
        return "bot" if user else "user"
    if actor == "我" or not actor:
        return "user" if user else "bot"
    return ("user" if not user else "third") if actor in {"哥哥", "姐姐"} else actor


# Split factual clauses before extracting objects. Display wrapping has separate rules.
_FACT_PAUSE = re.compile(
    r"(?<=[\u3400-\u9fff])[ \t\u3000]+(?=(?:要吃|要不要|想吃|你|我|哥哥|姐姐|咱|那就|"
    r"记得|快来|吃完|趁热|给你|给我|别|不许|等会|自己|又翻|已经|还有|冰箱|最后|一人|过来))"
)
_PORTION = re.compile(
    r"^(?:我|你)?(?:给[我你])?(?:你|我|哥哥|姐姐|他|她)?(?:的)?(?:那|这|一)份"
    r"(?:我|你)?(?:已经|也|都|早就|特地|帮[你我]|给[你我]){0,4}(?:留好|留着|留了|备好|准备好|分好)"
)
_PORTION_TAIL = re.compile(
    r"^(?:(?:哥哥|姐姐)[，, ]*)?(?:要吃就|想吃就|自己说|(?:吃完|吃了)(?:就|再|不许(?!跑[，, ]+陪)|别)|"
    r"(?:趁热|热一下|拿出来|取出来|给你留的|那份|你那份|你的那份|一人一半))"
)
_BARE_ITEM = re.compile(r"(?:最后|剩下)(?:的)?一(?:个|份|块|口)(?:是|我|被|都|给|让|也|又|偷偷){0,6}(?:解决|吃|拿|抢|分)(?:掉|完|走)?(?:了|的)")
_SPECIFIC_BOOK = re.compile(r"(?:又|刚|翻|看|读|回).{0,12}(?:那本|上次那本)(漫画|小说|书)")
_RECENT_PHONE = re.compile(r"(?:刚刚|刚才|刚)(?:又|才)?(?:翻|刷|看|玩)(?:了|过)?(?:一下|一会儿?)?手机")
_OUTSIDE_BATH = re.compile(r"^(?:(?:哥哥|姐姐|你)[，, ]*)?(?:还在(?:里头|里面|里边)|还没出来)(?:吗|嘛|呀|呢|么|啊|喵|[？?！!。~～\s])*$")
_BATH_NAG = re.compile(r"^(?:(?:哥哥|姐姐|你)[，, ]*)?(?:都)?(?:洗|泡)(?:了)?(?:这么|那么|好)久(?:了|啦|呀|啊|喵|呢|[。！!？?~～\s])*$")


def _fact_parts(text):
    # "冰箱里有 汉堡" is still one claim. After the object, whitespace
    # can introduce a second thought even when its first word is unfamiliar.
    parts = []
    for part in _CLAUSE_BREAK.split(_FACT_PAUSE.sub("，", text)):
        left, *tail = re.split(r"[ \t\u3000]+", part.strip(), maxsplit=1)
        if tail and _INVENTORY_HEAD.search(left):
            parts.extend((left, tail[0]))
        else:
            parts.append(part)
    return parts


def _portion_supported(name, turns):
    # Only a user-confirmed reservation by the assistant supports "your portion".
    for body, _ in turns:
        for clause in reversed(_fact_parts(_QUOTED.sub(" ", body))):
            if name not in clause or _QUESTION.search(clause) or _IMAGINED.search(clause):
                continue
            if _DESSERT_GONE.search(clause) or re.search(r"没(?:有)?(?:给我)?留|别留|不用留|取消", clause):
                return False
            if re.search(r"如果|要是|假如|想要|打算|准备给|记得|等会|明天|听说|他说|她说|帮我留一下", clause):
                continue
            if re.search(r"(?<![给替帮让请])你(?:已经|也|都|早就|特地|帮我|给我){0,4}(?:留好了?|留了|留着|备好了)", clause):
                return True
    return False


def _premises(clause, *, user=False):
    """Yield bounded factual claims as (kind, actor, action/place, object, polarity)."""
    clause = clause.strip()
    if not clause or _NOT_FACT.search(clause):
        return
    for pattern in (_INVENTORY_TAIL, _INVENTORY_HEAD, _STOCK_HEAD):
        m = pattern.search(clause)
        if not m:
            continue
        item = _item(m["item"])
        place = m.groupdict().get("place") or ""
        negative = bool(re.fullmatch(_GONE, m["verb"]) or re.search(r"(?:并非|不是|并没有)\s*$", clause[:m.start()]))
        if item and (place or pattern is _STOCK_HEAD and m["amount"]
                     or negative and (user or pattern is _INVENTORY_TAIL)):
            yield "stock", "", place, item, not negative
            break

    m = _PREP.fullmatch(clause)
    if m and re.search(r"^.{0,6}(?:刚|已经|早就)|[了咯啦吗么哦喔]$", clause):
        item = _item(m["item"] or m["item_first"])
        action = m["action"] or m["action_last"]
        action = action[0] if action != "准备好" else "备"
        if item:
            yield "prep", _bot_actor(m["actor"] or m["suffix_actor"], user=user), action, item, not m["negative"]

    m = _FINISH.fullmatch(clause)
    if m:
        if m["verb"]:
            detail = _item(m["verb"] + (m["object"] or ""))
        else:
            detail = _item(m["activity"])
        if detail and not re.search(r"(?:不了|就|只要|能不能|要不要|可以|打算|想等|想去|什么时候|怎么|没|不必)", detail):
            yield "finish", _bot_actor(m["actor"], user=user), "completed", detail, not m["negative"]


def _verified_claim(claim, evidence, now):
    kind, actor, action, item, positive = claim
    for other, stamp in evidence:
        if stamp and stamp.date() != now.date() and kind == "finish":
            continue
        other_kind, other_actor, other_action, other_item, affirmed = other
        if other_actor != actor or item != other_item:
            continue
        if kind == other_kind and (action == other_action or kind == "stock" and (not action or not other_action)):
            return positive == affirmed and (not positive or kind != "stock" or not action or action == other_action)
    return False


def _presence_evidence(scene, user_turns):
    for body, _ in user_turns:
        correction = rules.away_correction(body)
        body = _QUOTED.sub(lambda match: " " * len(match[0]), body)
        if correction:
            body = body[correction.end():]
        for clause in reversed(_CLAUSE_BREAK.split(body)):
            clause = clause.strip()
            if not clause or _NOT_FACT.search(clause) or _SPECULATION.search(clause):
                continue
            if _AWAY_NEGATIVE.search(clause) or re.search(r"不是(?:一直|都)?在一起[吗么]", clause):
                return False
            if (_AWAY_POSITIVE.search(clause) or _TRIP_TARGET.search(clause) and clause.startswith(("我", "正在", "出发"))) and not _QUESTION.search(body.strip()):
                return True
        if correction:
            return False
    return scene[0] == "away" or scene[3] == "returning" and scene[2] == "self"


def _assumes_away(content):
    for clause in _CLAUSE_BREAK.split(content):
        clause = clause.strip()
        if _RETURN_QUERY.fullmatch(clause):
            return True
        match = _USER_OUTSIDE.search(clause)
        if not match:
            continue
        if _AWAY_TAIL.match(clause):
            return True
        if _NOT_FACT.search(clause) or re.search(r"从外面.{0,4}回|以前|每次|下次|的时候", clause):
            continue
        subject = _OUTSIDE_SUBJECT.search(clause[:match.start()])
        if not subject or not subject.group().startswith(("我", "他", "她")):
            return True
    return False


def _trip_target_matches(content, user_turns):
    targets = set(_DESTINATION.findall(content)) - {"家"}
    if not targets:
        return True
    for body, _ in user_turns:
        body = _QUOTED.sub(" ", body)
        if _QUESTION.search(body.strip()) or _IMAGINED.search(body):
            continue
        for clause in reversed(_CLAUSE_BREAK.split(body)):
            clause = clause.strip()
            if not clause or _NOT_FACT.search(clause) or _SPECULATION.search(clause):
                continue
            if re.search(r"(?:不去|改去|换去|取消行程|已经到了|已经到|我到了)", clause):
                return False
            trip = set(_TRIP_TARGET.findall(clause))
            if trip and not clause.startswith(("你", "他", "她")):
                return targets.issubset(trip)
    return False


def _dependent_on(content, rejected):
    return bool(
        "away" in rejected and (_AWAY_TAIL.match(content) or re.fullmatch(
            r"(?:我|人家)?(?:一个人.{0,6}待不住|呆毛都塌下来了)[了啦喵呀啊~～。！!]*", content
        )) or
        "stock" in rejected and _SUPPLY_TAIL.match(content) or
        "finish" in rejected and _WORK_TAIL.match(content)
    )


_WASH_FACE_START = re.compile(r"(?:我)?(?:正在|在|刚开始)洗脸|(?:我)?(?:去|开始)洗脸[了啦咯喵]+")
_WASH_FACE_END = re.compile(r"洗完脸|脸(?:已经|刚刚|刚)?洗好|(?:没在|没有在|不是在)洗脸")
_FOOD = r"晚饭|午饭|早饭|早餐|晚餐|午餐|炒饭|饭菜|饭|布丁|蛋糕|饺子|面条|甜点|冰淇淋|汉堡|菜"
_FOOD_STATE = re.compile(
    rf"(?P<food>{_FOOD})(?:已经|早就|刚刚|已经都|都|刚|还没|没有|没|还未|还|放|搁|摆|端|快|要|会|得){{0,5}}"
    r"(?P<phase>放凉|凉|冷|热着|上桌|摆好|端好|备好|做好|准备好|煮好|炒好|吃完)(?:透)?(?:了|啦|咯|喵|啊|吗|没有|呢|吧|呀|$)"
)
_FOOD_READY = re.compile(rf"(?P<phase>炒好|煮好|做好|摆好|端好|准备好)(?:了)?(?P<food>{_FOOD})"
                         r"[了咯啦呀哦喵]*$")
_HEATING = re.compile(r"(?P<object>开水|热水|水|锅)(?:已经|早就|刚刚|刚|都|也|还没|没有|没|还未|还|在){0,4}(?P<phase>烧上|烧开|烧好|烧着|煮上|架上)(?:了|啦|咯|喵|啊|吗|没有|吧|呢|$)")
_SCENE_TAIL = re.compile(
    r"^(?:(?:不然|否则|那就)\s*)?(?:(?:快来|赶紧|记得|你来|哥哥来)(?:把|趁|吃|喝|端|关火|进来)"
    r"|趁热|再热一下|去关火|快进厨房|(?:我)?先(?:给你|帮你)?(?:盛饭|端菜)"
    r"|(?:你人)?站好|低点头|别乱动)"
)
_OLD_SCENE = re.compile(r"以后|下回|刚才.{0,5}(?:说|聊|提)|之前.{0,5}(?:说|聊|提)|以前|每次|平时|(?:要|等).{0,12}的?时候")
_NAMED_MEAL = re.compile(r"(?P<breakfast>早[饭餐])|(?P<lunch>[午中][饭餐])|(?P<dinner>晚[饭餐])")
_MEAL_DISH = r"蛋炒饭|炒饭|米饭|饭菜|饺子|面条|汤面|泡面|面(?![包粉前子条对试临])|汉堡|三明治"
_MEAL_TOPIC_QUERY = re.compile(r"(?:想|要|打算)?吃(?:什么|点什么|啥)")
_MEAL_RETRACT = re.compile(r"(?:取消这顿|不用.{0,6}(?:做|弄|炒|煮)|不吃(?:饭|[早午晚][饭餐])?了|换成外卖)")
_MEAL_DONE = re.compile(
    rf"^(?:我|我们|咱俩)?(?:刚刚|刚|已经|都|总算)?(?:一起|一块)?(?:这顿|(?:[早午中晚][饭餐]|{_MEAL_DISH}))?"
    rf"(?:吃完(?:了)?(?:饭|{_MEAL_DISH})?|吃了|吃过了|吃好了|吃饱了)[了呀呢喵欸啊咯啦哦!]*$"
)
_MEAL_RESUMED = re.compile(
    rf"^(?:我|我们)?(?:现在|刚刚|刚|还|已经)?"
    rf"(?:(?:正在吃|在吃|开始吃|开吃|吃上)(?:{_MEAL_DISH}|[早午晚][饭餐]|饭)?|(?:没|没有)吃完(?:{_MEAL_DISH}|饭)?)"
    r"[了呀呢喵欸啊咯啦哦]*$"
)
_KITCHEN_ENTRY = re.compile(r"进(?:不进|来|厨房)|要不要过来|到底过不过来")
_MISSED_MEAL_OFFER = re.compile(
    r"(?:你|哥哥|姐姐)?(?:要是|如果|假如|要不然|要不)?(?:还|都)?没(?:有)?吃(?:早饭|午饭|晚饭|饭)?"
    r"(?!完|过这|过那|过这种|过这个)(?:的话|[，,。！？!?\s]|我给|我帮|就|$)"
)
_MEAL_PROGRESS_QUESTION = re.compile(
    rf"^(?:(?:你|哥哥|姐姐)[～~…\s]*)?"
    rf"(?:(?:午饭|晚饭|早饭|早餐|午餐|晚餐|{_MEAL_DISH}|饭)?"
    r"(?:吃完(?:了)?(?:没(?:有)?|吗|么)[呀呢啊喵]*|还没吃完(?:吗|么|呢|吧)[呀啊喵]*)"
    r"|(?:吃了没|吃没吃)(?:饭)?[呀呢啊喵]*)(?:[？?。！!]|$)"
)


def _meal_name(at):
    return "breakfast" if at.hour < 11 else "lunch" if at.hour < 17 else "dinner"


def _meal_dish(clause):
    match = re.search(_MEAL_DISH, clause)
    if not match:
        return ""
    name = match[0]
    return {"面条": "面", "蛋炒饭": "炒饭"}.get(name, name)


@dataclass(frozen=True)
class MealContext:
    name: str = ""
    phase: str = ""
    dish: str = ""

    def applies(self, clause, now):
        named = _NAMED_MEAL.search(clause)
        if named:
            return not self.name or named.lastgroup == self.name
        dish = _meal_dish(clause) if _MEAL_PROGRESS_QUESTION.match(clause) else ""
        if dish and self.dish:
            return dish == self.dish
        return not self.name or self.name == _meal_name(now)


def meal_context(user_turns, now):
    """Read confirmed meal progress from bounded current-session user history."""
    observations = [(body, at) for body, at in user_turns
                    if at and at.date() == now.date() and timedelta(0) <= now - at <= timedelta(hours=4)]
    current = MealContext()
    topic_at = None
    topic_name = topic_dish = ""
    for body, at in reversed(observations):
        for clause, literal in _scene_clauses(body, allow_questions=True):
            if not literal:
                continue
            named = _NAMED_MEAL.search(clause)
            name = named.lastgroup if named else _meal_name(at)
            item = _meal_dish(clause)
            if _MEAL_RETRACT.search(clause):
                if current.phase != "finished" and (not named or current.name == name):
                    current = MealContext()
                topic_at = None
                continue
            if _MEAL_DONE.fullmatch(clause):
                recent_topic = topic_at and at - topic_at <= timedelta(hours=2) and topic_name == name
                current = MealContext(name, "finished", dish=item or (topic_dish if recent_topic else "") or
                                      (current.dish if current.name == name else ""))
                continue
            if _MEAL_RESUMED.fullmatch(clause):
                same = current.name == name and current.phase != "finished"
                current = MealContext(name, "eating", item or (current.dish if same else ""))
                topic_at, topic_name, topic_dish = at, name, current.dish
                continue
            if (_MEAL.search(clause) or _MEAL_TOPIC_QUERY.search(clause)
                    or item and re.search(r"吃|煮|炒|做", clause)):
                if name != topic_name:
                    topic_dish = ""
                topic_at, topic_name = at, name
                topic_dish = item or topic_dish
    return current


def _scene_clauses(body, *, allow_questions=False):
    visible = _QUOTED.sub(lambda m: " " * len(m[0]), body)
    for pos in re.finditer(r"[^，,。！？!?；;\r\n、]+", visible):
        clause = pos[0].strip()
        if not clause:
            continue
        i = pos.start() + len(pos[0]) - len(pos[0].lstrip())
        literal = not (_NOT_FACT.search(clause) or _OLD_SCENE.search(clause)
                       or any(guard(visible, i) for guard in (
                           rules.is_reported_clause, rules.is_conditional_clause, rules.is_dream_clause,
                           rules.is_far_past_clause, rules.is_future_clause, rules.is_third_person_clause)))
        question = rules.is_question_clause(visible, i, kw_len=len(clause))
        if question:
            literal = literal and allow_questions and bool(_MEAL_TOPIC_QUERY.search(clause))
        yield clause, literal


def _fact_key(match):
    values = match.groupdict()
    item = values.get("food") or values["object"]
    phase = values["phase"]
    if item in {"菜", "饭菜", "晚饭", "午饭", "早饭", "早餐", "晚餐", "午餐"}:
        item = "饭"
    if item in {"水", "开水", "热水"}:
        item = "水"
    phase = {"放凉": "cool", "凉": "cool", "冷": "cool", "上桌": "ready", "摆好": "ready", "端好": "ready",
             "备好": "ready", "做好": "ready", "准备好": "ready", "煮好": "ready", "炒好": "ready", "热着": "warm",
             "烧上": "heating", "烧着": "heating", "煮上": "heating", "架上": "heating",
             "烧开": "heated", "烧好": "heated", "吃完": "finished"}[phase]
    return item, phase


def _confirmed_scene_fact(clause, hit, facts):
    item, phase = _fact_key(hit)
    affirmed = not re.search(r"没|不是|还未", clause[:hit.start()] + hit[0])
    return facts.get(item) == (phase, affirmed) or (
        phase == "ready" and affirmed and facts.get(item) == ("cool", True))


_OBSERVED_DETAILS = re.compile(
    r"(?P<dryer>吹风机(?:还|正|已经|没|没有){0,2}(?:在吹|开着|关了|没开))"
    r"|(?P<rear_hair>后脑勺(?:这[块片]|那[块片]|还有点|还|仍|有点|最|特别|没|不){0,3}(?:湿|潮))"
    r"|(?P<wet_hair>(?:头发|发梢)(?:还有点|还|仍|有点|特别|没|不){0,3}(?:湿|潮))"
    r"|(?P<bath_sound>水声(?:还|好像|已经|刚|没){0,3}(?:停了|没了|响着|还在|小了))"
    r"|(?P<drank>水(?:也|已经|都|刚|还没){0,3}喝(?:完)?了|(?:已经|刚|还没|刚刚)喝(?:了|完)水)"
    r"|(?P<dried>头发(?:也|已经|都|刚|还没){0,3}(?:擦(?:干)?了|吹干了)|(?:已|已经|刚|还没)擦(?:干了?|了)头发)"
    r"|(?P<phone>(?:还在|正在|在|继续)(?:看|刷|玩)手机)"
)
_SLEEP_PHONE_ASSUMPTION = re.compile(r"(?:别|不要)(?:再|又)?(?:硬撑着|接着|继续)?(?:看|刷|玩)手机")
_SLEEP_OLD_BATH = re.compile(r"头发(?:要是|如果)?(?:还|没|不)?(?:潮|湿|干)|(?:擦|吹)干(?:头发)?|水声|吹风机")
_DETAILS_REVERSED = {"dryer": ("没开", "关了"), "bath_sound": ("还在", "响着"),
                     "dried": ("还没",), "drank": ("还没",)}


def _observations(clause):
    for hit in _OBSERVED_DETAILS.finditer(clause):
        kind = hit.lastgroup
        value = hit[0]
        # Report the current polarity so later corrections can invalidate older facts.
        negated = re.search(r"没|不是", clause[:hit.start()])
        if kind != "bath_sound":
            negated = negated or re.search(r"没|不", value)
        yield kind, not (negated or any(word in value for word in _DETAILS_REVERSED.get(kind, ())))


@dataclass(frozen=True)
class SceneFacts:
    face_wash: bool | None
    objects: tuple
    details: tuple = ()

    def hints(self):
        if self.face_wash is not None:
            yield "用户正在洗脸，尚未确认洗完。" if self.face_wash else "用户已结束洗脸或确认没在洗脸。"
        labels = {"cool": "已放凉", "ready": "已备好", "warm": "还热着", "heating": "正在烧", "heated": "已烧好", "finished": "已吃完"}
        for item, (phase, affirmed) in self.objects:
            yield f"用户确认{item}{labels[phase] if affirmed else '尚未' + labels[phase].removeprefix('已')}；位置和经手人须另外确认。"


def scene_facts(user_turns, now):
    facts = {}
    details = {}
    face = None
    for body, at in user_turns:
        if at is not None and not timedelta(0) <= now - at <= timedelta(minutes=30):
            continue
        for clause, literal in reversed(tuple(_scene_clauses(body))):
            if not literal:
                continue
            if face is None and not clause.startswith(("你", "他", "她")):
                if _WASH_FACE_END.search(clause):
                    face = False
                elif _WASH_FACE_START.fullmatch(clause):
                    face = True
            for kind, affirmative in _observations(clause):
                details.setdefault(kind, affirmative)
                if kind == "dried" and affirmative and re.search(r"(?:擦|吹)干", clause):
                    details.setdefault("wet_hair", False)
                    details.setdefault("rear_hair", False)
            for pattern in (_FOOD_STATE, _FOOD_READY, _HEATING):
                for match in pattern.finditer(clause):
                    item, phase = _fact_key(match)
                    negative = re.search(r"没|不是|还未", clause[:match.start()] + match[0])
                    facts.setdefault(item, (phase, not bool(negative)))
    return SceneFacts(face, tuple(facts.items()), tuple(details.items()))


def check_scene_facts(text, scene, user_turns, *, meal=None, facts=None, now=None, sleep_reminder=False):
    """Check concrete current premises at clause boundaries, keeping independent wording."""
    now = now or datetime.now()
    turns = tuple(user_turns)
    facts = facts or scene_facts(turns, now)
    meal = meal or MealContext()
    face = facts.face_wash
    objects = dict(facts.objects)
    details = dict(facts.details)
    recent_bath = scene[1] == "shower" or sleep_reminder and last_wash_completed(
        ((body, stamp) for body, stamp in turns if stamp and timedelta(0) <= now - stamp <= timedelta(minutes=30)), now,
    )
    desserts = _recent_evidence(((body, stamp) for body, stamp in turns
                                 if stamp and timedelta(0) <= now - stamp <= timedelta(minutes=30)), ())[1] if sleep_reminder else ()
    kept, reasons = [], set()
    rejected = False
    for sentence in _review_sentences(text):
        pieces = []
        visible = _QUOTED.sub(lambda m: " " * len(m[0]), sentence)
        safe = _FICTIONAL.search(visible.strip())
        if (meal.phase == "finished" and not safe and _MISSED_MEAL_OFFER.search(visible)
                and meal.applies(visible, now) and re.search(r"我(?:来|给|去|帮)|给你|一起吃|要不要|吃点", visible)
                and not re.search(r"明天|昨天|下次|他没吃|她没吃|我没吃|我还没吃", visible)):
            reasons.add("closed_meal_followup")
            rejected = True
            continue
        missing_heat = (not (safe or _IMAGINED.search(visible))
                        and any(not _confirmed_scene_fact(visible, hit, objects) for hit in _HEATING.finditer(visible)))
        for match in re.finditer(r"[^，,、]+", sentence):
            piece = match[0].strip()
            clause = visible[match.start():match.end()].strip()
            if not piece:
                continue
            reason = None
            safe = safe or _IMAGINED.search(clause)
            if (sleep_reminder and not _FICTIONAL.search(visible.strip()) and not _OLD_SCENE.search(clause)
                    and (not recent_bath and _SLEEP_OLD_BATH.search(clause) and not details.get("wet_hair")
                         or _SLEEP_PHONE_ASSUMPTION.search(clause) and not details.get("phone")
                         or _unconfirmed_dessert(clause, desserts))):
                reason = "unconfirmed_scene_detail"
            elif not safe and not (_NOT_FACT.search(clause) or _OLD_SCENE.search(clause)):
                if meal.phase == "finished" and _MEAL_PROGRESS_QUESTION.match(clause) and meal.applies(clause, now):
                    reason = "closed_meal_followup"
                elif (asks_closed_wash(clause) or re.match(r"(?:你|哥哥|姐姐)?\s*(?:洗完脸|脸洗完)(?:了)?(?:没|吗|么)", clause)
                        ) and not face and not (scene[1] == "shower" and scene[2] in ("self", "together")):
                    reason = "unconfirmed_wash_progress"
                elif not _QUESTION.search(clause) and any(
                    details.get(kind) != affirmative for kind, affirmative in _observations(clause)
                    if kind != "phone" or sleep_reminder
                ):
                    reason = "unconfirmed_scene_detail"
                elif any(not _confirmed_scene_fact(clause, hit, objects)
                         for pattern in (_FOOD_STATE, _FOOD_READY, _HEATING) for hit in pattern.finditer(clause)):
                    reason = "unconfirmed_scene_detail"
                elif missing_heat and _KITCHEN_ENTRY.search(clause):
                    reason = "unsupported_followup"
                elif rejected and _SCENE_TAIL.match(clause):
                    reason = "unsupported_followup"
            if reason:
                rejected = True
                reasons.add(reason)
            else:
                pieces.append(piece)
        if not pieces:
            continue
        if len(pieces) == len([part for part in re.split(r"[，,、]", sentence) if part.strip()]):
            kept.append(sentence)
        elif len(pieces) > 1 or not re.fullmatch(r"哥哥|姐姐|宝贝|宝宝|你呀", pieces[0]):
            kept.append("，".join(pieces))
    return ("\n".join(kept), reasons) if reasons else (text, set())


def polish_reply(text, scene, user_turns=(), appointments=(), *, now=None, bot_nicknames=()):
    """Filter clear contradictions and repeated actions before QQ segmentation."""
    now = now or datetime.now()
    sentences = split_text(text, pattern=r"[。！？!?；;\r\n]+", min_length=0,
                           balanced=False, max_segments=len(text) + 1, trim=False)
    visible = [_QUOTED.sub(" ", sentence) for sentence in sentences]
    current = [content for content in visible
               if not _HYPOTHETICAL.search(content) and not _OTHER_SOAK.search(content)]
    bath = any(_BATH_CONTEXT.search(content) for content in current)
    implicit_bath = (any(_LONG_SOAK.search(content) for content in current) and
                     any(_IN_THERE.search(content) or _COOL_WATER.search(content) for content in current))
    kept, seen, reasons = [], [], set()
    user_turns = tuple(user_turns)
    personal, desserts = _recent_evidence(user_turns, bot_nicknames)
    evidence = [
        (claim, stamp) for body, stamp in user_turns
        for part in reversed(re.split(r"(?<=[。！？!?；;\n])", _QUOTED.sub(" ", body)))
        if not _QUESTION.search(part.strip()) and not _IMAGINED.search(part)
        for clause in reversed(_fact_parts(part)) if not _SPECULATION.search(clause.strip())
        for claim in _premises(clause, user=True)
    ]
    away = _presence_evidence(scene, user_turns)
    plan_rejected, plan_anchor = False, ""
    rejected = set()
    food_anchor = ""
    wash_parts = [
        part.strip() for content in current
        for part in re.split(r"[，,\s]+", content) if part.strip()
    ]
    implied_wait = any(_OUTSIDE_BATH.fullmatch(part) for part in wash_parts) and any(
        _BATH_NAG.fullmatch(part) for part in wash_parts
    )
    shower = scene[1] == "shower" and scene[2] != "her"
    separate = scene[0] != "together" and scene[2] != "together" and any(
        re.search(r"我自己洗|我一个人洗|你在外面等|我进去洗|等我出来", _QUOTED.sub("", body))
        and not _IMAGINED.search(body) and not _QUESTION.search(body)
        for body, _ in user_turns
    )
    for sentence, content in zip(sentences, visible):
        if plan_rejected and _PLAN_TAIL.search(content.strip()):
            reasons.add("unsupported_plan")
            continue
        if _concrete_plan(content):
            plan_rejected = not _matched_plan(content, user_turns, appointments, now, plan_anchor)
            if plan_rejected:
                reasons.add("unsupported_plan")
                continue
            if _PLAN_OBJECT.search(content):
                plan_anchor = content
        line = content.strip()
        if not (_FICTIONAL.search(line) or _IMAGINED.search(line) or _HYPOTHETICAL.search(line)):
            if not separate and any(
                (implied_wait or shower) and _BATH_NAG.fullmatch(part)
                or (implied_wait or shower and "together" in scene[:3]) and _OUTSIDE_BATH.fullmatch(part)
                for part in re.split(r"[，,\s]+", line)
            ):
                reasons.add("unconfirmed_bath")
                continue
            if re.search(r"(?:嘴巴|嘴角|嘴唇|脸上)(?:还|都|上|是|有点|沾着|油光){0,4}油油的", line) and not any(
                re.search(r"(?:嘴巴|嘴角|嘴唇|脸上).{0,5}(?:油油|有油|好油|都是油)", _QUOTED.sub("", body))
                and not re.search(r"没有|没了|干净|擦了|你|他|她|如果|吗", body)
                for body, _ in user_turns
            ):
                reasons.add("unconfirmed_scene_detail")
                continue
            if _RECENT_PHONE.search(line) and not any(
                re.search(r"你.{0,6}(?:翻|刷|看|玩).{0,6}手机", body)
                and not re.search(r"没|别|不|如果|要是|[?？]|吗", body)
                for body, at in user_turns if at and timedelta(0) <= now-at <= timedelta(minutes=30)
            ):
                reasons.add("unconfirmed_experience")
                continue
            if (book := _SPECIFIC_BOOK.search(line)) and not any(
                (book[1] in _QUOTED.sub("", body)
                 or book[1] == "书" and re.search("小说|漫画", _QUOTED.sub("", body)))
                and not re.search(r"没|如果|假如|不记得", body)
                for body, _ in user_turns
            ):
                reasons.add("unconfirmed_experience")
                continue
            if _BARE_ITEM.search(line) and not any(
                re.search(r"你.{0,10}(?:解决|吃完|吃掉)了.{0,4}最后一", _QUOTED.sub("", body))
                and not (_QUESTION.search(body) or _IMAGINED.search(body))
                for body, _ in user_turns
            ):
                reasons.add("orphan_followup")
                rejected.add("stock")
                continue
            if "stock" in rejected and _PORTION_TAIL.search(line):
                reasons.add("unsupported_followup")
                continue
            anchor = food_anchor
            food_anchor = ""
            reserved = False
            for part in _fact_parts(line):
                clause = part.strip()
                if found := re.search(_FOOD, clause):
                    anchor = food_anchor = found[0]
                if _PORTION.match(clause) and not _QUESTION.search(clause) and (
                    not anchor or not _portion_supported(anchor, user_turns)
                ):
                    reserved = True
                    break
            if reserved:
                reasons.add("unconfirmed_dessert" if _DESSERT.search(anchor) else "unconfirmed_inventory")
                rejected.add("stock")
                # A preceding "I'll fetch it" relied on the same unsupported stock.
                if anchor and kept and re.fullmatch(
                    r"(?:我|[\u3400-\u9fff]{1,4})?(?:这就|去|来|去给你)拿(?:一下)?"
                    + re.escape(anchor) + r"[啦喵哦了。！!~～]*", kept[-1].strip()
                ):
                    kept.pop()
                    seen.pop()
                continue
        bath_exit = _BATH_EXIT.search(content)
        if (scene[1] != "shower" or scene[2] == "her") and content in current and (
            bath and (bath_exit or _BATH_NOW.search(content))
            or implicit_bath and (_LONG_SOAK.search(content) or _IN_THERE.search(content)
                                  or _COOL_WATER.search(content))
        ):
            reasons.add("unconfirmed_bath")
            continue
        claims = [] if _FICTIONAL.search(content.strip()) else [
            clause for clause in _CLAUSE_BREAK.split(content)
            if not _QUESTION.search(clause) and not _IMAGINED.search(clause)
        ]
        missing = [] if _FICTIONAL.search(content.strip()) else [
            claim for clause in _fact_parts(content) for claim in _premises(clause)
            if not _verified_claim(claim, evidence, now)
            and not (claim[0] in {"stock", "prep"} and _DESSERT.search(claim[3]))
        ]
        if (not _FICTIONAL.search(content.strip()) and _assumes_away(content)
                and (not away or not _trip_target_matches(content, user_turns))):
            rejected.add("away")
            reasons.add("unconfirmed_presence")
            continue
        if missing:
            for kind, *_ in missing:
                rejected.add("finish" if kind == "finish" else "stock")
                reasons.add("unconfirmed_experience" if kind == "finish" else "unconfirmed_inventory")
            continue
        if _dependent_on(content.strip(), rejected):
            reasons.add("unsupported_followup")
            continue
        if any(claim not in personal for clause in claims
               for claim, affirmed in _recent_claims(clause, bot_nicknames=bot_nicknames) if affirmed):
            reasons.add("unconfirmed_experience")
            continue
        if _unconfirmed_dessert(content, desserts):
            reasons.add("unconfirmed_dessert")
            rejected.add("stock")
            continue
        key = _normalize(sentence)
        arrival = _ARRIVAL_PROMPT.search(content)
        action = "bath_exit" if bath and bath_exit else "arrival_check" if arrival else ""
        details = _BATH_DETAIL.findall(content) if action == "bath_exit" else []
        if action == "arrival_check":
            details = _DESTINATION.findall(content)
            # A destination or a separate substantive clause can add information.
            tail = re.split(r"[，,]", content[arrival.end():], maxsplit=1)
            if len(tail) == 2 and len(_normalize(tail[1])) >= 5 and not _ARRIVAL_PROMPT.search(tail[1]):
                details.append(_normalize(tail[1]))
        details = set(details)
        if key and any(
            _near_duplicate(key, old_key) or
            action and action == old_action and not details.difference(old_details)
            for old_key, old_action, old_details in seen
        ):
            reasons.add("same_reply")
            continue
        seen.append((key, action, details))
        kept.append(sentence)
    return ("\n".join(kept) if reasons else text), reasons


def topics(text, *, from_user=False):
    found = [name for name, pattern in _TOPICS.items() if pattern.search(text)]
    for clause in re.split(r"[。！？!?\n；;]+", _QUOTED.sub(" ", text)):
        if from_user and re.search(r"不想|不吃|不要|算了|取消|没买|没有|如果|假如|假装", clause):
            continue
        if (_DESSERT_STATE.search(clause) or _DESSERT_PRESSURE.search(clause)
                or from_user and _DESSERT_INVITE.search(clause)):
            found.extend("dessert:" + name for name in _DESSERT.findall(clause))
    return sorted(set(found))


_REPLY_DURATION = r"(?:[一二两三四五六七八九十几\d]+(?:个)?(?:多|半)?(?:小时|钟头|分钟|天)|一上午|一下午|一整天|一晚上|大?半天|(?:这|那)么久)"
_ADDED_PRESSURE = re.compile(rf"怎么|一直|根本|都|又|到现在|{_REPLY_DURATION}")
_SOCIAL_SILENCE = re.compile(
    rf"(?:{_REPLY_DURATION}|吃完饭后|饭后|醒来后|刚才起|到现在)"
    r"(?:了|呢|也|还|就|都|一直|一点|仍然|对方|哥哥|你){0,6}"
    r"(?:没(?:有)?(?:声音?|动静|消息|吭声|说话|回音|回话|听(?:见|到)(?:你|哥哥|姐姐)(?:说话|开口|回话))|不吭声)"
    r"|怎么(?:都|一直|又|还)?没(?:有)?(?:吭声|回话|说话|动静)|洗完(?:了|后)?(?:也|就)?没吭声"
    r"|怎么(?:都|一直|又)?(?:一声不吭|不吭声|不说话)|一直(?:都)?(?:一声不吭|不吭声)"
    r"|一直(?:都)?等不到(?:你|哥哥|姐姐)(?:说话|开口|回话|回复|消息)"
)
_SOCIAL_DISAPPEARANCE = re.compile(
    r"^(?:结果|怎么|然后)?(?:你|哥哥|姐姐|人)(?:却|就|又|都|突然){0,3}"
    r"(?:没影(?:子)?了|不见人(?:影)?了|人不见了|消失了)"
    r"|^(?:(?:你|哥哥|姐姐))?(?:刚才还|刚刚还|上一秒还|聊着聊着|亲完|抱完).{0,16}"
    r"(?:就|又)(?:人)?(?:不见人?(?:影)?了|没影(?:子)?了|消失了)"
)
_ABSENCE_BLAME = re.compile(
    rf"(?:(?:都|已经)?(?:过了|等了){_REPLY_DURATION}(?:了)?\s*(?:你|哥哥|姐姐)?才(?:出现|回来|理我|回话))"
    r"|(?:哥哥|姐姐|你|您)?(?:是)?不是忘了(?:还有我|这(?:儿|里)还(?:坐)?着(?:个)?人)"
    r"|(?:还是|又)忘了(?:还有我|这(?:儿|里)还(?:坐)?着(?:个)?人)"
)
_PRESSURE_CONSEQUENCE = re.compile(
    r"^(?:(?:我|自己|这边)\s*)?(?:这(?:一)?觉|昨晚|一(?:整)?晚)(?:都|就|还|也)?(?:没睡好|睡得稀碎|睡不着)"
)
_SILENCE_DEVICE = re.compile(r"耳机|喇叭|音响|扬声器|麦克风|直播|视频|音频|语音|设备|游戏|电视|静音|手机外放")
_WAIT_GUILT = re.compile(
    r"等(?:着?你)?(?:回(?:复|话|消息))?等?得.{0,12}(?:呆毛.{0,4}蔫|委屈|生气|难过|快哭|快疯|心凉)|等得.{0,7}蔫"
    r"|(?:我|这边)?(?:都|已经|也)?快?等(?:你|得|到)?(?:快|都)?睡着|等了半天.{0,6}(?:就|只)(?:换来|等到)"
    r"|等你等了.{0,8}(?:好久|很久|半天)"
)
_CALL_FOR_REPLY = re.compile(r"(?:倒是|好歹)(?:也|先|就|来|跟我|给我){0,2}(?:说(?:句|句话|一声)|回(?:我|句话|一句|一声|话)|给(?:我|个)反应|吭(?:个|一)?声)")
_PRESSURE_LEAD = re.compile(
    r"^(?:哥哥|姐姐|你|您|哥|姐|宝贝|宝宝)[～~…\s]*$"
    r"|^(?:(?:哥哥|姐姐)[～~…\s]*)?(?:你)?人(?:都)?去哪(?:儿|里)?了"
    r"|^(?:都|已经|又|现在)?(?:快|要)?(?:早上|中午|下午|晚上|半夜|凌晨)[了啦吧呢]*$"
    r"|^(?:之前)?(?:都)?说好[^，,]{2,14}的$"
    r"|^(?:你|哥哥|姐姐)?是(?:还|正在|又)*在?忙$"
)
_OPENING = re.compile(
    r"^(?P<greeting>(?:(?:哥哥|姐姐|哥|姐|宝贝|宝宝)[，, \t]*)?"
    r"(?:早上好|晚上好|午安|早安|早[啊呀喵]?|嗨[呀喵]?))[，, \t]+"
    r"|^(?P<question>[^，,。！？?！\n]{0,12}(?:在忙|有空|醒了)(?:吗|嘛|么|没))(?=[，, \t])"
)
_IDLE_CAUSE = re.compile(
    r"(?P<overslept>睡过头)"
    r"|手机(?:好像|是不是|可能|大概|也|就|已经){0,3}(?:(?P<phone_power>没电|关机)|(?P<phone_signal>没信号))"
)
_OUTDOOR = r"(?:今天|今早|刚才|刚|外面|外头|外边|好像|已经|正在|又|在).{0,5}"
_IDLE_WEATHER = re.compile(
    r"(?P<wind>风(?:好像|似乎|感觉|有点儿?|有些|挺|很|蛮|真|可|特别|又|太|也|还){0,4}(?:大(?!不大)|猛|刮起来))"
    rf"|{_OUTDOOR}(?:(?P<rain>下[大小]?雨)|(?P<snow>下雪)|(?P<thunder>打雷))"
)
_PAST_MENTION = re.compile(
    r"(?:之前|前面|上次|先前|早上|中午|下午|昨晚|昨天)(?:你|哥哥|姐姐)?(?:提到|说过?)"
    r"|(?:你|哥哥|姐姐)(?:之前|前面|上次|先前|早上|中午|下午|昨晚|昨天)(?:提到|说过?)"
)
_OPEN_WEATHER_QUESTION = re.compile(r"风大不大|风有多大|(?:在)?下(?:雨|雪)吗|(?:雨|雪)下了吗")
_MEAL = re.compile(r"吃饭|饭点|吃(?:午饭|晚饭|午餐|晚餐|午觉后的饭)|(?:早|午|晚)[饭餐]|饭(?:又|不会|都|已经|好了)|做饭|弄(?:点)?吃的")
_MEAL_TALK = re.compile(r"(?:吃|做)(?:点)?什么|(?:尝|煮)点什么|(?:想|准备|打算)吃|饿了")
_MEAL_INVITE = re.compile(r"(?:一起|一块|咱俩|我们).{0,5}吃|吃饭(?:吧|去)|我.{0,6}(?:去|要|会)吃饭")
_MEAL_PRESSURE = re.compile(r"^(?:你|哥哥|姐姐)?(?:不要|不吃|不来吃)(?:的话|也行)[，, ]*(?:那)?我(?:可)?就(?:先)?自己吃")
_STALE_MEAL_NUDGE = re.compile(
    r"(?:别|不要)(?:又|再)(?:把(?:吃饭|饭))?(?:拖|磨蹭|赖)(?:一会儿?)?到(?:中午|下午|傍晚|晚上|夜里|明天)"
    r"|(?:这回|这次|到底)(?:又|还|真|真的){0,2}(?:准备|打算|想)吃(?:饭)?了?没"
)
_ASSUMED_YES = re.compile(r"(?:那)?就当(?:你|哥哥|姐姐|对方)(?:已经|是|也)?(?:应了|答应了|同意了|默认了)")
_PLAN_CANCEL = re.compile(r"取消|不去了|不吃了|不吃饭|改期|改天|不去吃|先不吃|还没定|没说好")
_DIRECT_YES = re.compile(r"^\s*(?:好(?:呀|啊|喵|哦|的)?|行(?:啊|呀|喵)?|同意|说好了|就这么定)(?:[，。！!\s]|$)")
_TIMING = re.compile(r"(?:还(?:只)?差|还(?:只)?有|再(?:等|过))(?P<n>[零〇一二两三四五六七八九十几\d]{1,3})\s*分钟(?P<end>[^。！?？\n]{0,8}(?:就(?:要|该)?到点|就(?:要|该)?开饭|就(?:要|该)?吃饭|就是饭点))?")
_TIME_CONTEXT = re.compile(r"到点|饭点|时间还没到|几点开始|几点吃|几点去|还没到时间")
_TIMING_NEEDS_PROOF = re.compile(r"饭点(?:快到了|差不多到了)|快到(?:饭点|约定的时间)(?:了|啦)?")
_SLEEP_NUDGE = re.compile(r"(?:还|怎么)(?:不|没)(?:去)?睡(?:觉)?(?:吗|嘛|呀|呢|[？?]|$)"
                          r"|(?:这(?:个)?点|都.{0,5}了)还不睡|别(?:再|又)?熬到天亮")
_SLEEP_HOURS = r"(?P<n>[零〇一二两三四五六七八九十\d]{1,3})\s*(?:个)?\s*(?:小时|钟头)"
_SLEEP_RECOVERED = re.compile(
    rf"(?:昨晚|昨夜|昨天|凌晨)(?:那|少睡的|没睡够的|欠的){{0,2}}{_SLEEP_HOURS}"
    r"(?:算是|也|都|终于|总算)?补(?:回来了|回去了|回了|足了|上了)"
)
_SLEEP_RECOVERY_CONFIRMED = re.compile(
    rf"^(?:我)?(?:刚刚|刚才|刚|已经|今早|今天)?(?:补睡(?:了)?|补(?:回|了)){_SLEEP_HOURS}(?:觉|的觉)?"
)
_TIME_NUMS = {c:i for i,c in enumerate("零一二三四五六七八九")}
_TIME_NUMS.update({"两":2,"〇":0})
_RELATIVE_MEAL = re.compile(r"(?P<n>[一二两三四五六七八九十\d]{1,3})\s*分钟(?:以?后|再).{0,8}(?:一起吃|去吃|吃饭|开饭)")


def _minutes(value):
    if value.isascii() and value.isdigit():
        return int(value)
    if value in _TIME_NUMS:
        return _TIME_NUMS[value]
    if "十" in value:
        a, b = value.split("十", 1)
        if (not a or a in _TIME_NUMS) and (not b or b in _TIME_NUMS):
            return 10 * _TIME_NUMS.get(a, 1) + _TIME_NUMS.get(b, 0)
    return None


def _user_is_speaking_fact(body):
    return bool(body.strip() and not _IMAGINED.search(body) and not _QUESTION.search(body.strip()))


def _meal_supported(turns, appointments, now):
    for body, _ in turns:
        visible = _QUOTED.sub(" ", body)
        if not _user_is_speaking_fact(visible):
            continue
        if _PLAN_CANCEL.search(visible) and (_MEAL.search(visible) or _MEAL_INVITE.search(visible)):
            return False
        if _MEAL_INVITE.search(visible) and not re.search(r"想吃|不想|还没决定|打算", visible):
            return True
    return any(_MEAL.search(item.get("label", "")) and item.get("stage") != "done"
               and item.get("at", 0) >= now.timestamp() - 60 for item in appointments)


def _confirmed_countdown(m, meal, turns, appointments, now):
    for body, stamp in turns:
        visible = _QUOTED.sub(" ", body)
        if not _user_is_speaking_fact(visible):
            continue
        if _PLAN_CANCEL.search(visible) and ((meal and _MEAL.search(visible)) or _TIME_CONTEXT.search(visible)):
            return False
        if not ((_MEAL.search(visible) or _MEAL_INVITE.search(visible)) if meal else _PLAN_OBJECT.search(visible)):
            continue
        relative = _RELATIVE_MEAL.search(visible) if meal else None
        clock = find_clock(visible)
        if not relative and not clock:
            continue
        dates = {marker.target for marker in _day_markers(visible, now)}
        if dates and dates != {now.date()}:
            return False
        if relative and stamp:
            minutes = _minutes(relative["n"])
            at = stamp.timestamp() + minutes * 60 if minutes is not None else None
        else:
            at = resolve_clock(clock, now, 1) if clock else None
        return _matches_countdown(at, m, now)  # A newer explicit time overrides an old one.
    active = [item for item in appointments if item.get("stage") != "done"
              and (not meal or _MEAL.search(item.get("label", "")))
              and now.timestamp() - 60 <= item.get("at", 0) <= now.timestamp() + 3600]
    return len(active) == 1 and _matches_countdown(active[0]["at"], m, now)


def _matches_countdown(at, match, now):
    if at is None:
        return False
    remaining = (at - now.timestamp()) / 60
    if remaining < 0:
        return False
    value = _minutes(match["n"]) if match else None
    return abs(remaining - value) <= 1 if value is not None else remaining <= 15


def _review_sentences(text):
    return split_text(text, pattern=r"[。！？!?；;\r\n]+", min_length=0,
                      balanced=False, max_segments=len(text) + 1, trim=False)


def needs_timing_check(text):
    return bool(_TIMING.search(text) or _TIMING_NEEDS_PROOF.search(text) or _ASSUMED_YES.search(text)
                or _SLEEP_RECOVERED.search(text))


def check_chat_timing(text, turns, appointments, now):
    """Check claimed timing, assent and exact recovered sleep against user evidence."""
    if not needs_timing_check(text):
        return text, None
    return _trim_chat_timing(text, tuple(turns), appointments, now)


def _trim_chat_timing(text, turns, appointments, now):
    latest = turns[0][0] if turns else ""
    visible_text = _QUOTED.sub(" ", text)
    meal_context = bool(_MEAL.search(visible_text) or _MEAL.search(latest))
    reported_sleep_recovery = {
        _minutes(hit["n"]) for body, at in turns
        if at is not None and timedelta(0) <= now - at <= timedelta(hours=24)
        for clause, literal in _scene_clauses(body)
        if literal and (hit := _SLEEP_RECOVERY_CONFIRMED.match(clause))
    } if _SLEEP_RECOVERED.search(visible_text) else set()
    kept, reason = [], None
    for sentence in _review_sentences(text):
        content = _QUOTED.sub(" ", sentence)
        match = _TIMING.search(content)
        implicit = bool(re.match(r"^\s*(?:反正|都|也|这会儿|其实)*\s*(?:还|再)", content))
        meal = bool(_MEAL.search(content) or (meal_context and (implicit or _ASSUMED_YES.search(content))))
        disputed_assent = (meal and _ASSUMED_YES.search(content)
                           and not (_DIRECT_YES.search(latest) and _user_is_speaking_fact(latest) and not _PLAN_CANCEL.search(latest)
                                    or _meal_supported(turns, appointments, now)))
        unsupported_time = ((match is not None and (meal or match["end"] or implicit and _TIME_CONTEXT.search(latest))
                             or _TIMING_NEEDS_PROOF.search(content))
                            and not _confirmed_countdown(match, meal, turns, appointments, now))
        recovery = _SLEEP_RECOVERED.search(content)
        if (disputed_assent or unsupported_time) and _user_is_speaking_fact(content):
            reason = "unconfirmed_schedule"
        elif recovery and _user_is_speaking_fact(content) and (
            (hours := _minutes(recovery["n"])) is None or hours not in reported_sleep_recovery
        ):
            reason = reason or "unconfirmed_sleep_duration"
        else:
            kept.append(sentence)
    return ("\n".join(kept), reason) if reason else (text, None)


def _no_reply_pattern(nicknames):
    names = "|".join(map(re.escape, sorted({"我", *nicknames}, key=len, reverse=True)))
    return re.compile(
        rf"(?:(?:你|您|哥哥|姐姐)[～~…\s]*|(?:^|(?<=[，,、～~…\s吗嘛么]))(?:(?:哥|姐)\s*)?)"
        rf"(?P<tone>(?:{_REPLY_DURATION}|到现在|这会儿|今天|下午|怎么|还|一直|根本|又|都|也|是不是){{0,6}})"
        rf"\s*(?:没(?:有)?|不)(?:(?:(?P<ignoring>搭理|理)|(?P<seeking>来找))(?:{names})"
        rf"|回(?:复|应)?(?:{names})(?:的?(?:消息|话))?|回(?:复|应|消息|话))"
        rf"(?=\s|[了呢啊吧嘛呀喵咯哦。！？?!，、,；;…～]|$)"
    )


def _idle_evidence(recalled):
    return {
        hit.lastgroup for text in recalled for sentence in _review_sentences(_QUOTED.sub(" ", text))
        if _user_is_speaking_fact(sentence) and not _SPECULATION.search(sentence)
        for clause in _CLAUSE_BREAK.split(sentence)
        for pattern in (_IDLE_CAUSE, _IDLE_WEATHER) for hit in pattern.finditer(clause)
    }


def _idle_guess(content, evidence):
    for clause in _CLAUSE_BREAK.split(content):
        for pattern in (_IDLE_CAUSE, _IDLE_WEATHER):
            if pattern is _IDLE_WEATHER and _OPEN_WEATHER_QUESTION.search(clause):
                continue
            for hit in pattern.finditer(clause):
                if hit.lastgroup not in evidence or not _PAST_MENTION.search(clause):
                    return True
    return False


def _safe_opening(sentence):
    match = _OPENING.match(sentence)
    if match:
        if match["greeting"]:
            return match["greeting"] + "。"
        return match["question"] + "？"
    return ""


# A conditional can impose a penalty for silence. Check the whole speech act
# before the regular hypothetical exemption or comma splitting.
_REPLY_ULTIMATUM = re.compile(
    r"^(?:(?:哥哥|姐姐|你|宝宝|宝贝)[，, \t]*)?(?:(?:要是|如果|假如)\s*)?"
    r"(?:(?:哥哥|姐姐|你|宝宝|宝贝)\s*)?再不(?:说话|吭声|理我|回我|回消息|回话|出声|出现|回来|来找我)"
    r"(?:的话)?[呀啊喵啦~～，, \t]*(?:$|.{0,10}(?:就|可要|要自己|只好|先走|不等))"
)
_PENALTY = re.compile(r"^(?:我|人家)?(?:就(?!想|是)|可要|只好|要自己|不等你)")


def _trim_reply_pressure(sentence, no_reply, replied, after_pressure=False):
    visible = _QUOTED.sub(lambda m: " " * len(m[0]), sentence)
    if _REPLY_ULTIMATUM.match(visible.strip()) and not _SILENCE_DEVICE.search(visible):
        return "", {"reply_pressure"}
    parts = []
    reasons = set()
    hypothetical = False
    for match in re.finditer(r"[^，,、]+", visible):
        clause = match[0].strip()
        piece = sentence[match.start():match.end()].strip()
        if not piece:
            continue
        hypothetical = hypothetical or bool(_IMAGINED.search(clause))
        if (not clause or hypothetical
                or rules.is_reported_clause(visible, match.start())
                or rules.is_third_person_clause(visible, match.start())):
            parts.append(piece)
            continue
        complaint = no_reply.search(clause)
        if ((after_pressure or reasons) and _PRESSURE_CONSEQUENCE.search(clause)
                or _CALL_FOR_REPLY.search(clause) or _WAIT_GUILT.search(clause)
                or _SOCIAL_DISAPPEARANCE.search(clause) or _ABSENCE_BLAME.search(clause)
                or complaint and complaint["seeking"]
                or _SOCIAL_SILENCE.search(clause) and not _SILENCE_DEVICE.search(clause)):
            reasons.add("reply_pressure")
        elif complaint and (replied is not False or complaint["ignoring"] or _ADDED_PRESSURE.search(complaint["tone"])):
            reasons.add("reply_received" if replied else "no_reply_unverified" if replied is None else "reply_pressure")
        else:
            parts.append(piece)
            continue
        while parts and _PRESSURE_LEAD.match(parts[-1]):
            parts.pop()
        if opening := _safe_opening(piece):
            parts.append(opening)
    if not reasons:
        return sentence, reasons
    return "，".join(parts).strip(), reasons


_HAIR_CHECK = re.compile(
    r"(?:头发|发梢).{0,7}(?:干了?(?:没|吗|么|嘛)|干没干|还湿|还潮|没干|吹了没|擦了没)"
    r"|(?:擦干|吹干)(?:了)?头发(?:没|吗)|湿着(?:头发)?睡"
)
_HAIR_NOW = re.compile(r"我(?:刚|才)?洗完|^洗完[咯啦了喵哦呀啊]*$|(?:头发|发梢).{0,5}(?:还湿|湿着|没干|没吹|有点湿|还潮)|帮(?:我|哥哥)吹")
_HAIR_DONE = re.compile(r"(?:头发|发梢).{0,4}(?:干了|不湿|干透)|(?:吹|擦)(?:好|完|干)(?:头发)?了?[咯啦喵哦呀啊]*$")


def _hair_current(turns, now):
    for text, at in turns:
        if not at or not 0 <= now.timestamp() - at.timestamp() <= 1800:
            continue
        for fragment in reversed(re.split(r"[\n，。！!?？]", _QUOTED.sub(" ", text))):
            if _IMAGINED.search(fragment) or not _user_is_speaking_fact(fragment):
                continue
            if _HAIR_DONE.search(fragment):
                return False
            if _HAIR_NOW.search(fragment.strip()):
                return True
    return False


def check_proactive_assumptions(
    text, user_turns, appointments, now, replied, *, outreach="topic", bot_nicknames=(), earlier_topics=(),
):
    clean, timing = check_chat_timing(text, user_turns, appointments, now)
    reasons = {timing} if timing else set()
    no_reply = _no_reply_pattern(bot_nicknames)
    weak_context = outreach in {"persona_greeting", "catch_up"}
    recalled = _idle_evidence(earlier_topics) if weak_context else ()
    meal_topic = weak_context and any(_MEAL.search(value) or _MEAL_TALK.search(value)
                                      for value in (clean, *earlier_topics))
    kept = []
    after_pressure = False
    pending_penalty = False
    for sentence in _review_sentences(clean):
        visible = _QUOTED.sub(" ", sentence).strip()
        if pending_penalty and _PENALTY.match(visible):
            pending_penalty = False
            continue
        pending_penalty = bool(_REPLY_ULTIMATUM.fullmatch(visible) and not _SILENCE_DEVICE.search(visible))
        sentence, trimmed = _trim_reply_pressure(sentence, no_reply, replied, after_pressure)
        after_pressure = bool(trimmed)
        reasons.update(trimmed)
        if trimmed and kept and _STATUS_ADDRESS.fullmatch(kept[-1]):
            kept.pop()
        if not sentence:
            continue
        content = _QUOTED.sub(" ", sentence).strip()
        hypothetical = _IMAGINED.search(content)
        reason = None
        if (_HAIR_CHECK.search(content) and not hypothetical
                and not re.search("如果|要是|假如|之前|上次|我(?:的)?头发", content)
                and not _hair_current(user_turns, now)):
            reason = "unconfirmed_hair"
        elif _MEAL_PRESSURE.search(content) and not _meal_supported(user_turns, appointments, now):
            reason = "unconfirmed_meal_pressure"
        elif meal_topic and not hypothetical and _STALE_MEAL_NUDGE.search(content):
            reason = "unconfirmed_meal_pressure"
        elif weak_context and not hypothetical and _SLEEP_NUDGE.search(content):
            reason = "unsolicited_sleep_nudge"
        elif weak_context and not hypothetical and _idle_guess(content, recalled):
            reason = "unconfirmed_idle_guess"
        if reason:
            reasons.add(reason)
            opening = _safe_opening(sentence)
            if opening:
                kept.append(opening)
        else:
            kept.append(sentence)
    return ("\n".join(kept), reasons) if reasons else (text, set())


_GENERIC_STATUS = re.compile(
    r"^(?:(?:哥哥|姐姐|宝贝|宝宝|你|您)[～~…\s]*)?(?:现在|这会儿?|刚刚|刚才|今天|上午|下午|晚上|这个点了?)?"
    r"\s*(?:(?:你|您)\s*)?(?:在(?:忙(?:什么|啥)|干(?:嘛|什么|啥)|做(?:什么|啥))"
    r"|(?:在)?忙(?:吗|嘛|么|不忙)|干(?:嘛|什么|啥)(?:呢|呀|吗|喵))"
    r"[呀啊喵呢嘛么吗哦～~…？！?!。\s]*$"
)
_STATUS_ADDRESS = re.compile(r"^(?:哥哥|姐姐|宝贝|宝宝|你|您)[～~…\s]*$")
_BUSY_FINISHED = re.compile(r"(?:这边|手上)?(?:刚刚|刚|才|刚才|总算|已经)(?:刚)?忙完(?:了)?(?:一阵|一段|一轮|一会儿|手边的事)?[了啦呀喵呢哦啊]*$")


def _visible_parts(sentence):
    visible = _QUOTED.sub(lambda match: " " * len(match[0]), sentence)
    return [(sentence[m.start():m.end()].strip(), m[0].strip())
            for m in re.finditer(r"[^，,、]+", visible)]


def asks_generic_status(text):
    return any(_GENERIC_STATUS.fullmatch(clause)
               for sentence in _review_sentences(text) for _, clause in _visible_parts(sentence))


def check_outreach_continuity(text, user_turns, now, repeated_status, nicknames=(), *, scene=("unknown", "", "", "")):
    """Keep fresh conversation and verifiable self-status in ordinary outreach."""
    names = tuple(sorted({name for name in nicknames if name}, key=len, reverse=True))
    def body_and_actor(clause):
        for actor in (*names, "我", "你"):
            if actor and clause.startswith(actor):
                return clause[len(actor):], actor
        return clause, ""

    away = _presence_evidence(scene, user_turns)
    confirmed = None
    for body, at in user_turns:
        if not at or not timedelta(0) <= now - at <= timedelta(minutes=30):
            continue
        for clause, fact in reversed(tuple(_scene_clauses(body))):
            phrase, actor = body_and_actor(clause)
            if not fact or actor not in ("你", *names):
                continue
            if re.match(r"(?:还没忙完|没忙完|还在忙|正在忙)", phrase):
                confirmed = False
            elif _BUSY_FINISHED.fullmatch(phrase):
                confirmed = True
            if confirmed is not None:
                break
        if confirmed is not None:
            break
    kept, reasons = [], set()
    for sentence in _review_sentences(text):
        if _IMAGINED.search(_QUOTED.sub(" ", sentence)):
            kept.append(sentence)
            continue
        remaining = []
        # A redundant arrival check can share a bubble with an independent question.
        if not away:
            prefix = re.match(r"^(.{1,20}?(?:到家|回家|回来)了?吧[呀啊喵~～]*)[，, \t]+(.+)$", sentence)
            if prefix and _RETURN_QUERY.fullmatch(prefix[1]) and re.match(
                r"(?:晚饭|晚餐|午饭|午餐|早饭|早餐|今天想|要不要|想不想)", prefix[2]
            ):
                reasons.add("unconfirmed_presence")
                sentence = prefix[2]
        parts = _visible_parts(sentence)
        for piece, clause in parts:
            reason = ""
            if repeated_status and _GENERIC_STATUS.fullmatch(clause):
                reason = "repeated_status_opening"
            elif not confirmed:
                phrase, actor = body_and_actor(clause.rstrip("。！？!?"))
                if actor != "你" and _BUSY_FINISHED.fullmatch(phrase):
                    reason = "unconfirmed_experience"
                elif actor != "你" and clause == piece:
                    parts_by_space = phrase.split(None, 1)
                    if (len(parts_by_space) == 2 and _BUSY_FINISHED.fullmatch(parts_by_space[0])
                            and re.match(r"(?:有点|现在|这会|想|我|肚子|好想|要不要)", parts_by_space[1])):
                        reason = "unconfirmed_experience"
                        if remaining and _STATUS_ADDRESS.fullmatch(remaining[-1]):
                            remaining.pop()
                        remaining.append(parts_by_space[1])
            if reason:
                reasons.add(reason)
                if remaining and _STATUS_ADDRESS.fullmatch(remaining[-1]):
                    remaining.pop()
            elif piece:
                remaining.append(piece)
        if remaining:
            unchanged = remaining == [original for original, _ in parts]
            kept.append(sentence if unchanged else "，".join(remaining))
    return ("\n".join(kept), reasons) if reasons else (text, set())


def contradictory_clock(text, now):
    """Check clear claims about now, leaving quoted times and plans alone."""
    for match in re.finditer(
        r"(?:^|[，。！？\n])\s*(还没到|还不到|都还没到|已经过了|已经|现在是|现在|都已经)"
        r"\s*((?:(?:凌晨|早上|上午|中午|下午|傍晚|晚上)\s*)?"
        r"(?:\d{1,2}[:：]\d{2}|[零〇一二两三四五六七八九十\d]{1,3}[点時时](?:半|[零〇一二两三四五六七八九十\d]{1,3}分)?))",
        text,
    ):
        tail = text[match.end():]
        if re.match(r"\s*(?:过|半|多|左右|以前|以后|之前|之后|下课|开会|(?:啦|了|喵|呢)*[吗么？?])", tail):
            continue
        clock = find_clock(match[2] + "钟")
        if not clock:
            continue
        hour = clock["h"]
        period = clock.get("period")
        if period in {"night", "pm", "noon"} and hour < 12:
            hours = [hour + 12]
        elif period == "dawn" and hour == 12:
            hours = [0]
        elif period is None and 1 <= hour <= 12:
            hours = [hour % 12, hour % 12 + 12]
        else:
            hours = [hour]
        minute = now.hour * 60 + now.minute
        target = min((h * 60 + clock["m"] for h in hours), key=lambda m: abs(m - minute))
        # Ignore distant unqualified times and midnight rollover instead of
        # correcting the model's intended date by guessing.
        if abs(target - minute) > 180:
            continue
        head = match[1]
        if "不到" in head or "没到" in head:
            if minute >= target:
                return True
        elif head.startswith(("已经", "都已经")):
            if minute < target:
                return True
        else:
            exact = re.match(r"\s*整", tail) or ":" in match[2] or "：" in match[2] or clock["m"]
            if ((exact and minute != target)
                    or (not exact and now.hour != target // 60)):
                return True
    return False


def _hash(text):
    return hashlib.blake2s(text.encode("utf-8"), digest_size=12).hexdigest()


def fingerprint(text, at, scene):
    whole = _normalize(text)
    sentences = [_normalize(s) for s in re.split(r"[\n。？！!?；;]+", text)]
    grams = {
        _hash(s[i:i+2])
        for s in sentences if len(s) >= 6 for i in range(len(s)-1)
    }
    return {"at": at, "text": _hash(whole), "grams": sorted(grams),
            "sentences": sorted({_hash(s) for s in sentences if len(s) >= 9}),
            "topics": topics(text), "scene": scene}


def recent(rows, now):
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("at"), (int, float))
            and 0 <= now - r["at"] < 86400 and {"text", "grams", "topics", "scene"} <= r.keys()][-8:]


def duplicate(candidate, rows, topic_updates):
    for prior in rows:
        if prior["text"] == candidate["text"]:
            return "same_text"
        grams, previous = set(candidate["grams"]), set(prior["grams"])
        if (set(candidate["sentences"]).intersection(prior.get("sentences", ()))
                or grams and previous and len(grams & previous) / len(grams | previous) >= .72):
            return "similar_text"
        if any(
            topic_updates.get(topic, 0) <= prior["at"]
            for topic in set(prior["topics"]) & set(candidate["topics"])
            if prior["scene"] == candidate["scene"] or topic.startswith("dessert:")
        ):
            return "same_topic"
    return None
