"""Private-chat input window. Retain the original message objects for history."""

import re

from .expression import MEOW, protected, distribution, features, intent_signal

MAX_TURNS = 16
_WINDOW = "_minichat_model_prefix"
_MEAL = re.compile(
    r"吃(?!醋|药|亏|惊|力|不消|苦)|食材|[早午晚]饭|做饭|菜谱|餐厅|下厨|三明治|汉堡|煮面|点餐|外卖"
)
_TOPICS = (
    (
        _MEAL,
        "吃饭",
        (
            (r"热乎|家常|配饭|炒两个菜|两样就够|切点肉", "家常配菜和固定搭配"),
            (r"坐着等|我去弄|别进来帮忙|我来弄", "让对方坐等、自己下厨"),
            (r"面包|火腿|芝士|冰箱里", "逐项清点食材"),
            (r"碗.{0,10}收|收碗|洗碗|锅.{0,6}泡", "饭后收碗洗锅"),
            (r"别费|不想动|省事", "替对方决定省事的方案"),
        ),
    ),
    (
        re.compile(r"洗澡|洗完|淋浴|泡澡"),
        "洗澡",
        ((r"毛巾|放水|水放", "预先放水拿毛巾"), (r"擦干|吹干|头发", "叮嘱擦头发")),
    ),
    (
        re.compile(r"睡觉|睡了|晚安|困了"),
        "睡前",
        ((r"手机|熬夜|闭眼", "催放手机或闭眼"), (r"被子|被窝", "掖被子")),
    ),
    (
        re.compile(r"撒娇|抱抱|亲亲|贴贴|摸摸头|mua", re.I),
        "亲昵",
        ((r"靠过来|肩膀|过来吧", "叫对方靠过来"), (r"不松手|不许走", "要求对方别走")),
    ),
)
_AMBIGUOUS = re.compile(
    r"(?:我也?|还|也)?(?:不知道|不清楚|没想好|没决定|不确定)[呀啊啦呢喵哦嘛…~～。！!\s]*"
)
_MEAL_QUERY = re.compile(r"吃(?:什么|啥|点什么)|想吃|选菜|要点什么|晚饭.{0,6}[？?呢吗]")


def _text(msg):
    if isinstance(msg.content, str):
        return msg.content.split("<system_reminder>", 1)[0].strip()
    return (
        "\n".join(
            getattr(p, "text", "") or ""
            for p in (msg.content or [])
            if getattr(p, "type", "") == "text" and not getattr(p, "_no_save", False)
        )
        .split("<system_reminder>", 1)[0]
        .strip()
    )


def guidance(current, history):
    """Only return fixed feature names. Never echo old lines into instructions."""
    recent = [m for m in history if m.role in ("assistant", "user") and not getattr(m, "tool_calls", None)][
        -80:
    ]
    previous = next((_text(m) for m in reversed(recent) if m.role == "assistant"), "")
    if (re.search(r"没吭声|没回话|等睡着|头发.{0,6}干了没", previous)
            and re.search(r"笨笨|怎么会|没有|明明|哪有|已经|才不是|哪儿|说过", current)):
        return "刚才是你自己的猜测。对方已经接话，别追责、催回或继续假定他没吹干头发。被纠正时直接承认会错意。"
    if _AMBIGUOUS.fullmatch(current.strip()):
        if not _MEAL_QUERY.search(previous):
            return "对方简短回应没有指明在说吃饭。只接最近明确的问题，指代不明就自然问清，不替他决定话题。"
        current = previous
    for match, label, patterns in _TOPICS:
        if not match.search(current):
            continue
        samples = []
        relevant = False
        for m in recent:
            text = _text(m)
            if m.role == "user":
                relevant = bool(match.search(text))
            elif relevant and text:
                samples.append(text)
                relevant = False
        seen = [name for pattern, name in patterns if any(re.search(pattern, s) for s in samples[-5:])]
        note = ""
        if label == "吃饭":
            note = "分清谁想吃什么。对方问你的想法就说当下的偏好，不把提议当成他的决定或已有食材。"
        if seen:
            note += (
                "最近同类回复用过"
                + "、".join(seen[:3])
                + "。换个互动角度，别只替换几个词；对方明确要求时照常回应。"
            )
        return note
    return ""


def style_signal(replies):
    return distribution([features(text) for text in replies if text and text.strip()])


def direct_replies(history):
    """Count a single visible answer per user turn, ignoring tool traffic and pushes."""
    awaiting = False
    replies = []
    for m in history:
        if m.role == "user":
            awaiting = True
        elif m.role == "assistant" and awaiting and not getattr(m, "tool_calls", None):
            awaiting = False
            # MiniChat's out-of-band messages carry a delivery timestamp.
            content = m.content
            if isinstance(content, str) and "<system_reminder>Current datetime:" in content:
                continue
            if body := _text(m):
                replies.append(body)
    return replies[-30:]


def older_context(messages):
    """Carry only constrained user preference/correction cues across the window."""
    cues = {}
    for m in messages:
        if m.role != "user":
            continue
        s = _text(m)
        if len(s) > 80 or re.search(r"如果|假如|他说|她说|[「」“”\"?？]", s):
            continue
        for key, item in (("重复", r"重复|重样|换个说法"), ("叮嘱", r"唠叨|叮嘱|总催"), ("安排", r"替我决定|替我安排")):
            if re.search(item, s) and re.search(r"别|不喜欢|不要|不想|不许|喜欢|可以", s):
                cues[key] = bool(re.search(r"别|不喜欢|不要|不想|不许", s))
    avoid = [key for key, value in cues.items() if value]
    return ("较早用户反馈，近期改口优先：尽量少" + "、".join(avoid) + "。") if avoid else ""


def prepare(event, run_context, *, meow=False):
    """Window just this agent invocation; keep leading instructions and complete turns."""
    getter = getattr(event, "get_extra", None)
    setter = getattr(event, "set_extra", None)
    if not getter or not setter or getter(_WINDOW, None) is not None:
        return
    messages = run_context.messages
    if not messages or messages[-1].role != "user":
        return
    end = len(messages) - 1
    start = next((i for i, m in enumerate(messages) if m.role != "system"), end)
    users = [i for i in range(start, end + 1) if messages[i].role == "user"]
    cutoff = users[-MAX_TURNS] if len(users) > MAX_TURNS else start
    raw = getattr(event, "message_str", "") or _text(messages[-1])
    previous = next((_text(m) for m in reversed(messages[cutoff:end]) if m.role == "user"), "")
    setter("_minichat_prior_action", bool(re.search(
        r"我(?:现在|刚刚|正)?(?:正在|在|正给|正帮)|我.{1,10}着呢|已经开始|我继续", previous
    )))
    samples = direct_replies(messages[max(start, end - 300):end])
    note = "".join((
        style_signal(samples),
        MEOW if meow and not protected("", raw) else "",
        intent_signal(raw.strip()),
        guidance(raw, messages[cutoff:end]),
        older_context(messages[max(start, end - 160):cutoff]),
    ))
    if note:
        from astrbot.core.agent.message import TextPart

        last = messages[-1]
        parts = [TextPart(text=last.content)] if isinstance(last.content, str) else list(last.content or [])
        parts.append(TextPart(text="[本轮表达提示] " + note).mark_as_temp())
        # A shallow copy keeps checkpoints and avoids modifying the saved user input.
        view = last.model_copy(update={"content": parts})
    else:
        view = messages[-1]
    if note or cutoff > start:
        setter(_WINDOW, (start, messages[start:cutoff], view, messages[-1]))
        run_context.messages = messages[:start] + messages[cutoff:end] + [view]


def restore(event, run_context):
    getter = getattr(event, "get_extra", None)
    saved = getter(_WINDOW, None) if getter else None
    if not saved:
        return
    start, prefix, view, original = saved
    messages = run_context.messages
    for i, item in enumerate(messages):
        if item is view:
            messages[i] = original
            break
    messages[start:start] = prefix
    event.set_extra(_WINDOW, None)
