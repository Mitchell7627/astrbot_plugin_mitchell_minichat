"""Short-lived, per-conversation evidence for ordinary outreach only."""
from dataclasses import dataclass
from datetime import timedelta
import re

from .wall_time import epoch
from . import proactive_quality as q
from . import text_rules as rules

_QUIET = re.compile(r"^(?:我|人家|[\u3400-\u9fff]{2,4})?这边(?:有点|好|很|挺)?安静[啊呀呢喵~～]*[，, \t]*")
_WISH = re.compile(r"想吃|惦记|满脑子|想来|想买|馋|想不想|要不要|想起|想念|想尝")
_SLEEP = re.compile(r"(?:你|哥哥|姐姐)(?:还|都)?(?:不|没)睡(?:觉)?[，, \t]+.{0,6}也不睡")
_SLEEP_TAIL = re.compile(r"(?:陪.{0,6}说.{0,5}话|还能撑一撑)")
_RAN = re.compile(r"^(?:(?:哥哥|姐姐|你)[，, \t]*)?(?:亲|抱|贴)完(?:了)?就(?:跑|溜|走|没影)")
_STANDING = re.compile(r"还(?:站|留|待)在原地")
_JUST_ATE = re.compile(r"^(?:我|你|哥哥|姐姐)?刚(?:刚)?吃完(?:饭|早饭|晚饭|午饭|面)?(?:就|了|[，, \t])")
_DRIFT = re.compile(r"(昨晚|昨天晚上|今早|今天早上|刚才|刚刚)(?:你|哥哥|姐姐)?(?:还)?(?:说过?|提到)(?:自己)?")
_ANCHOR = re.compile(r"(?:不怎么|不太|没那么|不)?想吃|没胃口|不饿|肚子饿|好饿|不想睡|想睡|困了|不开心|闷闷|想抱抱")
_FLAVOR = re.compile(r"^([\u3400-\u9fff]{1,6}味)(?:的)?那(?:个|份|杯|块)")
_LOOSE = re.compile(r"^(?:(?:哥哥|姐姐|你|我)的[，, \t]*(?:不许|别)偷吃|再不吃.{0,10}被.{0,6}吃掉)")
_OPEN = re.compile(r"(?:先|这就|正要|准备|我)?(?:开|拆)(?:一个|一盒|个|盒|份)(布丁|甜点|蛋糕|冰淇淋)")
_FOOD = re.compile(r"布丁|甜点|蛋糕|冰淇淋|汉堡|奶茶|饺子|三明治|热汤面|炒饭|面包")


def features(text, cid):
    visible = q._QUOTED.sub(" ", text)
    return {"scope": q._hash(str(cid)), "dishes": sorted(set(_FOOD.findall(visible))),
            "quiet_check": q.asks_generic_status(visible) and any(
                _QUIET.match(line.strip()) for line in q._review_sentences(visible))}


@dataclass(frozen=True)
class Flow:
    dishes: frozenset = frozenset()
    quiet: bool = False
    timed: tuple = ()

    def note(self):
        parts = []
        if self.dishes:
            parts.append("最近主动提过" + "、".join(sorted(self.dishes)) + "，对方没再提，换个话题。")
        if self.quiet:
            parts.append("别再把询问在忙什么和自己这边很安静连在一起。")
        return "".join("\n" + v for v in parts)

    def recall(self, body):
        for value, at in self.timed:
            if body == " ".join(value.split())[:120]:
                return f"{at:%m月%d日 %H:%M} 用户：{body}"
        return body


def build(rows, cid, turns, now):
    # Only the selected recall topics go to the provider. Earlier timestamps can
    # disambiguate a reference to last night without widening the model context.
    timed = tuple((v, at) for v, at in turns if at and at <= now and (now.date() - at.date()).days <= 1)
    scope = q._hash(str(cid))
    recent = [r for r in q.recent(rows, epoch(now)) if cid and r.get("scope") == scope
              and epoch(now) - r["at"] < 12 * 3600][-3:]
    topics = {dish: row["at"] for row in recent for dish in row.get("dishes", ()) if _FOOD.fullmatch(dish)}
    for value, at in timed:
        for dish in _FOOD.findall(q._QUOTED.sub("", value)):
            if dish in topics and epoch(at) > topics[dish]:
                topics.pop(dish, None)
    return Flow(frozenset(topics), any(r.get("quiet_check") for r in recent), timed)


def _wrong_time(line, timed, now):
    recall = _DRIFT.search(line)
    if not recall:
        return False
    anchor = _ANCHOR.search(line[recall.end():])
    if not anchor:
        return False
    # A preference can be recalled even though it cannot prove a meal or stock.
    dishes = set(_FOOD.findall(re.split(r"[，,。！？!?]", line[recall.end():], 1)[0]))
    for value, at in timed:
        if recall[1] in ("昨晚", "昨天晚上"):
            matches = at.date() == now.date() - timedelta(days=1) and at.hour >= 18
        elif recall[1] in ("今早", "今天早上"):
            matches = at.date() == now.date() and at.hour < 12
        else:
            matches = now - at <= timedelta(minutes=30)
        if not matches:
            continue
        visible = q._QUOTED.sub(" ", value)
        for hit in _ANCHOR.finditer(visible):
            if hit[0] != anchor[0] or not dishes.issubset(_FOOD.findall(visible)):
                continue
            if any(guard(visible, hit.start()) for guard in (
                rules.is_reported_clause, rules.is_conditional_clause, rules.is_dream_clause, rules.is_third_person_clause
            )) or rules.is_question_clause(visible, hit.start(), kw_len=len(hit[0])):
                continue
            if not re.search(r"(?:你|没说|不是|别说|不是说|她说|他说)$", visible[:hit.start()]):
                return False
    return True


def check(text, flow, turns, now, names):
    """Filter before existing fact checks so later passes see the surviving topic."""
    lines = q._review_sentences(text)
    quiet = flow.quiet and q.asks_generic_status(text) and any(_QUIET.match(v.strip()) for v in lines)
    facts = [part for body, at in turns if at and timedelta(0) <= now-at <= timedelta(minutes=30)
             for part, literal in q._scene_clauses(body) if literal]
    known = {item for _, item, _ in q._recent_evidence(turns, names)[1]}
    kept, reasons = [], set()
    follow = None
    for raw in lines:
        line = q._QUOTED.sub(" ", raw).strip()
        dependent, follow = follow, None
        if not line or q._FICTIONAL.search(line):
            kept.append(raw)
            continue
        if dependent and dependent.search(line):
            reasons.add("orphan_followup")
            continue
        if q._IMAGINED.search(line):
            kept.append(raw)
            continue
        if quiet and q.asks_generic_status(line):
            reasons.add("repeated_status_opening")
            continue
        if quiet and _QUIET.match(line) and line == raw.strip():
            raw = _QUIET.sub("", line)
            if raw:
                kept.append(raw)
            reasons.add("repeated_status_opening")
        elif _SLEEP.search(line) and not any(re.search(r"^(?:我|哥哥)?(?:还|先|暂时)?不睡", v) for v in facts):
            reasons.add("unsolicited_sleep_nudge")
            follow = _SLEEP_TAIL
        elif _RAN.search(line) and not any(_RAN.search(v.removeprefix("我")) for v in facts):
            reasons.add("unconfirmed_presence")
            follow = _STANDING
        elif _wrong_time(line, flow.timed, now):
            reasons.add("unconfirmed_experience")
        elif _JUST_ATE.search(line) and not any(re.search(r"^(?:我|哥哥|我们)?(?:已经|刚刚?)?吃完", v) for v in facts):
            reasons.add("unconfirmed_experience")
        elif (opened := _OPEN.search(line)) and opened[1] not in known and not _WISH.search(line):
            reasons.add("unconfirmed_inventory")
        elif flow.dishes.intersection(_FOOD.findall(line)) and _WISH.search(line):
            reasons.add("same_topic")
        else:
            kept.append(raw)
    return ("\n".join(kept) if reasons else text), reasons


def orphan(line, missing, has_item, turns):
    if match := _FLAVOR.match(line):
        return missing or not any(match[1] in part and _FOOD.search(part)
                                  for body, _ in turns for part, literal in q._scene_clauses(body) if literal)
    return bool(_LOOSE.match(line) and (missing or not has_item))


_PENDING = re.compile(r"还没(?:个|有)?(?:结论|定下来|决定|选好|说好|答复)|到底吃不吃|还算数|说定了|等你(?:拍板|点头|决定)|考虑得怎么样")
_PROPOSAL = re.compile(r"炒饭|三明治|汉堡|布丁|紫菜汤|饺子|咖喱|面条|蛋糕|煎饺|晚餐|晚饭|午饭|早饭|吃什么|点餐|外卖|电影|逛街|散步|买食材|买菜|看剧|旅行|演唱会")


def unsupported_followup(line, turns, appointments, now):
    """Do not turn an assistant's suggestion into a pending user decision."""
    if not _PENDING.search(line) or not (topic := _PROPOSAL.search(line)):
        return False
    for body, _ in turns:
        visible = q._QUOTED.sub("", body)
        if topic[0] in visible and not re.search(r"如果|要是|听说|他说|她说|朋友说|假装", visible):
            return bool(re.search(r"不想|不吃|没说|不要|取消|改天|再说|吃完|已经|决定了|定好了", visible))
    return not any(
        topic[0] in str(item.get("label", "")) and item.get("stage") != "done" and item.get("at", 0) > epoch(now)
        for item in appointments
    )
