"""Private conversation preferences and meal windows, learned from user text only."""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import text_rules as rules
from .appointment import _day_markers, _selected_day, find_clock, is_meal_label, loose_meal_clock
from .persistence import atomic_write_json
from .proactive_style import preferred_address


HKT = timezone(timedelta(hours=8), "HKT")
MEALS = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}
_BANDS = ((300, 660), (660, 960), (960, 1380))
_NAMES = re.compile(r"早饭|早餐|午饭|午餐|中饭|晚饭|晚餐")
_FOOD = r"(?:吃(?:饭|[早午中晚]饭|[早午晚]餐|[点口]东西)|吃点|开饭|早饭|早餐|午饭|午餐|中饭|晚饭|晚餐)"
_MEAL_MENTION = re.compile(rf"{_FOOD}|(?:吃|来|去吃)(?:些|一点)?(?:东西|什么)|要不要吃|饿着|填填肚子|垫垫肚子")
_PARTS = re.compile(r"[^，,。！？!?；;\r\n]+")
_NOT_REAL = re.compile(r"可能|大概|好像|如果|要是|假如|梦见|假装|听说|等会|待会|一会再|准备|打算|想(?:先)?吃|要开始|快开始|没(?:有)?(?:吃|开[吃饭])|还没")
_OTHER = re.compile(r"^(?:(?:今[天早晚]|刚才|现在|其实)\s*)*(?:[你您他她]|我(?:妈|爸|哥|姐|弟|妹|同事|朋友)|室友|同事|同学|朋友|家人)")
_ROUTINE = re.compile(r"^(?:我|哥哥)?\s*(?:平时|平常|通常|一般|每天|习惯(?:在)?)")
_START = re.compile(r"(?:(?:刚|已经|现在)吃上(?:[饭了啦咯喵啊]|$)|(?:开始吃|正在吃|在吃)(?:饭|[早午中晚]饭|[早午晚]餐|[了啦咯喵]|$)|(?:刚|已经)?开吃(?:了|啦|咯|喵|$)|吃上(?:饭)?[了啦咯喵])")
_FINISHED = re.compile(rf"(?:{_FOOD})?(?:吃完(?:[早午晚]饭|[早午晚]餐|饭)?|吃饱|吃过(?:饭)?)[了啦咯喵呀呢啊\s]*$")
_PAUSE = re.compile(rf"{_FOOD}.{{0,8}}(?:再说|先不吃|晚点再谈)|(?:先|今天)?(?:不用|别|不要|不必)再?(?:催|提醒).{{0,10}}{_FOOD}|(?:不吃|先不吃)(?:早饭|早餐|午饭|午餐|晚饭|晚餐)")
_PAUSE_TODAY = re.compile(r"^(?:我说了)?今天(?:先)?(?:不用|别|不要|不必)再?(?:催(?:我)?|提醒我)[了啦喵呀呢]*$")
_NOT_EATEN = re.compile(r"^(?:我|哥哥)?\s*(?:其实)?(?:还没|还没有|没|没有)(?:开始)?吃(?!完|饱|过|亏|惊|力|透|苦)")
_REOPEN = re.compile(rf"(?:一起|现在|这就|还是|要不).{{0,6}}{_FOOD}|{_FOOD}.{{0,5}}(?:吃什么|怎么吃|想吃|吃吧|吃吗)|(?:吃|想吃)(?:点)?什么")
_FUTURE = re.compile(r"再吃|才吃|去吃|会吃|要吃|后吃|以前|以后|之后|到时候")
_STYLE = {
    "gesture": re.compile(r"戳戳|戳我|摸摸头|抱抱|贴贴|蹭蹭|亲亲|mua", re.I),
    "tease": re.compile(r"笨笨|小笨蛋|笨蛋|逗我|闹我|打趣"),
    "smalltalk": re.compile(r"在干嘛|做什么呀|有空聊|来找我聊|说说话|在做什么"),
}
_PREFER = re.compile(r"喜欢你(?:这样|这么)?|可以多|以后可以|别老|别再|不喜欢你|不要老|不用老")
_INTERACTION_ASSUMPTION = re.compile(
    r"(?:你|哥哥|姐姐)(?:就|都|已经|被).{0,5}(?:戳醒|吓一跳|没理我)|(?:把|给)(?:你|哥哥|姐姐)(?:戳醒|吓了一跳)|"
    r"(?:戳|摸)了.{0,8}(?:你|哥哥)?(?:也|还|都)不理"
)
_PHYSICAL_INTERACTION = re.compile(r"(?:^|[（(\s])(?:偷偷|轻轻|伸手)?(?:戳戳|摸摸头|揉揉头|拍拍)(?:你|哥哥|姐姐|头)|(?:把|往|凑到).{0,4}(?:推了推|戳了一下)")
_INVITATION = re.compile(r"如果|要是|假如|想象|想|可以|愿不愿|要不要|好不好|[吗么？?]$")
_HABIT_CLAIMS = re.compile(
    r"(?:肯定没吃|一定没吃|又忘|又不吃|都没吃|饿坏了|饭已经好了|饭已经熟了|"
    r"该吃完|已经吃过|已经吃完|不吃了吧|早就吃了)"
)


def local_now(at: float) -> datetime:
    return datetime.fromtimestamp(at, HKT)


def _minutes(instant: datetime) -> int:
    return instant.hour * 60 + instant.minute


def _hm(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}" if minute is not None else ""


def _to_minute(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("请输入有效的时段，格式为 HH:MM")
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def _meal_names(text):
    names = {"早": "breakfast", "午": "lunch", "中": "lunch", "晚": "dinner"}
    found = {names[x[0]] for x in _NAMES.findall(text)}
    if not found and _MEAL_MENTION.search(text):
        for marker, name in (("早上", "breakfast"), ("中午", "lunch"), ("今晚", "dinner"), ("晚上", "dinner")):
            if marker in text:
                found.add(name)
    return found


def _named_meal(text):
    names = _meal_names(text)
    return next(iter(names)) if len(names) == 1 else None


def meal_at(text, minute):
    return _named_meal(text) or next((key for key, (start, end) in zip(MEALS, _BANDS)
                                     if start <= minute < end), None)


def appointment_meal(item):
    if not is_meal_label(item.get("label", "")) or not item.get("at"):
        return None
    try:
        when = local_now(float(item["at"]))
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    key = meal_at(item["label"] + str(item.get("raw") or ""), _minutes(when))
    return (when.date(), key) if key else None


def _clock_minute(clock, text, now, *, future=False, routine=False):
    h, m, period = clock["h"], clock["m"], clock.get("period")
    if period in ("dawn", "am") and h > 12:
        return None
    if period == "dawn" and h == 12:
        h = 0
    elif (period in ("pm", "night") and 1 <= h <= 11) or (period == "noon" and 0 <= h <= 2):
        h += 12
    hours = (h, h + 12) if period is None and 1 <= h < 12 else (h,)
    key = _named_meal(text)
    options = [hour * 60 + m for hour in hours
               if meal_at("", hour * 60 + m) and (not key or meal_at("", hour * 60 + m) == key)]
    if not routine:
        minute = _minutes(now)
        if future:
            options = [v for v in options if v + 55 >= minute]
        else:
            options = [v for v in options if v <= minute]
    return min(options, key=lambda v: abs(v - _minutes(now))) if options else None


def _observations(text, now):
    """One utterance may update different meals; only explicit clauses carry facts."""
    normalized = unicodedata.normalize("NFKC", text)
    for match in _PARTS.finditer(normalized):
        body = match[0].strip()
        clue = re.search(r"早饭|早餐|午饭|午餐|中饭|晚饭|晚餐|吃|开饭", body)
        if (not clue and not _PAUSE_TODAY.fullmatch(body)) or _OTHER.match(body):
            continue
        anchor = match.start() + match[0].find(body) + (clue.start() if clue else 0)
        # Whole-message offsets preserve quote and condition scope across punctuated clauses.
        if any(guard(normalized, anchor) for guard in
               (rules.is_reported_clause, rules.is_conditional_clause, rules.is_dream_clause)):
            continue
        question = (match.end() < len(normalized) and normalized[match.end()] in "？?"
                    or re.search(r"[吗么]$", body))
        clock = find_clock(body)
        markers = _day_markers(body, now)
        if not markers:
            selected = _selected_day(normalized, anchor, now=now)
            markers = [selected] if selected is not None else []
        if any(m.target != now.date() for m in markers):
            continue
        key = meal_at(body, _minutes(now))
        routine_meal = _MEAL_MENTION.search(body) or re.search(r"吃[了咯呀喵啦呢]*$", body)
        if clock and _ROUTINE.match(body) and routine_meal and not question and not _NOT_REAL.search(body):
            minute = _clock_minute(clock, body, now, routine=True)
            if minute is not None:
                target = meal_at(body, minute)
                if target:
                    yield target, "regular", minute
        elif not question and (_PAUSE.search(body) or _PAUSE_TODAY.fullmatch(body)):
            if key:
                yield key, "pause", None
        elif not question and clock and _MEAL_MENTION.search(body) and loose_meal_clock(body, clock) and not _NOT_REAL.search(body):
            minute = _clock_minute(clock, body, now, future=True)
            if minute is not None:
                target = meal_at(body, minute)
                if target:
                    yield target, "window", [minute + 5, min(1439, minute + 55)]
        elif not question and _NOT_EATEN.search(body) and key:
            yield key, "not_eaten", None
        elif not question and not _NOT_REAL.search(body) and not _FUTURE.search(body):
            if _FINISHED.search(body) or re.fullmatch(r"(?:我|我们|咱俩)?(?:已经|刚刚|刚|都)?(?:一起|一块)?吃了[哦呀啊喵咯啦呢]*", body):
                if key:
                    yield key, "done", None
            elif _START.search(body) and not re.search(r"别|不要|就要|快要|不开吃|不吃|要开吃", body):
                minute = _clock_minute(clock, body, now) if clock else _minutes(now)
                if minute is not None and (target := meal_at(body, minute)):
                    yield target, "start", minute
        if _REOPEN.search(body) and not _PAUSE.search(body) and not _NOT_REAL.search(body) and key:
            yield key, "reopen", None


@dataclass(frozen=True)
class MealSlot:
    day: date
    meal: str
    start: int
    end: int
    lead: int
    source: str

    def at(self, minute):
        return datetime.combine(self.day, datetime.min.time(), HKT).timestamp() + 60 * minute

    @property
    def opens(self):
        return self.at(max(0, self.start - self.lead))

    @property
    def closes(self):
        return self.at(self.end + 1)


def _meal_defaults():
    return {"enabled": False, "mode": "learned", "start": "", "end": "", "lead_minutes": 10}


class Habits:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "chat_habits.json"
        self.data = {}
        try:
            root = json.loads(self.path.read_text(encoding="utf-8"))
            if root.get("version") == 1 and isinstance(root.get("sessions"), dict):
                self.data = root["sessions"]
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def _write(self, umo, row):
        data = {**self.data, umo: row}
        atomic_write_json(self.path, {"version": 1, "sessions": data})
        self.data = data

    def _row(self, umo):
        return self.data.get(umo) or {}

    @staticmethod
    def _entry(row, day, meal):
        return row.get("days", {}).get(day.isoformat(), {}).get("meals", {}).get(meal, {})

    @staticmethod
    def _touch(row, day, meal):
        return row.setdefault("days", {}).setdefault(day.isoformat(), {}).setdefault("meals", {}).setdefault(meal, {})

    def learn(self, umo, turns, now):
        old = self._row(umo)
        row = copy.deepcopy(old)
        cutoff = (now.date() - timedelta(days=13)).isoformat()
        today = now.date().isoformat()
        days = row.setdefault("days", {})
        for day in list(days):
            if day < cutoff or day > today:
                days.pop(day)
        for text, stamp in sorted(turns, key=lambda v: v[1]):
            if not cutoff <= stamp.date().isoformat() <= today or stamp > now:
                continue
            at = stamp.timestamp()
            if (address := preferred_address(text)) and at >= row.get("address", {}).get("at", 0):
                row["address"] = {"value": address, "at": at}
            for meal, action, value in _observations(text, stamp):
                if action == "regular":
                    record = row.setdefault("regular", {}).get(meal, {})
                    if at >= record.get("at", 0):
                        row["regular"][meal] = {"at": at, "minute": value}
                    continue
                record = self._touch(row, stamp.date(), meal)
                if action == "start" and "start_sample" not in record:
                    record["start_sample"] = value
                if action == "reopen" and record.get("state") != "pause":
                    continue
                if at < record.get("updated", 0):
                    continue
                record["updated"] = at
                if action == "window":
                    record["window"] = value
                    if record.get("state") not in ("start", "done", "pause"):
                        record["state"] = "planned"
                elif action == "not_eaten":
                    if record.get("state") in ("start", "done"):
                        record.pop("start_sample", None)
                        record["state"] = "planned" if record.get("window") else ""
                else:
                    record["state"] = "" if action == "reopen" else action
            visible = _unquoted_text(text)
            for kind, pattern in _STYLE.items():
                hit = pattern.search(visible)
                if not hit:
                    continue
                preference = _PREFER.search(visible)
                if preference and 0 <= hit.start() - preference.end() <= 10:
                    old_vote = row.setdefault("feedback", {}).get(kind, {})
                    if at >= old_vote.get("at", 0):
                        row["feedback"][kind] = {"at": at, "prefer": preference[0].startswith(("喜欢", "可以", "以后"))}
                elif not re.search(r"假如|如果|不要|不想|别人", visible):
                    style = days.setdefault(stamp.date().isoformat(), {}).setdefault("style", {})
                    style[kind] = True
        if row.get("days") == {}:
            row.pop("days")
        if row != old:
            self._write(umo, row)
            return True
        return False

    def style_enabled(self, umo):
        return self._row(umo).get("style_enabled", True)

    def address(self, umo):
        return self._row(umo).get("address", {}).get("value", "")

    def style(self, umo, now):
        row = self._row(umo)
        cutoff = (now.date() - timedelta(days=13)).isoformat()
        counts = Counter(k for day, value in row.get("days", {}).items()
                         if cutoff <= day <= now.date().isoformat()
                         for k in value.get("style", {}) if k in _STYLE)
        feedback = {k: v["prefer"] for k, v in row.get("feedback", {}).items() if k in _STYLE}
        return counts, feedback

    def suggestion(self, umo, meal, now):
        row = self._row(umo)
        cutoff = (now.date() - timedelta(days=13)).isoformat()
        samples = sorted(v["meals"][meal]["start_sample"] for d, v in row.get("days", {}).items()
                         if cutoff <= d <= now.date().isoformat() and "start_sample" in v.get("meals", {}).get(meal, {}))
        preferred = row.get("regular", {}).get(meal)
        if preferred and local_now(preferred["at"]).date().isoformat() >= cutoff:
            minute = preferred["minute"]
            return (max(0, minute - 15), min(1439, minute + 15)), len(samples), "declared"
        clusters = [[n for n in samples if left <= n <= left + 60] for left in samples]
        top = max(clusters, key=lambda a: (len(a), -(a[-1] - a[0])), default=[])
        if len(top) >= 4 and 5 * len(top) >= 3 * len(samples):
            start, end = top[0] // 15 * 15, (top[-1] + 14) // 15 * 15
            return (max(0, start - 15) if end - start < 15 else start,
                    min(1439, max(start + 15, end))), len(samples), "learned"
        return None, len(samples), ""

    def config(self, umo, meal):
        return {**_meal_defaults(), **(self._row(umo).get("settings", {}).get(meal) or {})}

    def has_enabled_meal(self, umo):
        return any(self.config(umo, meal)["enabled"] for meal in MEALS)

    def paused(self, umo, now):
        row = self._row(umo)
        return tuple(key for key in MEALS if (entry := self._entry(row, now.date(), key))
                     and (entry.get("state") == "pause" or entry.get("manual_pause")))

    def slot(self, umo, meal, day, now, appointments=(), *, claimed=False):
        config = self.config(umo, meal)
        row = self._row(umo)
        item = self._entry(row, day, meal)
        if (not config["enabled"] or item.get("manual_pause") or item.get("state") in ("pause", "start", "done")
                or item.get("appointment_sent") or (item.get("attempt") and not claimed)
                or any(appointment_meal(appt) == (day, meal) for appt in appointments)):
            return None
        source = config["mode"]
        if item.get("window"):
            start, end = item["window"]
            return MealSlot(day, meal, start, end, 0, "today")
        if source == "manual":
            start, end = _to_minute(config["start"]), _to_minute(config["end"])
        else:
            suggestion, _, source = self.suggestion(umo, meal, now)
            if suggestion is None:
                return None
            start, end = suggestion
        return MealSlot(day, meal, start, end, config["lead_minutes"], source)

    def candidates(self, umo, now, appointments=()):
        for offset in (0, 1):
            for meal in MEALS:
                slot = self.slot(umo, meal, now.date() + timedelta(days=offset), now, appointments)
                if slot and now.timestamp() < slot.closes:
                    yield slot

    def claim(self, umo, slot):
        row = copy.deepcopy(self._row(umo))
        entry = self._touch(row, slot.day, slot.meal)
        if entry.get("attempt"):
            return False
        entry["attempt"] = "pending"
        self._write(umo, row)
        return True

    def finish(self, umo, slot, result):
        row = copy.deepcopy(self._row(umo))
        entry = self._touch(row, slot.day, slot.meal)
        if entry.get("attempt") == "pending":
            entry["attempt"] = result
            self._write(umo, row)

    def note_appointment_delivery(self, umo, item):
        target = appointment_meal(item)
        if target:
            row = copy.deepcopy(self._row(umo))
            entry = self._touch(row, *target)
            if not entry.get("appointment_sent"):
                entry["appointment_sent"] = True
                self._write(umo, row)

    def save_settings(self, umo, patch, now):
        if not isinstance(patch, dict) or not patch or patch.keys() - {"style_enabled", "meals"}:
            raise ValueError("没有可保存的相处或饭点设置")
        old = self._row(umo)
        row = copy.deepcopy(old)
        if "style_enabled" in patch:
            if type(patch["style_enabled"]) is not bool:
                raise ValueError("相处偏好开关不合法")
            row["style_enabled"] = patch["style_enabled"]
        updates = patch.get("meals", {})
        if not isinstance(updates, dict) or updates.keys() - MEALS.keys():
            raise ValueError("餐次不合法")
        for meal, update in updates.items():
            if not isinstance(update, dict) or update.keys() - {*_meal_defaults(), "pause_today"}:
                raise ValueError("餐次设置不合法")
            setting = self.config(umo, meal)
            setting.update({k: v for k, v in update.items() if k != "pause_today"})
            if type(setting["enabled"]) is not bool or setting["mode"] not in ("manual", "learned"):
                raise ValueError("餐次开关或时段来源不合法")
            if type(setting["lead_minutes"]) is not int or not 0 <= setting["lead_minutes"] <= 30:
                raise ValueError("提前量须在 0–30 分钟之间")
            if setting["mode"] == "manual" or setting["start"] or setting["end"]:
                if _to_minute(setting["start"]) >= _to_minute(setting["end"]):
                    raise ValueError("结束时间必须晚于同日开始时间")
            row.setdefault("settings", {})[meal] = setting
            if "pause_today" in update:
                if type(update["pause_today"]) is not bool:
                    raise ValueError("今天暂停开关不合法")
                self._touch(row, now.date(), meal)["manual_pause"] = update["pause_today"]
        if row != old:
            self._write(umo, row)

    def view(self, umo, now, appointments=()):
        row = self._row(umo)
        counts, feedback = self.style(umo, now)
        meals = []
        for meal, name in MEALS.items():
            entry = self._entry(row, now.date(), meal)
            suggestion, n, source = self.suggestion(umo, meal, now)
            meals.append({"key": meal, "name": name, **self.config(umo, meal), "sample_days": n,
                          "suggestion": [_hm(v) for v in suggestion] if suggestion else [],
                          "suggestion_source": source, "today_window": [_hm(v) for v in entry.get("window", [])],
                          "today_state": entry.get("state", ""), "pause_today": bool(entry.get("manual_pause")),
                          "today_appointment": bool(entry.get("appointment_sent") or any(
                              appointment_meal(appt) == (now.date(), meal) for appt in appointments)),
                          "today_attempt": entry.get("attempt", "")})
        return {"umo": umo, "date": now.date().isoformat(), "style_enabled": self.style_enabled(umo),
                "style_days": dict(counts), "style_feedback": feedback, "meals": meals}


def _unquoted_text(text):
    return re.sub(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"\n]*\"", " ", text)


def paused_meal_in(text, paused, now):
    text = _unquoted_text(text)
    return bool(paused and _MEAL_MENTION.search(text) and meal_at(text, _minutes(now)) in paused)


def check_interaction(text, together):
    visible = _unquoted_text(text).strip()
    if re.search(r"如果|要是|假如|想象", visible):
        return False
    return bool(_INTERACTION_ASSUMPTION.search(visible) or (
        not together and _PHYSICAL_INTERACTION.search(visible) and not _INVITATION.search(visible)
    ))


def suitable_habit_reply(text, meal=None, *, exact=False):
    """The meal window supports an invitation, never a factual claim about eating."""
    visible = _unquoted_text(text)
    return bool(_MEAL_MENTION.search(visible) and _meal_names(visible) <= {meal}
                and (exact or not (find_clock(visible) or re.search(r"(?:饭点|时间)(?:还剩|到了|过了)", visible)))
                and not _HABIT_CLAIMS.search(visible))
