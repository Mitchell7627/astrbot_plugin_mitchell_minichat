"""Compact cues from the current persona and delivered replies."""

import re
from collections import Counter
from . import text_rules as rules


_ADDRESS = re.compile(r"^(?:哥哥|姐姐|宝贝|宝宝|亲爱的|笨笨|笨蛋|哥|姐)(?=[，,。？！!?\s]|$)")
_ENDING = re.compile(r"([喵呀啦呢哦嘛诶咯呐])[。！？!?～~…\s]*$")
_MEOW_STYLE = re.compile(r"喵[^。\n]{0,20}(?:句尾|结尾|收尾)|(?:句尾|结尾|收尾)[^。\n]{0,12}喵")
_WAKE_CHECK = re.compile(
    r"(?:还|已经|终于)?(?:睡醒|醒|起床|起来)(?:来|着|了)?(?:没有|没|吗|么)|"
    r"还没(?:睡醒|醒(?:过来)?|起床|起来)"
)
_CLAUSES = re.compile(rf"[^{re.escape(rules.CLAUSE_BOUNDARY)}]+")
_REST = re.compile(r"(?:(?:我|哥哥)?(?:就|先)?)(?:再|多|继续)(?:睡|眯)(?:一小会儿?|一会儿?|半会儿?|会儿?)[吧啦咯喵呀呢哦\s]*")
_AWAKE = re.compile(r"(?:我|哥哥)?(?:已经|刚刚|才|刚)?(?:睡醒|醒|起床|起来)(?:了|啦|咯)[喵呀呢哦\s]*")
_PREFERRED = re.compile(r"(?:以后|从现在起|以后就|以后都)(?:请|记得)?(?:叫|称呼)(?:我)?\s*([A-Za-z0-9\u4e00-\u9fff]{1,8}?)[吧啦哦喵\s]*")
_QUOTE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\n\"]*\"")
_VOCATIVE = re.compile(r"(?P<lead>^|[\r\n])(?P<pad>\s*)(?P<name>哥|姐)(?=[，,。！？!?~～…\s]|$)")


def wake_check(text):
    visible = _QUOTE.sub(" ", text)
    return bool(_WAKE_CHECK.search(visible) and not re.search(r"如果|假如|要是|站起来|坐起来", visible))


def _self_clause(text, pattern, *, allow_future=False):
    for part in reversed(list(_CLAUSES.finditer(text))):
        value = part[0].strip()
        hit = pattern.fullmatch(value)
        idx = part.start() + len(part[0].rstrip()) - 1
        if (hit and not any(guard(text, idx) for guard in (
                rules.is_reported_clause, rules.is_conditional_clause, rules.is_dream_clause))
                and (allow_future or not rules.is_future_clause(text, idx, prev_max=4))
                and not rules.is_question_clause(text, idx)):
            return part, hit
    return None


def rest_clause(text):
    return _self_clause(text, _REST)


def awake_clause(text):
    return _self_clause(text, _AWAKE)


def preferred_address(text):
    found = _self_clause(text, _PREFERRED, allow_future=True)
    return found[1][1] if found else ""


def respect_address(text, address):
    if address not in ("哥哥", "姐姐"):
        return text
    return _VOCATIVE.sub(lambda m: m["lead"] + m["pad"] + (address if m["name"] == address[0] else m["name"]), text)


def voice_hints(persona, replies, recently_asked_wake, address="", *, meow=False):
    """Extract small vocabulary cues; never add past replies or events to the prompt."""
    hints = [
        "正式输出前用当前人格的称呼、语气和句尾习惯过一遍正文。要像在跟熟悉的人说话，别只确认对方的状态。",
        "亲昵前文就接住那份气氛。没具体事时可以打个招呼、打趣、随口说一句，或者在已确认同处时做个文字小动作。"
        "不必把开场变成问题，按当时的感觉自然停住。",
    ]
    sources = []
    addresses = Counter(hit[0] for reply in replies if (hit := _ADDRESS.match(reply)) and hit[0] in persona and not address)
    endings = Counter(hit[1] for reply in replies if (hit := _ENDING.search(reply)) and hit[1] in persona)
    if addresses or endings:
        observed = []
        if addresses:
            observed.append("常用称呼 " + "、".join(x for x, _ in addresses.most_common(2)))
        if endings:
            observed.append("常见句尾 " + "、".join(x for x, _ in endings.most_common(2)))
        hints.append("本会话最近实际说话的习惯：" + "，".join(observed) + "。按角色设定与当下气氛取用。")
        sources.append("recent_voice")
    if meow:
        hints.append("每个日常文字气泡都用「喵」收尾。口癖可以保留，想说完就停。")
        sources.append("persona_cadence")
    elif _MEOW_STYLE.search(persona) and len(replies) >= 3 and not endings.get("喵"):
        hints.append("最近几轮的句尾没有用到你设定里的「喵」。这次合适的话自然带一句，按角色原有的频率使用。")
        sources.append("persona_cadence")
    elif _MEOW_STYLE.search(persona) and endings["喵"] >= 2:
        hints.append("最近几轮已经用了好几次「喵」，按角色平时的节奏，合适的话这轮自然换一种收尾。")
        sources.append("persona_cadence")
    if address:
        hints.append(f"对方明确说希望称呼为「{address}」。需要称呼时沿用，不必句句叫。")
        sources.append("preferred_address")
    if recently_asked_wake:
        hints.append("最近的主动开场已经问过是否醒着。这次有其他自然的开口就换个方式。")
        sources.append("recent_opening")
    return "\n".join(hints), sources
