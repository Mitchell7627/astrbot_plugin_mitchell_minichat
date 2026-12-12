"""Bounded conversation cues and a final coherence pass for ordinary outreach."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import proactive_quality as q

_DISTRESS = re.compile(
    r"不被(?:人)?(?:重视|理解|在乎)|没人(?:在乎|关心|理解|需要)|(?:我|自己|感觉|好|很|有点|真的)(?:好|很|有点)?(?:难过|委屈|失落|低落|难受|沮丧|孤单|累死了)|撑不住了"
)
_RECOVERED = re.compile(r"好多了|没事了|不难过了|不委屈了|缓过来了|开心多了|换个话题|不聊这个")
_DEMAND = re.compile(
    r"(?:把.{1,8}(?:排|放)(?:在|到)?(?:最前|第一)|(?:多|先|最)(?:在乎|关心|重视|疼疼|哄哄)我|(?:先|只许|必须)陪我)"
)
_BLAME = re.compile(
    r"(?:你|哥哥|姐姐)(?:是不是|又|都|已经|就|不会是)*忘了(?:还有)?(?:我|人家)(?:了|吧|吗|呀|喵|呢|嘛|啊|[？?。！!\s]|$)|(?:别|不要)(?:到时候)?又赖(?:掉|账)|(?:今天|怎么|都)?没人叫我起床|忙完(?:了)?(?:记得|要|就)(?:回来|来)(?:看|找|理)|再不出来.{0,12}推门"
)
_SILENCE = re.compile(r"蹲着等.{0,6}腿都麻|(?:等你|等到).{0,6}(?:腿麻|睡着|花儿都谢)")
_PROMISE = re.compile(r"说好(?!听|话|看|不好|呀|哦|啊|吧)|约好|答应(?:过|了)|说定了|约定好")
_DEBT = re.compile(r"(?:还|再)?补不补|欠我|欠人家|还欠|还算数|补给我|欠的")
_DESSERT_ASK = re.compile(r"(?:布丁|甜点|蛋糕|冰淇淋)(?:在)?(?:哪|呢)|饭后甜点时间到")
_UNCLEAR = re.compile(
    r"^(?:哥哥|姐姐|宝贝|宝宝|亲爱的|你)?[\s，,～~。]*(?:这(?:个|些)?|那(?:个|些)?)?(?:是)?(?:给.{1,8}留的|留给.{1,8}的|要分我|给我的吗|分我一半|你留的|要不要分你|要不要来一口|你要哪一个|你要哪个|要不要尝|要来一口|还热着|别放凉|趁热|我分你|你一半|一人一半|你来包|还是点外卖|你选一个)"
)
_KITCHEN = (
    (re.compile(r"火关了|关了火"), re.compile(r"你.{0,6}(?:火关了|关了火)")),
    (re.compile(r"热了一遍|(?:汤|粥)(?:已经热好|热好了|刚热过)"), re.compile(r"你.{0,6}热(?:过|好|了)")),
    (re.compile(r"收拾完厨房|厨房收拾完"), re.compile(r"你.{0,6}(?:收拾完厨房|厨房收拾完)")),
    (re.compile(r"(?:汤|粥)还热着"), re.compile(r"(?:汤|粥)还热着")),
)
_STOCK = re.compile(r"(?:我这(?:里|儿)?|手边|桌上|冰箱里)(?:还|就|刚好)?有.{0,5}(布丁|甜点|蛋糕|冰淇淋)")
_ADDRESS = re.compile(r"^(哥哥|姐姐|宝宝|宝贝|亲爱的|主人)")
_QUESTION = re.compile(r"[?？]|(?:吗|没|呢|嘛|么|不饿|不困)[呀啊喵啦~～。！!]*$")
_LOOK_BACK = re.compile(r"如果|假如|要是|假装|比如|举例|台词|歌词|小说里|梦里")
_REVOKE = re.compile(
    r"算了|取消|改天|不(?:要|用|再|去|买|留|算|去了)|没(?:有)?(?:说好|约好|答应)|别留|吃完|吃光|没了"
)
_INTENT = re.compile(
    r"想(?:要|去|吃|买|给|帮|留)|或许|可能|听说|好像|打算|考虑|要不要|他说|她说|朋友说|让我想想|还没定"
)
_WEEK = re.compile(r"(?:下下|下|本|这|上)周|明天|后天|今天|今晚|明晚|周[一二三四五六日天]")
_ACTION = re.compile(
    r"(买|带|送|做|留|拿|看|喝|吃|去)(?:个|一[个份条碗杯张]|着|好)?([\u4e00-\u9fff]{1,10}?)(?:的|了|吧|呀|哦|呢|喵|吗|嘛|还|[，,。！？!?\s]|$)"
)
_FOOD = re.compile(r"汤|粥|布丁|蛋糕|甜点|冰淇淋|三明治|饺子|汉堡|奶茶|面包")
_PHONE = re.compile(r"(?:别|不要)(?:再|又)?(?:硬撑着|接着|继续)?(?:看|刷|玩)手机")


def delivery_cues(text):
    """Only store features of delivered text, never proposed or failed segments."""
    address = _ADDRESS.match(text.strip())
    return {
        "address_opening": bool(address),
        "question": bool(_QUESTION.search(text.strip())),
        "morning": bool(re.search("早安|早上好|早呀", text)),
    }


@dataclass(frozen=True)
class Cues:
    comfort: bool = False
    varied_opening: bool = False
    unanswered_question: bool = False
    morning: bool = False
    dessert_closed: bool = False

    def prompt(self):
        notes = []
        if self.comfort:
            notes.append("刚才对方在倾诉，先接住他的感受。可以安静陪伴，别向他索取安慰、承诺或优先权。")
        if self.varied_opening:
            notes.append("上次主动用称呼起头了。这次可以直接说想说的话，称呼放在句中或省略，保留角色口吻。")
        if self.unanswered_question:
            notes.append("上次的问题还没接上，别连续发问。可以分享此刻的感受，避免编造经历。")
        if self.morning:
            notes.append("今天已经主动道过早安，不再重新演刚起床。")
        if self.dessert_closed:
            notes.append("之前的甜点话题已结束，别再追讨。")
        return "".join("\n" + note for note in notes)


def cues(turns, now, previous, cid, replied):
    comfort = closed = False
    for body, stamp in reversed(turns):
        if not stamp or not timedelta(0) <= now - stamp <= timedelta(hours=4):
            continue
        for clause, literal in q._scene_clauses(body):
            if not literal:
                continue
            if now - stamp <= timedelta(minutes=30):
                if _RECOVERED.search(clause):
                    comfort = False
                elif _DISTRESS.search(clause) and not re.search("没有觉得|并不|不是我|他觉得|她觉得", clause):
                    comfort = True
            if q._DESSERT.search(clause):
                closed = bool(_REVOKE.search(clause) or re.search("吃掉了|吃光了", clause))
    if (
        not cid
        or not isinstance(previous, dict)
        or previous.get("cid") != cid
        or not isinstance(previous.get("at"), (int, float))
        or not 0 <= now.timestamp() - previous["at"] < 8 * 3600
    ):
        previous = {}
    return Cues(
        comfort,
        bool(previous.get("address_opening")),
        replied is False and bool(previous.get("question")),
        bool(previous.get("morning")) and datetime.fromtimestamp(previous["at"]).date() == now.date(),
        closed,
    )


def _key(claim):
    # Bind the action to its object. A mention of the object alone is insufficient.
    if "留" in claim and (food := _FOOD.search(claim)):
        return "留", food[0]
    match = _ACTION.search(claim.replace("去买", "买").replace("去看", "看"))
    if match:
        return match.groups()
    return "", ""


def supported(claim, turns, appointments, now):
    action, obj = _key(claim)
    if not obj:
        return False
    when = set(_WEEK.findall(claim))
    clock = q.find_clock(claim)
    if re.search(r"补不补|欠我|欠人家|还欠|补给我", claim):
        return False
    for body, _ in turns:
        visible = q._QUOTED.sub(" ", body)
        if obj not in visible or _LOOK_BACK.search(visible) or _QUESTION.search(visible):
            continue
        if _REVOKE.search(visible):
            return False
        if re.search(r"(?:没|不|别|未)(?:有|再|去|用|要)?" + re.escape(action), visible):
            return False
        if _INTENT.search(visible) or re.search(r"(?:他|她|朋友|同学)(?:们)?(?:要|会|去|给|说|想)", visible):
            continue
        if not re.search(re.escape(action) + r"[^，,。！？!?\n]{0,6}" + re.escape(obj), visible) and not (
            action == "留" and re.search(re.escape(obj) + r".{0,6}留", visible)
        ):
            continue
        if not when.issubset(_WEEK.findall(visible)):
            continue
        other_clock = q.find_clock(visible)
        if clock and (
            not other_clock or any(clock[field] != other_clock[field] for field in ("h", "m", "period"))
        ):
            continue
        if re.search(r"说好|约好|说定|答应|我们|咱们|咱俩|一起|给你留|帮我留|留着|记得|提醒我", visible):
            return True
    for item in appointments:
        at = item.get("at")
        label = str(item.get("label", ""))
        if not isinstance(at, (float, int)) or at <= now.timestamp() or item.get("stage") == "done":
            continue
        target = datetime.fromtimestamp(at)
        dates = [m.target for m in q._day_markers(claim, now)]
        if obj not in label or action not in label or any(day != target.date() for day in dates):
            continue
        if clock and q.resolve_clock(clock, target - timedelta(minutes=1), 24) != at:
            continue
        if when and not dates:
            if when == {"下周"} and (target.date() - now.date()).days + now.weekday() in range(7, 14):
                return True
            continue
        return True
    return False


def _confirmed(turns, evidence, obj=""):
    for body, _ in turns:
        body = q._QUOTED.sub(" ", body)
        if _LOOK_BACK.search(body) or _QUESTION.search(body) or _INTENT.search(body):
            continue
        if obj and obj not in body:
            continue
        if _REVOKE.search(body) or re.search("凉了|没热|没关|没收拾|没买|没有了", body):
            return False
        if evidence.search(body):
            return True
    return False


def clean_sleep(text, turns, now):
    for body, at in turns:
        if at and timedelta(0) <= now - at <= timedelta(minutes=30):
            for clause, literal in q._scene_clauses(body):
                if literal and "手机" in clause:
                    if re.fullmatch(
                        r"(?:我|哥哥|姐姐)?(?:还在|正在|在|继续)(?:看|刷|玩)手机[呀呢啊喵]*", clause
                    ):
                        return text
                    break
            else:
                continue
            break
    return re.sub(
        r"(?:^|(?<=[，,。\n]))\s*(?:(?:哥哥|姐姐)[，, ]*)?"
        + _PHONE.pattern
        + r"[^，,。！？!?\n]*[，,。！？!?]?",
        "",
        text,
    ).strip(" ，,\n")


def finish(text, reasons, cues, turns, appointments, now):
    """Recheck surviving sentences, including tails whose premise was deleted upstream."""
    kept = []
    missing = bool(
        reasons
        & {
            "unconfirmed_dessert",
            "unconfirmed_inventory",
            "unconfirmed_scene_detail",
            "unsupported_plan",
            "unconfirmed_experience",
            "unconfirmed_presence",
        }
    )
    changed = False
    for sentence in q._review_sentences(text):
        line = q._QUOTED.sub(" ", sentence).strip()
        reason = None
        if not line or re.match(r"^(?:如果|假如|要是|假装|比如|台词|歌词|小说里|梦里)", line):
            kept.append(sentence)
            continue
        food = _FOOD.search(line)
        if cues.comfort and _DEMAND.search(line):
            reason = "comfort_mismatch"
        elif _PROMISE.search(line) and not re.search(
            r"^说好了[呀啊哦喵。！!]*$|没(?:有)?说好|还没约好|要不要约好", line
        ):
            # Concrete bookings were already matched by polish_reply.
            if not q._concrete_plan(line) and not supported(line, turns, appointments, now):
                reason = "unsupported_promise"
            elif _BLAME.search(line):
                reason = "reply_pressure"
        elif _BLAME.search(line) or _SILENCE.search(line):
            reason = "reply_pressure"
        elif any(
            claim.search(line) and not _confirmed(turns, evidence, food[0] if food else "")
            for claim, evidence in _KITCHEN
        ):
            reason = "unconfirmed_scene_detail"
        elif (stock := _STOCK.search(line)) and not _confirmed(
            turns, re.compile("你那有|你手里有|给你留|给你买|你有"), stock[1]
        ):
            reason = "unconfirmed_inventory"
        elif _DESSERT_ASK.search(line) or _DEBT.search(line) and q._DESSERT.search(line):
            if cues.dessert_closed or not _confirmed(
                turns, re.compile("给你留|给你买|欠你|给你补"), q._DESSERT.search(line)[0]
            ):
                reason = "closed_dessert"
        elif missing and (_UNCLEAR.search(line) or _DEBT.search(line)):
            reason = "orphan_followup"
        elif cues.unanswered_question and re.search(
            r"在干嘛|在忙什么|在哪儿|人呢|怎么没|醒了没|睡醒了吗", line
        ):
            reason = "repeated_status_opening"
        elif cues.morning and re.search(r"我(?:刚起床|才睡醒)|叫我起床", line):
            reason = "repeated_wake_opening"
        if reason:
            reasons.add(reason)
            changed = True
            missing = True
        else:
            kept.append(sentence)
    return ("\n".join(kept) if changed else text), reasons
