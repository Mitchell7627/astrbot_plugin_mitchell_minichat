"""Private chat and outreach share expression features, never their samples."""

import re

# Keep generated cues independent of message text. Persist only these numeric flags.
_RHYTHM = (
    ("三行", r"^[^\n]+(?:\n[^\n]+){2}$", 65),
    ("那就开头", r"^那就", 30),
    ("", r"(?!)", 101),  # Retired bit 2. Never reinterpret saved earlier samples.
    ("结尾叮嘱", r"(?:^|\n)[^\n]*(?:记得|别(?!的|人)|不许|赶紧|不要)[^\n]*$", 40),
    ("揣测对方用意", r"(?:这|这么|就是|是想|看来|原来).{0,12}(?:想让|想要|有人|撒娇|在哄|陪着)", 20),
    ("点评对方的说法", r"(?:这(?:一)?声|这(?:两|三|几)个字|叫得这么|笑一声就|喊上了瘾)", 20),
    ("解释互动效果", r"(?:被.{0,6}这么|一句话就|这么一(?:说|叫|夸|亲)|听你这么|这下.{0,6}算是)", 20),
    ("顺势安排下一步", r"(?:坐着等|交给我|我来弄|先去.{0,12}再|(?:哥哥|你)先去)", 35),
    ("命令式收尾", r"(?:^|[，,。！!？?\n])\s*(?:别停|继续|就这样|再说一遍|过来)[喵~～。！!…\s]*$", 20),
)
_PATTERNS = tuple(re.compile(regex) for _, regex, _ in _RHYTHM)
_REQUEST = re.compile(
    r"为什么|怎么|为啥|什么(?:意思|用意|感觉|效果)|(?:帮|给)(?:我|哥哥)|提醒|建议|你觉得|你认为|"
    r"分析|解读|解释|举例|翻译|写(?:出|一|个|段)|复述|引用|模仿|猜猜|想吃什么|几点|[?？]|[吗么][呀啊喵~～]*$"
)
_LITERAL = re.compile(r'[「」“”『』"《》\x60]|(?:他说|她说|朋友说|台词|小说|剧本|原话)')
_SOCIAL = re.compile(
    r"(?<![a-z])mua+(?![a-z])|亲亲|抱抱|贴贴|摸摸头|想你|爱你|亲一下|好可爱|真可爱|好乖|"
    r"好喜欢你|笨笨|好累|想抱|呜呜|嘿嘿|宝宝|好想你|真好看|好漂亮", re.I
)
_REPLY_ONLY = re.compile(r"(?:好|嗯+|知道了|来啦|来了|行|对)[呀啊呢哦喵啦的~～！!\s]*")
# Only whole, dispensable commentary lines qualify. A simple expression of feeling is fine.
_NARRATION = re.compile(
    r"(?:(?:你|哥哥)?(?:这|就这)?(?:一|两|几)?句话就把(?:我的|人家的)?(?:困意|瞌睡|睡意)(?:都)?(?:哄|赶|吓)跑了"
    r"(?:[，,]挺划算)?|"
    r"(?:你|哥哥)?(?:叫声一声接一声|(?:叫|喊|说)得这么(?:软|轻|甜)|这么(?:叫|喊|说)(?:我|人家)?)"
    r"[，,]\s*(?:就|原来|看来)?(?:是|就是)想(?:要|让)?(?:有)?(?:人|我|人家)"
    r"(?:在旁边应|陪(?:着)?(?:你|哥哥)?(?:说话|聊天)?|哄(?:你|哥哥)|抱抱?(?:你|哥哥))|"
    r"这(?:一)?声(?:叫|喊|来|说)(?:得|的)(?:挺|真|倒是)?(?:轻|干脆|突然|短)|"
    r"(?:笑|嗯|哼)一声就把话收了(?:[，,]倒也干脆)?|"
    r"被(?:你|哥哥)?这么(?:叫|喊)着[，,]倒有点像在哄人|"
    r"(?:人家|我)?等了(?:半天|好久|[一二三四五六七八九十多\d]+分钟)[，,]就(?:换|等)来这[两三几]个字"
    r")[了呀呢啊哦喵吧~～。！？!?…\s]*"
)
_DEPENDENT = re.compile(r"^(?:所以|这样一来|这下|于是|难怪|也就是说|那就说明|才会|也难怪|果然)")
DIRECT = "直接和对方说话。亲昵和打趣可以只给反应，别逐句点评他说话的方式、替他解释动机或汇报这句话带来的效果。"
WISH = "问你想要什么时，说自己的愿望和感受。没听对方说已经开始，就别把愿望说成正在做的事，也不用补一句命令。"
MEOW = "日常私聊每个文字气泡用「喵」自然收尾，保留原文、引用、链接和代码。"
OUTREACH = "先分清愿望和正在做的事，别无缘无故催对方继续。主动开口时说你此刻想说的事。别评论对方上次说了几个字、推断他想要什么或给上次互动下结论。"


def features(text):
    return sum(1 << i for i, pattern in enumerate(_PATTERNS) if pattern.search(text.strip()))


def distribution(samples):
    flags = [x for x in samples if type(x) is int and 0 <= x < (1 << len(_RHYTHM))][-30:]
    size = len(flags)
    if size < 6:
        return ""
    signals = []
    for i, (label, _, percent) in enumerate(_RHYTHM):
        count = sum(bool(x & (1 << i)) for x in flags)
        if count * 100 >= size * percent:
            signals.append(f"{label}{count}次")
    if not signals:
        return ""
    return (
        f"近{size}次回复中" + "、".join(signals)
        + "。这些习惯最近偏多。想说的话说完就停，不必接着安排和叮嘱。对方指定的格式优先。"
    )


def outreach_samples(store, umo, cid, sent=None):
    if not cid:
        return []
    record = store.get(umo, "outreach_expression", {})
    values = record.get("values") if isinstance(record, dict) and record.get("cid") == cid else None
    values = list(values[-30:]) if isinstance(values, list) else []
    if sent:
        values = [*values, features(sent)][-30:]
        store.set(umo, "outreach_expression", {"cid": cid, "values": values})
    return values


_WISH = re.compile(r"想让.{0,10}(?:做|干|说|讲|听|怎|什么|啥)|(?:你|人家)想(?:要|做|听|玩|干)(?:点|些)?(?:什么|啥)")
_KEEP = re.compile(r"别停|继续|别停下|接着|就这样|过来|再说一遍|不停|不要停|正在|我在|一直在|我正|已经|刚才|刚刚|边.+边|[着中]呢|[我给帮].{0,8}着|翻译|复述|原样|原文|原话|引用|台词|解释|分析|代码|指令|命令|教程|步骤|提醒")
_TAIL = re.compile(r"(?:[，,。！!；;\n]|[ \t]+)\s*(别停|继续|就这样)[喵。！!~～…\s]*\Z")
_FEELING = re.compile(r"想让|想要|我想|还想|好想|想听|想再|喜欢|开心|好听|好舒服|好可爱|有点害羞|好开心")
_PROTECTED = re.compile(r"(?i)https?://|www\.|\w+@\w+\.\w+|(?:^|\n)\s*(?:>|/|#|[-*] |\d+[.、] )|[{}\[\]]|<[\w/]+>|(?:^|\s)\w+://")
_PLAIN_REQUEST = re.compile(r"原样|原文|照抄|复述|翻译|只(?:回|输出|发|说)|逐字|代码|命令行|别带喵|不要加喵|别加喵")


def protected(text, current=""):
    return bool(_LITERAL.search(text) or _PROTECTED.search(text) or _PLAIN_REQUEST.search(current))


def trim_command(text, current="", *, proactive=False):
    """Only drop a redundant closing command after an independent wish or reaction."""
    if ("摸摸头" in current and not protected(text, current)
            and not _LITERAL.search(current) and not _KEEP.search(current)
            and intent_signal(current) == DIRECT):
        rest = re.sub(r"^\s*(?:小手|手)?别停[呀啊哦喵~～…]*[。！!，,\n]+\s*", "", text)
        if rest != text and re.search(r"[\u3400-\u9fff]", rest) and not _DEPENDENT.match(rest):
            return rest, "command_tail"
    tail = _TAIL.search(text)
    if not tail or protected(text, current) or _LITERAL.search(current) or _KEEP.search(current):
        return text, None
    if not proactive and intent_signal(current) not in (DIRECT, WISH):
        return text, None
    body = text[:tail.start()].rstrip()
    if not _FEELING.search(body) or re.search(r"如果|要是|(?:我|你)说|(?:说|喊|叫|写|听|问|回答|答案|比如|例如|就是|不要|别|就)$", body):
        return text, None
    if re.search(r"我在|正在|一直在|(?:已经|还在).{0,8}(?:做|唱|说|讲|听)|还没说完|说到一半", body):
        return text, None
    if tail[1] == "就这样" and not _WISH.search(current):
        return text, None
    if text[tail.start()] in "。！!":
        body += text[tail.start()]
    return body, "command_tail"


_ENDING = re.compile(r"[，。、！？!?…~～.♡♥❤💕✨\ufe0f\U0001f300-\U0001faff\s]*\Z")


def protected_fragments(text):
    """Do not add a suffix inside links/quotes even if another splitter breaks them."""
    if not protected(text):
        return ()
    if "\x60\x60\x60" in text or re.search(r"[「“『][^」”』]*\n", text):
        return (text,)
    return tuple(line for line in text.splitlines() if protected(line))


def bubble(text, *, fragments=()):
    """Apply only at a real boundary, after cleanup and segment merges."""
    if any(text.strip() in line for line in fragments):
        return text
    if protected(text) or not re.search(r"[A-Za-z\u3400-\u9fff]", text):
        return text
    pos = _ENDING.search(text).start()
    body = text[:pos]
    if body.endswith("喵"):
        return re.sub("喵{2,}$", "喵", body) + text[pos:]
    return body + "喵" + text[pos:]


def intent_signal(current):
    text = current.strip()
    if _WISH.search(text) and not (_LITERAL.search(text) or _KEEP.search(text)):
        return WISH
    # “给哥哥摸摸头” can be an invitation, not a request for an explanation.
    if (re.fullmatch(r"(?:给哥哥|给我|让我|让哥哥)摸摸头[呀啊哦喵吧~～！!。]*", text.split("\n", 1)[0])
            and not _LITERAL.search(text) and not _KEEP.search(text)
            and not _REQUEST.search(text.partition("\n")[2])):
        return DIRECT
    if not text or _REQUEST.search(text) or _LITERAL.search(text):
        return ""
    if _SOCIAL.search(text):
        return DIRECT
    if _REPLY_ONLY.fullmatch(text):
        return "结合上句理解简短回应，不必再安排下一件事。"
    return ""


def trim_commentary(text, *, current="", proactive=False):
    if not proactive and intent_signal(current) in ("", WISH):
        return text, None
    if _LITERAL.search(text) or not text.strip():
        return text, None
    kept = []
    dropped = False
    dependent = False
    for line in text.splitlines():
        if _NARRATION.fullmatch(line.strip()):
            dropped = dependent = True
        elif dependent and _DEPENDENT.match(line.strip()):
            continue
        else:
            kept.append(line)
            if line.strip():
                dependent = False
    result = "\n".join(kept).strip()
    if not dropped or (not proactive and not re.search(r"[\w\u4e00-\u9fff]", result)):
        return text, None
    return result, "interaction_commentary"
