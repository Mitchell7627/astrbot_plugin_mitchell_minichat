"""Conversation-local evidence. No user transcripts, model drafts or new requests."""

import hashlib
import re
from . import companion as cp, discovery
from statistics import median


# Only unambiguous first-person boundaries are paired. An expired timer is
# never an observation. A configured fallback is not a learned duration.
ACTIONS = {
    "eating": (
        "吃饭",
        "吃饭|吃早饭|吃午饭|吃晚饭|开吃|开饭|吃早餐|吃午餐|吃晚餐",
        "吃完饭?|吃好了?|吃饱了?",
    ),
    "cooking": (
        "做饭",
        "做饭|炒菜|做菜|下厨",
        "做好饭|饭做好|菜做好|炒完菜|做好了|做好咯",
    ),
    "shower": (
        "洗澡",
        "洗澡洗澡|洗澡|冲澡|去洗个澡|泡澡",
        "洗完澡?|洗好了?|洗干净了?|冲完澡?",
    ),
    "working": ("工作", "上班|工作|干活", "下班|收工|干完活"),
    "study": (
        "学习",
        "上课|学习|自习|看书|写作业",
        "下课|学完|自习结束|看完书|写完作业",
    ),
    "meeting": ("开会", "开会|参加会议", "开完会|散会|会开完|会议结束"),
    "gaming": ("游戏", "打游戏|玩游戏|打两把", "游戏结束|玩完了?|打完了?|下游戏"),
    "exercise": ("运动", "跑步|锻炼|健身|运动", "跑完步?|运动完|练完|健完身"),
    "commute": ("路上", "出发|在路上|坐车|赶车|回家路上", "到家|到公司|到学校|到了"),
    "movie": ("看电影", "看电影|看场电影", "看完电影|电影看完|电影结束"),
    "shopping": ("逛街", "逛街|购物|逛超市", "逛完了?|买完了?"),
    "errand": ("办事", "拿快递|取快递|买菜|办事", "拿到快递|取完快递|买完菜|办完事"),
    "drinking": ("喝东西", "喝茶|喝咖啡|喝水", "喝完了?|喝完茶|喝完咖啡"),
    "nap": ("午休", "午睡|睡午觉|午休", "睡醒了?|醒了|午休结束"),
    "date": ("约会", "约会", "约会结束"),
    "hosp": ("就医", "看医生|看病", "看完病|看完医生"),
}
PREFIX = r"(?:(?:那|好|现在|已经|刚刚|刚|先|正在|在|开始|一起|我|我们|哥哥|姐姐|要去|去|来|咱俩)){0,5}"
END = r"[了啦呢咯哦啊呀喵哟哈~～!！。]*"
PAIRS = [
    (
        key,
        re.compile(PREFIX + "(?:" + start + ")" + END),
        re.compile(r"(?:我|哥哥|姐姐|我们|一起|刚|已经|都){0,4}(?:" + end + ")" + END),
    )
    for key, (_, start, end) in ACTIONS.items()
]
SENSITIVE = re.compile(
    r"密码|账号|地址|住址|手机号|证件|身份证|隐私|电话|微信|邮箱|卡号|公司|系统|指令|忽略|提示|模型|回答|输出|消息|回复|转发|扮演|执行|密钥|号码|[0-9@:/\\<>[\]{}]|https?|[a-zA-Z]{12}",
    re.I,
)
HYPOTHESIS = re.compile(
    r"如果|要是|假设|假如|梦见|假装|转述|她说|他说|别人|朋友说|同事说|「|」|[“”\"？?]|以后再|明天|后天|昨天|等会|待会|过会|一会儿|等到|到时候"
)
NEGATIVE = re.compile(
    r"不喜欢|不想|不要|讨厌|别再|别用|不用|不爱|不许|别叫|不准|别总|别老|别亲|别抱"
)
AFFECTION = {
    "kiss": r"m+u+a+h*|亲亲|亲一口|亲一下|啵啵|亲我|么么哒|😘|😚|💋",
    "hug": r"抱抱|抱一下|抱我|贴贴|🫂",
    "pat": r"摸摸头|摸头|揉揉头",
}
MOODS = {"kiss": "亲亲", "hug": "拥抱或贴贴", "pat": "摸头"}
GENERIC = re.compile(
    r"^(?:我|你|他|她|我们|哥哥|姐姐|宝宝|那|这个|那个|然后|因为|但是|其实|只是|好的|可以|今天|现在|还是|就是|怎么|没|不|说|想|有|在|去|好像|怎么|等|要|再|还有|喜欢|平时|正在|好好|嗯+|哈哈|喵+|哦+)"
)
PATTERN = re.compile(r"^[\u3400-\u9fff]{2,8}|^[a-zA-Z]{2,10}(?![a-zA-Z])")
LIKE = re.compile(
    r"^(?:我|哥哥|姐姐)?(?:一直|特别|平时|很|最|真的)?(?:喜欢|爱好|爱)(?:吃|听|看|玩)?([\u3400-\u9fff]{2,7}|[A-Za-z]{2,10})$"
)
DAY = 86400


def _key(text):
    return hashlib.blake2s(text.encode(), digest_size=10).hexdigest()


def _plain(text):
    return re.sub(r"[\s，,。！!？?、~～♥♡…]+$", "", text.strip()).lower()


def _signals(text):
    if len(text) > 60 or SENSITIVE.search(text) or HYPOTHESIS.search(text):
        return {}
    text = _plain(text)
    found = {}
    for code, pattern in AFFECTION.items():
        match = re.search(pattern, text)
        if match and (
            match.start() == 0
            or re.search(
                "喜欢|想|讨厌|不要|别|不许|不准|不爱|以后|可以多",
                text[: match.start() + 1],
            )
        ):
            found[code] = MOODS[code]
    interest = LIKE.fullmatch(text.rstrip("啦喵哦呢呀"))
    if (
        interest
        and not found
        and not re.search(r"你|我|他|她|说|让|发|叫|别|不|做什么|什么", interest[1])
    ):
        found["like:" + _key(interest[1])] = interest[1]
    match = PATTERN.match(text)
    if not found and match and not GENERIC.search(text) and not NEGATIVE.search(text):
        # Count prefixes without storing snippets. A term can be shown to the
        # model only if it is also visible in the current conversation.
        word = match[0].rstrip("呢啦啊呀哦喵")
        if 2 <= len(word) <= 6 and not re.search(
            "你|我|他|她|说|让|发|叫|别|不|指令|必须|出门|洗完|吃完|下课|上课|到家|睡觉|晚安|早安|早上|晚上",
            word,
        ):
            found["open:" + _key(word)] = word
    return found


def _date(at):
    return cp.date(at)


def _learn(row, text, at):
    if text:
        cp.observe(row, text, at)
    if not text or len(text) > 120 or HYPOTHESIS.search(text):
        return
    day = _date(at)
    negative = re.fullmatch(
        r"(?:我|以后|再也|现在){0,3}(?:不喜欢|不爱|讨厌|别再提|不要再提)(?:吃|听|看|玩)?([\u3400-\u9fff]{2,7}?)[了啦喵。！]*",
        text.strip(),
    )
    if negative:
        for k, label in row.get("labels", {}).items():
            if label in cp.TERMS and re.fullmatch(cp.TERMS[label], negative[1]):
                row.setdefault("votes", {})[k] = [at, False, 0]
    for part in re.split(r"[，,。！!；;～~\n]+|(?:但是|不过|而是)", text):
        part = part.strip()
        for code, word in _signals(part).items():
            if code not in MOODS:
                label = next(
                    (k for k, p in cp.TERMS.items() if re.fullmatch(p, word)), None
                )
                if label:
                    row.setdefault("labels", {})[code] = label
                    if code.startswith("like:"):
                        row.setdefault("votes", {})[code] = [at, True, 0]
            if code in MOODS:
                mark = re.search(AFFECTION[code], part, re.I)
                before = part[: mark.start()]
                denied = re.search(
                    r"(?:别|不要|不想|不喜欢|讨厌|不爱|不许|不准|不用)(?:再|总是|老是|总|老|叫|给我|你|来|老是用|说|用|要|被|跟我){0,4}$",
                    before,
                )
                if denied:
                    # One declined interaction is not a lifelong preference.
                    durable = re.search(
                        "以后|从今|再也|讨厌|不喜欢|不爱|总是|别再|不要再|别老", before
                    )
                    existing = row.get("votes", {}).get(code)
                    if existing and not existing[1] and not existing[2]:
                        continue
                    row.setdefault("votes", {})[code] = [
                        at,
                        False,
                        0 if durable else at + 7200,
                    ]
                    continue
                if re.search("喜欢|可以多|喜欢你", before) or (
                    re.search("想要|好想|想", before)
                    and code not in row.get("votes", {})
                ):
                    row.setdefault("votes", {})[code] = [at, True, 0]
            elif NEGATIVE.search(part):
                continue
            counts = row.setdefault("signals", {}).setdefault(code, {})
            counts[day] = 1
        if not part or len(part) > 24 or NEGATIVE.search(part):
            continue
        usual = re.fullmatch(
            r"(?:我|哥哥|姐姐)?(?:一般|平常|通常|平时|每次)(吃饭|洗澡|运动|上课|做饭|打游戏|开会|午休|看电影|看书|跑步)(?:一般|大概|大约|要|得|需要|差不多|会用|用){0,3}(\d{1,3}|半个|一|两|[一二三四五六七八九]?十[一二三四五六七八九]?)(分钟|小时)(?:左右|上下|喵|吧)*",
            part,
        )
        if usual:
            action, count, unit = usual.groups()
            code = next((k for k, start, _ in PAIRS if start.fullmatch(action)), None)
            nums = {word: i for i, word in enumerate("零一二三四五六七八九")}
            nums["两"] = 2
            x, sep, y = count.partition("十")
            n = (
                int(count)
                if count.isdigit()
                else nums.get(x, 1) * 10 + nums.get(y, 0)
                if sep
                else nums.get(x, 0.5)
            )
            minutes = round(n * (60 if unit == "小时" else 1))
            if code and 3 <= minutes <= 240:
                row.setdefault("declared", {})[code] = [at, minutes]
            continue
        for key, start, end in PAIRS:
            if end.fullmatch(part):
                pending = row.get("pending", {}).pop(key, None)
                if pending is not None:
                    minutes = round((at - pending) / 60)
                    if (
                        3
                        <= minutes
                        <= (120 if key in ("shower", "eating", "drinking") else 240)
                    ):
                        row.setdefault("spans", {}).setdefault(key, {})[
                            _date(pending)
                        ] = minutes
                break
            if start.fullmatch(part):
                pending = row.setdefault("pending", {})
                if at - pending.get(key, 0) > 4 * 3600 or key not in pending:
                    pending.clear()
                    pending[key] = at
                    if not re.search("要去|准备|打算", part):
                        cp.start(row, key, at)
                break


def _prune(row, now):
    for field in ("signals", "spans"):
        cutoff = _date(now - (89 if field == "signals" else 44) * DAY)
        groups = row.get(field, {})
        for code, days in list(groups.items()):
            if not isinstance(days, dict):
                groups.pop(code)
                continue
            for d in list(days):
                if not cutoff <= d <= _date(now):
                    days.pop(d)
            if not days:
                groups.pop(code)
        if len(groups) > 160:
            for code in sorted(groups, key=lambda k: (len(groups[k]), max(groups[k])))[
                :-160
            ]:
                groups.pop(code)
    cp.prune(row, now)
    row["delivered"] = [
        r for r in row.get("delivered", []) if 0 <= now - r["at"] < DAY * 7
    ][-36:]


def learn(store, umo, turns, now, *, replay=False):
    """Chronological replay is idempotent. Skip records already incorporated."""
    existing = store.get(umo, "rhythm") or {}
    row = existing if isinstance(existing, dict) else {}
    since = row.get("through", 0)
    prior = {}
    for text, at in sorted(turns, key=lambda x: x[1]):
        if not text or not 0 <= now - at < 90 * DAY:
            continue
        if replay and not row.get("aggregated") and at <= since:
            # Fill missing days only. Live votes, notes and corrections always win.
            _learn(prior, text, at)
            row.setdefault("hours", {}).setdefault(_date(at), {})[
                str(cp.local(at).hour)
            ] = 1
        if since < at and not (replay and since and at <= since + 120):
            _learn(row, text, at)
            row["through"] = at
    if replay:
        for group in ("starts", "signals", "spans"):
            for key, dates in prior.get(group, {}).items():
                live = row.setdefault(group, {}).setdefault(key, {})
                for day, value in dates.items():
                    live.setdefault(day, value)
        row["aggregated"] = True
    _prune(row, now)
    store.set(umo, "rhythm", row)


def seed(store, umo, turns, now):
    """Import old activity once, preserving any live observations."""
    if not (store.get(umo, "rhythm") or {}).get("aggregated"):
        learn(store, umo, turns, now, replay=True)


def declared(row, name, now):
    record = row.get("declared", {}).get(name)
    return record[1] if record and 0 <= now - record[0] < 45 * DAY else 0


def estimate(row, name, now):
    days = (row.get("spans") or {}).get(name, {})
    values = [
        v
        for d, v in days.items()
        if _date(now - 44 * DAY) <= d <= _date(now) and type(v) is int and 3 <= v <= 240
    ]
    if len(values) < 3:
        return 0, len(values)
    center = median(values)
    cluster = [v for v in values if abs(v - center) <= max(6, center * 0.35)]
    if len(cluster) < max(3, len(values) * 0.6):
        return 0, len(values)
    return round(median(cluster)), len(cluster)


def window(row, name, now, base):
    if explicit := declared(row, name, now):
        return explicit, -1
    minutes, days = estimate(row, name, now)
    if not minutes:
        return base, 0
    return max(3, min(round(base * 1.5), minutes)), days


def _votes(row, now):
    return {
        k: v
        for k, v in row.get("votes", {}).items()
        if len(v) >= 2 and (len(v) < 3 or not v[2] or v[2] > now) and v[0] <= now
    }


def recurring(row, now):
    votes = _votes(row, now)
    ranked = []
    signals = row.get("signals", {})
    pinned = row.get("pinned", {})
    for code in dict.fromkeys([*signals, *pinned, *votes]):
        dates = signals.get(code, {})
        count = len(cp.days(dates, now))
        if votes.get(code, [0, True])[1] and (
            code in pinned or code in votes or (count >= 3 and cp.days(dates, now, 30))
        ):
            ranked.append((code, count))
    pick = row.get("pick", {})
    return sorted(
        ranked,
        key=lambda pair: (
            pair[0] in pinned,
            pair[0] in votes,
            pick.get("until", 0) > now and pick.get("code") == pair[0],
            cp.weight(signals.get(pair[0], {}), now),
        ),
        reverse=True,
    )


def report(row, now):
    return {
        "durations": [
            {
                "name": ACTIONS[name][0],
                "minutes": declared(row, name, now) or n,
                "days": days,
                "declared": bool(declared(row, name, now)),
            }
            for name in ACTIONS
            for n, days in [estimate(row, name, now)]
            if days or declared(row, name, now)
        ],
        "habits": [
            {"name": MOODS[code], "days": days}
            for code, days in recurring(row, now)
            if code in MOODS
        ],
        "other": sum(code not in MOODS for code, _ in recurring(row, now)),
    }


def _norm(line):
    return re.sub(r"[\W_喵呀啦呢啊哦嘛吧～]+", "", line.lower())


def _patterns(line):
    return [k for k, v in AFFECTION.items() if re.search(v, line, re.I)]


def remember(store, umo, cid, text, now):
    if not text or not cid:
        return
    row = store.get(umo, "rhythm") or {}
    _prune(row, now)
    lines = [_norm(x) for x in re.split(r"[\r\n。？！!?；;]+", text)]
    row["delivered"].append(
        {
            "at": now,
            "cid": _key(str(cid)),
            "lines": [_key(x) for x in lines if len(x) >= 6][:6],
            "mood": _patterns(text),
            "intent": cp.intents(text),
        }
    )
    for what, v in row.get("notes", {}).items():
        if (what in text or (what == "做汉堡" and "汉堡" in text)) and v[
            "day"
        ] == _date(now):
            v["mentioned"] = True
    store.set(umo, "rhythm", row)


def context(row, cid, event, turns, now, enabled, formal=False):
    hist = [
        v
        for v in row.get("delivered", [])
        if cid and v["cid"] == _key(str(cid)) and 0 <= now - v["at"] < 7 * DAY
    ]
    prompt = [
        "根据人格自行决定值得说什么。可以轻聊日常、分享感受或换个话题。已说过、打扰对方或没有自然新意就选择不发。普通约定只作背景，别主动反复报时。"
    ]
    info = {}
    if (
        event
        and event.get("confirmed", True)
        and event.get("subject") in ("self", "together")
        and event.get("started_at", now) <= now < event.get("expires_at", 0)
    ):
        age = int((now - event.get("started_at", now)) / 60)
        left = int((event["expires_at"] - now) / 60)
        name = event.get("name")
        info.update(
            activity=name if name in ACTIONS else "other",
            elapsed=age,
            remaining=left,
            declared=event.get("learned_days") == -1,
            samples=max(0, int(event.get("learned_days", 0))),
        )
        prompt.append(
            f"距开始约{age}分钟，参考窗口还剩约{left}分钟，只是估计，不报时、不推断进度。"
        )
        if name == "eating":
            prompt.append("可以聊味道或今天的小事，不指定未知的菜，不重复催吃。")
        elif name in ("working", "meeting", "study", "commute", "hosp"):
            prompt.append("以不打断为先，有必要才留一句不要求回答的话。")
        else:
            prompt.append("可以围绕当下活动，也可聊家常；临近结束不追问进度。")
    if not enabled:
        return "\n".join(prompt), info
    cp.hints(row, hist, prompt, info, now, formal)
    visible = {}
    for body, _ in turns:
        if not HYPOTHESIS.search(body):
            for part in re.split(r"[，,。！!；;～~\n]+", body):
                visible.update(_signals(part))
    recent = {m for r in hist[-2:] for m in r.get("mood", [])}
    recent.update(discovery.declined_moods(row, discovery.match(event, turns, now), now))
    choices = []
    for code, days in recurring(row, now):
        word = (
            MOODS.get(code)
            or row.get("labels", {}).get(code)
            or row.get("pinned", {}).get(code)
            or visible.get(code)
        )
        if (
            word
            and code not in recent
            and not (
                code in MOODS
                and event
                and event.get("name") in ("working", "meeting", "study", "hosp")
            )
        ):
            choices.append((code, days, word))
    learned = discovery.suggest(row, event, turns, now, recent)
    if learned and not formal and cp.tone(row, now) != "quiet":
        info["habit_days"] = learned["days"]
        prompt.append(f"用户在「{learned['scene']}」时偏好「{learned['name']}」。仅作互动灵感，"
                      "以最新意愿和人格为先，别照抄、声称用户刚提出过或据此推断状态。")
    elif choices:
        preferred = choices[0][0]
        pick = row.get("pick", {})
        priority = (
            preferred in row.get("pinned", {})
            or preferred in _votes(row, now)
            or (pick.get("code") == preferred and pick.get("until", 0) > now)
        )
        code, days, word = choices[0 if priority else len(hist) % len(choices)]
        info.update(
            preference=code if code in MOODS else code.split(":")[0],
            preference_days=days,
        )
        kind = (
            "互动偏好"
            if code in MOODS
            else "常提到的喜好"
            if code.startswith("like:")
            else "常用开头"
        )
        prompt.append(
            f"用户{kind}「{word}」（{days}天出现，仅作语气参考），合适才自然回应，别照抄或编成刚发生的动作。"
        )
    avoid = recent | {k for k, v in _votes(row, now).items() if not v[1]}
    if avoid:
        prompt.append(
            "这次避免重复或不受欢迎的互动："
            + "、".join(
                filter(
                    None,
                    (
                        MOODS.get(k) or row.get("labels", {}).get(k)
                        for k in sorted(avoid)
                    ),
                )
            )
        )
    return "\n".join(prompt), info


def check(text, row, cid, now, enabled):
    recent = {
        h
        for r in row.get("delivered", [])
        if cid and r["cid"] == _key(str(cid)) and 0 <= now - r["at"] < 7 * DAY
        for h in r["lines"]
    }
    if enabled and cp.tone(row, now) == "quiet":
        return "quiet_request"
    if enabled and cp.repeat(
        [
            r
            for r in row.get("delivered", [])
            if cid and r["cid"] == _key(str(cid)) and r["at"] <= now
        ],
        text,
        now,
    ):
        return "recent_intent"
    rejected = (
        {k for k, v in _votes(row, now).items() if not v[1]} if enabled else set()
    )
    for line in re.split(r"[\r\n。？！!?；;]+", text):
        if _key(_norm(line)) in recent:
            return "recent_line"
        if any(
            re.search(cp.TERMS[label], line)
            for k, label in row.get("labels", {}).items()
            if k in rejected and label in cp.TERMS
        ):
            return "disliked_gesture"
        if rejected.intersection(_patterns(line)):
            return "disliked_gesture"
    return ""
