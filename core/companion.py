"""Bounded, conversation-local routine evidence. Never use a pattern as current state."""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from statistics import median

HK = timezone(timedelta(hours=8))
DAY = 86400
MODES = {"basic": 0, "smart": 1, "deep": 3}
TONE = {
    "rest": "最近说累了，温柔些，不催进度",
    "quiet": "想安静，先不打扰",
    "comfort": "希望被安慰，少提问",
    "play": "想玩闹，允许轻松打趣",
}
INTENTS = {
    "status": r"(?:在|忙着|又|偷偷|这会儿|现在|正)(?:忙|偷)?(?:干嘛|干啥|做什么|做啥|忙什么|忙啥)|忙什么呢",
    "miss": r"想你了|想哥哥了|有没有想我|想我了没",
    "report": r"记得告诉我|记得跟我说|跟我说一声|记得报个平安",
}
PLANS = (
    "做汉堡",
    "包饺子",
    "吃火锅",
    "看电影",
    "考试",
    "面试",
    "答辩",
    "演出",
    "比赛",
    "去旅行",
    "交作业",
    "体检",
    "开会",
    "取快递",
    "看演唱会",
)
PLAN = re.compile(
    r"^(?:我|哥哥|我们)?(今天|明天|后天)(?:早上|上午|中午|下午|晚上)?(?:我|我们|哥哥)?(?:还要|打算|准备|计划|要去|会去|一起|要|去|有个|有场|有){0,3}("
    + "|".join(PLANS)
    + r")[哦啦啊呀喵呢了]*(?:[，,\n ]+一起(?:吃|去|玩|看)[吧哦喵呀]*)?[！!。~～]*$"
)
# Only category names, never arbitrary transcript fragments, outlive the conversation.
TERMS = {
    "甜食": "甜点|蛋糕|糖果|布丁|甜品|冰淇淋",
    "音乐": "音乐|唱歌|歌单|吉他",
    "星空": "星星|星空|月亮",
    "电影": "电影|影院",
    "小动物": "猫咪|小猫|小狗|狗狗|猫猫",
    "游戏": "游戏|打两把",
    "美食": "火锅|饺子|汉堡|美食|烤肉",
    "散步": "散步|逛街",
    "阅读": "看书|小说|读书",
    "旅行": "旅行|旅游",
    "打趣": "笨蛋|小笨蛋|坏蛋",
    "撒娇": "撒娇|蹭蹭|黏黏",
}


def local(at):
    return datetime.fromtimestamp(at, HK)


def date(at):
    return local(at).date().isoformat()


def days(values, now, n=90):
    start, end = date(now - (n - 1) * DAY), date(now)
    return {d: v for d, v in values.items() if start <= d <= end}


def weight(values, now):
    return sum(
        4 if d >= date(now - 6 * DAY) else 2 if d >= date(now - 29 * DAY) else 1
        for d in days(values, now)
    )


def observe(row, text, at):
    day = date(at)
    row.setdefault("hours", {}).setdefault(day, {})[str(local(at).hour)] = 1
    if len(text) > 80 or re.search(
        r'["“”「」？?]|如果|假如|要是|他说|她说|转述|朋友说|开玩笑|不一定|据说', text
    ):
        return
    text = text.strip()
    notes = row.setdefault("notes", {})
    if match := PLAN.fullmatch(text):
        when, what = match.groups()
        target = date(at + ("今天", "明天", "后天").index(when) * DAY)
        if notes.get(what, {}).get("day") != target:
            notes[what] = {"day": target, "at": at, "mentioned": False}
    for what in list(notes):
        mentioned_day = next(
            (
                date(at + i * DAY)
                for i, d in enumerate(("今天", "明天", "后天"))
                if d in text
            ),
            None,
        )
        if mentioned_day and mentioned_day != notes[what]["day"]:
            continue
        if re.fullmatch(
            r"(?:我|那个|明天|今天|后天|下午|晚上|的|不|取消|不用|不去|不再|先|要|别){0,6}"
            + what
            + r"(?:取消了?|结束了?|做完了?|改天了?|不去了?|不做了?|算了|好了|了|啦)[喵哦呢。！]*",
            text,
        ) and re.search("取消|结束|完了|改天|不去|不做|算了|好了|不.+了", text):
            notes.pop(what)
        elif notes[what]["day"] == day and re.fullmatch(
            r"(?:我|刚|已经){0,3}" + what[0] + "完" + what[1:] + r"了?[喵哦啦。！]*",
            text,
        ):
            notes.pop(what)
    if re.search("明天|后天|以前|昨天|下次|之前", text):
        return
    if re.fullmatch(
        r"(?:我|现在|今天|有点|很|好|真的|先|想|太|让我|最|特别|已经)*(累了?|想静静|静一静|别打扰我|别来找我|想一个人待着|难过|不开心|求安慰|想撒娇|想玩|没事了|好多了|可以聊了|休息好了)[吧哦喵啦呢。！!]*",
        text,
    ):
        code = (
            "quiet"
            if re.search("静|别|一个人", text)
            else "rest"
            if "累" in text
            else "comfort"
            if re.search("难过|不开心|安慰", text)
            else "play"
            if re.search("玩|撒娇", text)
            else ""
        )
        row["tone"] = [code, at, at + 7200]
    for code, pattern in (("wake", r"起床了?|睡醒了"), ("sleep", r"睡了|去睡觉了")):
        if re.fullmatch(r"(?:我|哥哥)?(?:" + pattern + r")[哦喵啦咯。！!]*", text):
            start(row, code, at)


def start(row, key, at):
    stamp = local(at)
    row.setdefault("starts", {}).setdefault(key, {}).setdefault(
        date(at), stamp.hour * 60 + stamp.minute
    )


def prune(row, now):
    row["hours"] = days(row.get("hours", {}), now)
    row["starts"] = {
        k: days(v, now) for k, v in row.get("starts", {}).items() if days(v, now)
    }
    row["notes"] = {
        k: v
        for k, v in row.get("notes", {}).items()
        if k in PLANS and date(now) <= v["day"] <= date(now + 2 * DAY)
    }
    row["labels"] = {
        k: v
        for k, v in row.get("labels", {}).items()
        if (k in row.get("signals", {}) or k in row.get("votes", {})) and v in TERMS
    }
    if not tone(row, now):
        row.pop("tone", None)
    if row.get("pick", {}).get("until", 0) <= now:
        row.pop("pick", None)


def tone(row, now):
    key, at, end = row.get("tone", ["", 0, 0])
    return key if key in TONE and at <= now < end else ""


def cluster(values, now):
    dates = days(values, now)
    if not dates:
        return "", 0

    def offset(a, b):
        return (a - b + 720) % 1440 - 720

    center = max(
        dates.values(),
        key=lambda c: weight(
            {d: t for d, t in dates.items() if abs(offset(t, c)) <= 45}, now
        ),
    )
    group = {d: t for d, t in dates.items() if abs(offset(t, center)) <= 45}
    if (
        len(group) < 3
        or weight(group, now) < weight(dates, now) * 0.6
        or max(group) < date(now - 29 * DAY)
    ):
        return "", len(dates)
    result = round(center + median(offset(t, center) for t in group.values())) % 1440
    return f"{result // 60:02}:{result % 60:02}", len(group)


def timing(row, now):
    if tone(row, now) == "quiet":
        return "quiet"
    stamp = local(now)
    history = {
        d: h for d, h in days(row.get("hours", {}), now, 30).items() if d < date(now)
    }
    peers = {
        d: h
        for d, h in history.items()
        if (datetime.fromisoformat(d).weekday() < 5) == (stamp.weekday() < 5)
    }
    sample = peers if len(peers) >= 5 else history
    if len(sample) < 5 or max(sample) < date(now - 7 * DAY):
        return ""
    active = sum(str(stamp.hour) in h for h in sample.values())
    return "often" if active >= 0.6 * len(sample) else "rare" if not active else ""


def adjust(row, now, minutes, lo, hi, unanswered):
    pace = timing(row, now)
    if not row.get("adapt") or not pace or minutes < lo or minutes > hi:
        return minutes
    factor = 1.20 if pace in ("rare", "quiet") else 1 if unanswered else 0.90
    return min(hi, max(lo, minutes * factor))


def intents(text):
    if re.search(r'["“”「」]|如果|要是|刚才问|别问|不是问', text):
        return []
    return [k for k, p in INTENTS.items() if re.search(p, text)]


def repeat(hist, text, now):
    return bool(
        hist
        and now - hist[-1]["at"] < 3 * 3600
        and "status" in hist[-1].get("intent", [])
        and "status" in intents(text)
    )


def hints(row, hist, prompt, info, now, formal):
    pace = timing(row, now)
    if pace:
        info["pace"] = pace
    if mood := tone(row, now):
        info["tone"] = mood
        prompt.append(TONE[mood] + "。仅作语气参考，不复述或猜测现状。")
    if hist and now - hist[-1]["at"] < DAY and hist[-1].get("intent"):
        prompt.append(
            "最近已经"
            + "、".join(
                {"status": "问过在做什么", "miss": "表达过想念", "report": "问过行程"}[
                    k
                ]
                for k in hist[-1]["intent"]
            )
            + "，别换词再问。"
        )
    if (
        not formal
        and not mood
        and not info.get("activity")
        and 6 <= local(now).hour < 23
    ):
        for what, v in reversed(list(row.get("notes", {}).items())):
            if what in PLANS and v["day"] == date(now) and not v["mentioned"]:
                prompt.append(
                    "用户曾说今天有「"
                    + what
                    + "」的打算。仅在话题自然时轻轻提起一次，不催促、不推断已开始或完成。"
                )
                info["note"] = True
                break


def candidates(row, now, moods, rank):
    options = []
    for k, n in rank:
        if (
            k not in moods
            or n < 3
            or k in row.get("pinned", {})
            or k in row.get("votes", {})
        ):
            continue
        if days(row["signals"][k], now, 7):
            options.append(
                (
                    k,
                    {
                        "互动": moods[k],
                        "近七天": len(days(row["signals"][k], now, 7)),
                        "近三十天": len(days(row["signals"][k], now, 30)),
                        "近期用过": any(
                            k in r.get("mood", [])
                            for r in row.get("delivered", [])[-2:]
                        ),
                    },
                )
            )
    return options


def quota(row, now, options):
    used = row.get("budget", {})
    count = used.get("n", 0) if used.get("day") == date(now) else 0
    return (
        len(options) >= 2
        and count < MODES.get(row.get("mode", "basic"), 0)
        and used.get("fingerprint") != fingerprint(options)
        and now - used.get("at", 0) >= 4 * 3600
    )


def fingerprint(options):
    return hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()


def reserve(row, now, options):
    used = row.get("budget", {})
    n = used.get("n", 0) if used.get("day") == date(now) else 0
    row["budget"] = {
        "day": date(now),
        "n": n + 1,
        "at": now,
        "fingerprint": fingerprint(options),
    }


def select(raw, options):
    try:
        i = json.loads(raw.strip())
        return options[i][0] if type(i) is int and 0 <= i < len(options) else None
    except (ValueError, TypeError, RecursionError):
        return None


def view(row, now, moods, actions, votes):
    items = []
    for k in dict.fromkeys([*moods, *row.get("labels", {}), *row.get("pinned", {})]):
        name = (
            moods.get(k) or row.get("labels", {}).get(k) or row.get("pinned", {}).get(k)
        )
        if name not in (*moods.values(), *TERMS):
            continue
        values = row.get("signals", {}).get(k, {})
        items.append(
            dict(
                key=k,
                name=name,
                days=len(days(values, now)),
                week=len(days(values, now, 7)),
                month=len(days(values, now, 30)),
                last=max(days(values, now), default=""),
                pinned=k in row.get("pinned", {}),
                vote=("avoid" if not votes[k][1] else "like") if k in votes else "",
            )
        )
    clocks = []
    for k, v in row.get("starts", {}).items():
        name = (
            actions[k][0] if k in actions else {"sleep": "睡下", "wake": "起床"}.get(k)
        )
        if name and days(v, now):
            clock, count = cluster(v, now)
            clocks.append(
                dict(key=k, name=name, time=clock, days=count, last=max(days(v, now)))
            )
    return dict(
        mode=row.get("mode", "basic"),
        adapt=bool(row.get("adapt")),
        tone=tone(row, now),
        pace=timing(row, now),
        samples=len(days(row.get("hours", {}), now, 30)),
        items=items,
        clocks=clocks,
        notes=[
            dict(key=k, day=v["day"], mentioned=v["mentioned"])
            for k, v in row.get("notes", {}).items()
            if k in PLANS and date(now) <= v["day"] <= date(now + 2 * DAY)
        ],
        used=row["budget"]["n"] if row.get("budget", {}).get("day") == date(now) else 0,
    )


def edit(row, change, now, moods, actions, votes):
    if (
        not isinstance(change, dict)
        or set(change) != {"action", "key"}
        or not all(isinstance(v, str) for v in change.values())
    ):
        raise ValueError("请检查习惯设置")
    op, key = change["action"], change["key"]
    allowed = {
        v["key"]: v["name"] for v in view(row, now, moods, actions, votes)["items"]
    }
    if op == "mode" and key in MODES:
        row["mode"] = key
    elif op == "adapt" and key in ("on", "off"):
        row["adapt"] = key == "on"
    elif op == "forget_note" and key in row.get("notes", {}):
        del row["notes"][key]
    elif op == "forget_clock" and key in (*actions, "wake", "sleep"):
        for field in ("starts", "pending", "spans", "declared"):
            row.get(field, {}).pop(key, None)
    elif op == "clear" and key == "all":
        keep = {k: row[k] for k in ("mode", "budget", "adapt", "delivered") if k in row}
        row.clear()
        row.update(**keep, through=now)
    elif op == "tone" and key == "clear":
        row.pop("tone", None)
    elif key in allowed and op in ("pin", "unpin", "avoid", "like", "auto", "forget"):
        if op == "pin":
            row.setdefault("pinned", {})[key] = allowed[key]
        elif op == "unpin":
            row.get("pinned", {}).pop(key, None)
        elif op in ("avoid", "like"):
            row.setdefault("votes", {})[key] = [now, op == "like", 0]
        else:
            for field in (
                ("votes", "signals", "labels", "pinned")
                if op == "forget"
                else ("votes",)
            ):
                row.get(field, {}).pop(key, None)
    else:
        raise ValueError("习惯已变化，请刷新后再试")
    row.pop("pick", None)
