"""Per-conversation contextual preferences. Only positive-list fragments leave this module."""

import json
import re
from datetime import datetime, timezone

from .wall_time import epoch
from . import companion as cp

# Only rebuild fragments from a small grammar. Never redact a whole transcript by
# replacing known identifiers: an unknown name or instruction would survive.
SCENES = {
    "睡前": "晚安|睡前|睡觉前|准备睡觉|准备睡了|要睡觉了|要睡了|上床了",
    "起床后": "早安|刚醒|刚起床|起床了|睡醒了",
    "下班后": "下班了|刚下班|刚收工",
    "到家后": "刚到家了?|到家了",
    "游戏失利": "游戏输了|打游戏输了|又输了这局|排位输了|刚输了一局",
    "画完画": "刚画完画|画完画了",
    "吃饭": "吃饭啦|吃饭咯|开饭了|开始吃饭|在吃饭|正在吃饭|开吃了|在吃(?:早|午|晚)(?:餐|饭)",
    "做饭": "在做饭|在做菜|在下厨",
    "休息": "在休息|刚忙完|休息一下",
    "游戏": "在打游戏|在玩游戏",
    "阅读": "在看书|在读书",
    "路上": "在回家路上|在路上|在坐车",
    "运动后": "跑完步了|刚运动完|刚健完身",
    "喝茶": "在喝茶|在泡茶",
    "想放松": "有点累|今天好累|好累|累了",
}
EVENTS = {"eating": "吃饭", "cooking": "做饭", "gaming": "游戏", "commute": "路上"}
GESTURES = {"亲亲": "kiss", "抱抱": "hug", "摸头": "pat"}
_VARIANTS = {
    "亲亲": "mua+|么么哒|亲一口|亲亲|亲一下|亲我一下",
    "抱抱": "贴贴|抱抱|抱一下|抱紧|抱一抱",
    "摸头": "摸摸头|摸头",
    "哄哄": "哄哄|哄一下|哄一哄",
    "安慰": "安慰一下|安慰",
    "夸夸": "夸夸|夸一下",
    "陪伴": "陪陪|陪一会儿?",
    "唱歌": "唱歌|唱首歌|唱一首歌|唱个歌",
    "撒娇": "撒个娇|撒娇",
    "打趣": "逗逗|开个玩笑",
    "击掌": "击掌",
    "加油": "加油|打气|鼓鼓劲",
}
_ACTIVITY = re.compile(
    r"(讲|说|聊聊|聊|分享|推荐|读|念|唱|听|玩|猜|看|讨论|复盘|一起做|一起画)"
    r"(?:个|一个|点|一下|首|一首|段|一段|一些|一则|一篇|本|一本)?"
    r"((?:今天的|最近的|开心的|有趣的|轻松的|睡前|日常|好听的|搞笑的|温柔的|可爱的|治愈的)?"
    r"(?:趣事|小事|日常|新鲜事|家常|心事|美食|菜谱|口味|晚餐|电影|书|新书|小说|故事|小故事|童话|笑话|冷笑话|"
    r"谜语|脑筋急转弯|诗|诗歌|歌|音乐|儿歌|摇篮曲|动漫|动画|游戏|小游戏|战绩|绘画|画|小猫|小狗|猫猫|星星|风景|照片))"
)
_END = r"[了啦呀啊哦嘛呢喵哟哈~～!！。]*"
_SCENE = [
    (name, re.compile(r"(?:我|现在我|我现在)?(?:" + pattern + r")" + _END))
    for name, pattern in SCENES.items()
]
_REQUEST = re.compile(
    r"(?:我)?(?P<no>(?:以后|今天|现在)?(?:不要|别|不用|不喜欢|不想|不需要)(?:再)?)?"
    r"(?P<yes>还是喜欢听|还是喜欢|又想要|喜欢|还是想要|想让|希望|想要|想听|想|要|听)?"
    r"(?:你|再)?(?:给我|帮我|陪我|和我|跟我|来个|来点|来|一起)?(.+?)" + _END,
    re.I,
)
_STOP = re.compile(
    r"吃完|睡醒|起床|回来了|到家|不在|不睡|不吃|没在|不是|别再|结束|算了|再说|改天|不想|不用|先别|搞错|别提|忙完"
)
_META = re.compile(
    r"<system_reminder>(?:User ID: [^\n<>]+\n)?Current datetime: "
    r"(\d{4}-\d\d-\d\d \d\d:\d\d(?::\d\d)?)(?: \((HKT|CST|UTC)\))?"
    r"(?:, Weekday: ([A-Za-z]+))?</system_reminder>"
)


def _stamp(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return datetime.fromtimestamp(
            value / 1000 if value >= 1e12 else value, cp.HK
        ).timestamp()
    dt = datetime.fromisoformat(str(value))
    if not dt.tzinfo:
        raise ValueError
    return dt.timestamp()


def trusted(item, now):
    """A pasted inline clock alone cannot date a turn. Accept structured metadata."""
    if (
        not isinstance(item, dict)
        or item.get("role") != "user"
        or item.get("tool_calls")
    ):
        return
    content = item.get("content")
    if isinstance(content, list):
        # AstrBot may append plugin memory with _no_save. Never inspect it as user speech.
        content = [
            p for p in content if not (isinstance(p, dict) and p.get("_no_save"))
        ]
        if not 1 <= len(content) <= 2 or any(
            not isinstance(p, dict)
            or p.get("type") != "text"
            or not isinstance(p.get("text"), str)
            for p in content
        ):
            return
        parts = [p["text"].strip() for p in content]
    elif isinstance(content, str):
        parts = [content.strip()]
    else:
        return
    try:
        times = [
            _stamp(item[k])
            for k in ("timestamp", "created_at", "time")
            if item.get(k) is not None
        ]
        if len(parts) == 1 and times and "<system_reminder>" in parts[0]:
            parts = parts[0].split("<system_reminder>", 1)
            parts[1] = "<system_reminder>" + parts[1]
        if len(parts) == 2:
            match = _META.fullmatch(parts[1])
            if not match:
                return
            s, zone, day = match.groups()
            dt = datetime.fromisoformat(s).replace(
                tzinfo=timezone.utc if zone == "UTC" else cp.HK
            )
            if (
                day
                and day
                != (
                    "Monday",
                    "Tuesday",
                    "Wednesday",
                    "Thursday",
                    "Friday",
                    "Saturday",
                    "Sunday",
                )[dt.weekday()]
            ):
                return
            if not times and not (zone and day):
                return
            if (
                len(s) == 16
                and times
                and all(int(t // 60) == int(dt.timestamp() // 60) for t in times)
            ):
                pass
            else:
                times.append(dt.timestamp())
        if (
            not times
            or max(times) - min(times) >= 1
            or not 0 <= now - max(times) < 14 * cp.DAY
        ):
            return
        if cp.date(min(times)) < cp.date(now - 13 * cp.DAY):
            return
        body = parts[0].strip()
        if body and "<" not in body and "Current datetime" not in body:
            return body, max(times)
    except (ValueError, OverflowError, TypeError, OSError):
        return


def _scene(text):
    if label := next((name for name, rx in _SCENE if rx.fullmatch(text)), ""):
        return label
    hit = re.fullmatch(
        r"(?:我)?(正在|在|刚刚|刚)(画画|听歌|听音乐|写完作业|写作业|写代码|跑步|散步|看电影|追剧|看动漫|喝咖啡|练琴|弹琴|洗完澡|打完游戏|吃完饭|上完课|做完饭|睡醒)"
        + _END,
        text,
    )
    if hit:
        return ("刚" if hit[1].startswith("刚") else "在") + hit[2]
    return ""


def _preference(text):
    match = _REQUEST.fullmatch(text)
    if not match:
        return
    no, yes, phrase = match.groups()
    for name, rule in _VARIANTS.items():
        if re.fullmatch("(?:" + rule + ")(?:我)?", phrase, re.I):
            return (
                name,
                not no,
                yes in ("还是喜欢听", "还是喜欢", "又想要", "喜欢", "还是想要"),
            )
    if hit := _ACTIVITY.fullmatch(phrase):
        verb, noun = hit.groups()
        if verb in ("听", "看", "玩") and not (
            no or yes or text.startswith(("陪我", "我们", "一起"))
        ):
            return
        return (
            ("聊" if verb == "聊聊" else verb) + noun,
            not no,
            yes in ("还是喜欢听", "还是喜欢", "又想要", "喜欢", "还是想要"),
        )


def _parts(text):
    if (
        not isinstance(text, str)
        or len(text) > 64
        or re.search(r"[^一-龥mMuUaA,，。！!~～ \n]", text)
    ):
        return []
    parts = [s for s in re.split(r"[，,。！! \n]+", text.strip()) if s]
    if len(parts) == 1:
        # No comma is required in "我睡前想听你讲故事".
        value = parts[0]
        for cut in range(2, min(12, len(value))):
            if _scene(value[:cut]) and _preference(value[cut:]):
                return [value[:cut], value[cut:]]
    return parts


def observe(row, text, at):
    data = row.setdefault("discovery", {})
    if at <= data.get("floor", 0):
        return
    prior = data.pop("recent", None)
    parts = _parts(text)
    if not 1 <= len(parts) <= 2:
        return
    scene = _scene(parts[0])
    if scene and len(parts) == 1:
        data["recent"] = [at, scene]
        return
    if not scene and (
        len(parts) != 1
        or re.search(r"假如|假设|如果|他说|她说|比如|朋友|以后想|明天", text)
    ):
        return
    pref = _preference(parts[-1])
    if not pref:
        return
    name, positive, reversal = pref
    if not positive and re.search(r"以后|再也", parts[-1]) and not scene:
        prior = None
    if (
        not scene
        and prior
        and 0 <= at - prior[0] <= 300
        and cp.date(at) == cp.date(prior[0])
    ):
        scene = prior[1]
    day = cp.date(at)
    records = data.setdefault("items", {})
    key = scene + "·" + name
    if key not in records and len(records) >= 96:
        removable = [
            k for k, v in records.items() if not v.get("vote") and not v.get("stop")
        ]
        if not removable:
            return
        del records[min(removable, key=lambda k: max(records[k]["days"]))]
    item = records.setdefault(key, {"days": {}})
    item["days"][day] = int(positive)
    if not positive:
        if re.search(r"今天|现在|这次", parts[-1]):
            item["pause"] = day
            return
        item["stop"] = True
        item.pop("adopt", None)
        if item.get("vote") == "like":
            item.pop("vote")
    elif reversal:
        item.pop("pause", None)
        item.pop("stop", None)
        if item.get("vote") == "avoid":
            item.pop("vote")


def prune(row, now):
    data = row.get("discovery", {})
    records = data.get("items", {})
    cutoff = cp.date(now - 44 * cp.DAY)
    for k, v in list(records.items()):
        v["days"] = {d: t for d, t in v["days"].items() if cutoff <= d <= cp.date(now)}
        if not v["days"] and not (v.get("vote") or v.get("stop")):
            del records[k]


def bootstrap(row, history, now):
    data = row.setdefault("discovery", {})
    if data.get("ready"):
        return
    data["ready"] = True
    if data.get("floor"):
        return
    # Never reintroduce a gesture from old builds without a known forget boundary.
    turns = [v for item in history[-3000:] if (v := trusted(item, now))]
    old = {}
    for body, at in sorted(turns, key=lambda v: v[1]):
        observe(old, body, at)
    records = data.setdefault("items", {})
    for key, v in old.get("discovery", {}).get("items", {}).items():
        code = GESTURES.get(key.split("·")[1])
        if code:
            known = row.get("signals", {}).get(code, {})
            v["days"] = {d: s for d, s in v["days"].items() if d in known}
        if not v["days"] or len(records) >= 96:
            continue
        if key in records:
            records[key]["days"] = {**v["days"], **records[key]["days"]}
        else:
            records[key] = v
    prune(row, now)


def _denied(v, day):
    return v.get("stop") or v.get("vote") == "avoid" or v.get("pause") == day


def view(row, now):
    items = row.get("discovery", {}).get("items", {})
    start, end = cp.date(now - 44 * cp.DAY), cp.date(now)
    current = {
        k: {d: a for d, a in v["days"].items() if start <= d <= end}
        for k, v in items.items()
    }
    result = []
    for key, v in items.items():
        scene, name = key.split("·")
        days = current[key]
        if (
            (not scene and not _denied(v, end))
            or not days
            and not v.get("vote")
            and not v.get("stop")
        ):
            continue
        yes = sum(days.values())
        outside = {
            d
            for k, ds in current.items()
            if k != key and k.endswith("·" + name)
            for d, a in ds.items()
            if a
        }
        mood = GESTURES.get(name)
        if (scene and _denied(items.get("·" + name, {}), end)) or (
            mood and not row.get("votes", {}).get(mood, [0, True])[1]
        ):
            state = "全局避开"
        elif v.get("pause") == end and not (v.get("stop") or v.get("vote") == "avoid"):
            state = "今天暂停"
        elif _denied(v, end):
            state = "已避开"
        elif v.get("vote") == "like":
            state = "已确认"
        elif yes < 3 or yes * 5 < len(days) * 3:
            state = "证据不足"
        elif len(outside) * 3 >= yes * 2:
            state = "其他时候也常见"
        elif v.get("adopt"):
            state = "自动采用"
        elif row.get("mode", "basic") == "basic":
            state = "仅本地观察"
        else:
            state = "等待复核"
        result.append(
            dict(
                key=key,
                scene=scene or "所有场景",
                name=name,
                days=yes,
                total=len(days),
                outside=len(outside),
                last=max(days, default=""),
                state=state,
            )
        )
    return sorted(result, key=lambda i: (i["last"], i["days"]), reverse=True)


def samples(row, now):
    if row.get("mode", "basic") == "basic":
        return []
    out = []
    for info in view(row, now):
        if info["state"] not in ("等待复核", "自动采用"):
            continue
        days = row["discovery"]["items"][info["key"]]["days"]
        # A relative day index is shared across groups. No dates, times or identities.
        for d in sorted((d for d, a in days.items() if a), reverse=True)[:5]:
            out.append(
                [
                    info["scene"],
                    info["name"],
                    d,
                    info["days"],
                    info["total"],
                    info["outside"],
                ]
            )
        if len(out) >= 20:
            break
    return out


def request(options, fragments):
    moods = [v for _, v in options]
    if not fragments:
        return (
            "按不同日期的稳定性、近期偏好和避免重复，选一项可供主动聊天参考的互动。只输出从0开始的序号，不确定输出-1。",
            json.dumps(moods, ensure_ascii=False),
        )
    days = sorted({v[2] for v in fragments})
    data = {
        "互动": moods,
        "片段": [
            [i, days.index(d), scene, name, n, total, other]
            for i, (scene, name, d, n, total, other) in enumerate(fragments)
        ],
    }
    return (
        "从用户脱敏片段找反复出现且合理的情境偏好，排除泛用口头禅、矛盾和不明确的关联。"
        "每项为[编号,日期代号,情境,偏好,支持天数,明确反馈天数,其他情境出现天数]。"
        '只输出JSON {"pick":-1,"habits":[{"scene":"原情境","preference":"原偏好","samples":[编号]}]}。'
        "每条引用同一组合至少3天的正例，不能推断当前活动；无把握留空数组。pick另选互动列表从0开始的序号，无则-1。",
        json.dumps(data, ensure_ascii=False, separators=(",", ":")),
    )


def apply(row, raw, options, fragments, now):
    if not isinstance(raw, str) or len(raw) > 4096:
        return False
    changed = False
    if fragments:
        try:
            obj = json.loads(raw)
        except (ValueError, RecursionError):
            return False
        if not isinstance(obj, dict) or not isinstance(obj.get("habits"), list):
            return False
        allowed = {i["key"] for i in view(row, now) if i["state"] == "等待复核"}
        for rule in obj["habits"][:8]:
            if not isinstance(rule, dict):
                continue
            ids = rule.get("samples")
            if (
                not isinstance(ids, list)
                or not 3 <= len(ids) <= 5
                or not all(type(i) is int and 0 <= i < len(fragments) for i in ids)
            ):
                continue
            scene, name = rule.get("scene"), rule.get("preference")
            if not all(fragments[i][:2] == [scene, name] for i in ids) or len(
                {fragments[i][2] for i in ids}
            ) != len(ids):
                continue
            key = scene + "·" + name
            if key in allowed:
                row["discovery"]["items"][key]["adopt"] = True
                changed = True
        raw = str(obj.get("pick")) if type(obj.get("pick")) is int else "-1"
    if key := cp.select(raw, options):
        row["pick"] = {"code": key, "until": now + cp.DAY}
        changed = True
    return changed


def edit(row, change, now):
    records = row.get("discovery", {}).get("items", {})
    key = change.get("key")
    action = change.get("action")
    if (
        set(change) != {"key", "action"}
        or not isinstance(key, str)
        or key not in records
        or (key.startswith("·") and action not in ("forget_scene", "scene_auto"))
        or action not in ("forget_scene", "scene_avoid", "scene_like", "scene_auto")
    ):
        raise ValueError("习惯已变化，请刷新后再试")
    v = records[key]
    if action == "forget_scene":
        del records[key]
        row["discovery"].update(ready=True, floor=now)
        row["discovery"].pop("recent", None)
    else:
        v.pop("stop", None)
        v.pop("pause", None)
        if action == "scene_auto":
            v.pop("vote", None)
        else:
            v["vote"] = action[6:]


def match(event, turns, now):
    # Turns are newest first. Never treat the model's output as a scene confirmation.
    active = (
        event
        and event.get("subject") in ("self", "together")
        and event.get("confirmed", True)
        and event.get("started_at", now) <= now < event.get("expires_at", 0)
    )
    for text, stamp in turns:
        at = epoch(stamp) if isinstance(stamp, datetime) else stamp
        if not isinstance(at, (int, float)) or not 0 <= now - at <= 600:
            continue
        if active and at < event.get("started_at", 0):
            break
        parts = _parts(text)
        if (
            parts
            and (s := _scene(parts[0]))
            and (len(parts) == 1 or len(parts) == 2 and _preference(parts[1]))
        ):
            return s
        if _STOP.search(text) or re.search(
            r"吃饱|不打了|不玩了|出门了|上班了|忙去了|要去|有事|先走", text
        ):
            return ""
    return EVENTS.get(event.get("name"), "") if active else ""


def declined_moods(row, scene, now):
    end = cp.date(now)
    return {
        GESTURES[name]
        for key, v in row.get("discovery", {}).get("items", {}).items()
        for target, name in [key.split("·")]
        if name in GESTURES and (not target or target == scene) and _denied(v, end)
    }


def suggest(row, event, turns, now, recent):
    if not (scene := match(event, turns, now)):
        return
    for i in view(row, now):
        if (
            i["scene"] == scene
            and i["state"] in ("已确认", "自动采用")
            and GESTURES.get(i["name"]) not in recent
        ):
            return i


def blocked(row, text, scene, now):
    end = cp.date(now)
    for key, v in row.get("discovery", {}).get("items", {}).items():
        target, name = key.split("·")
        if _denied(v, end) and (not target or target == scene):
            pattern = _VARIANTS.get(name) or re.escape(
                name[0]
            ) + r"(?:个|一段|点|一个|首|聊|一首)?" + re.escape(name[1:])
            if re.search(pattern, text, re.I):
                return True
    return False
