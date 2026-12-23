"""Ground the stated reason for a sleep reminder in the next morning's plans."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re

from .wall_time import epoch, wall_time
from . import text_rules as rules
from .appointment import _selected_day, find_clock
from .splitter import split_text


_EARLY = re.compile(r"早(?:一点儿?|点儿?|些)?起(?:床|来)?(?![跑飞风火])|起(?:得|的)?(?:很|太|比较|挺|真|这么|那么)?早")
_WAKE = re.compile(r"(?:叫醒|喊醒)|(?:叫|喊|提醒)(?:你|您|他|对方)?起(?:床|来)|起床|(?:就|得|要|该)起(?=[了啦吧呀喵吗啊\s]|$)")
_NO_NEED = re.compile(r"(?:不用|不必|无须|无需|不需要|没必要|没有必要|不打算|不|取消|别)(?:再|也|这么|那么|太)?\s*$")
_NEED = re.compile(r"(?:得|要|需要|必须|决定|会)(?:再|也|比平时|很|这么|那么)?\s*$")
_UNCERTAIN = re.compile(r"可能|也许|不知道|不一定|不确定|未确定|没确定|不想|不要|不见得|没说|并非|要不要|会不会|猜|说不准|好像|看情况")
_EXPLICIT_SELF = re.compile(r"(?:我\s*(?:明早|明天早上|明晨|今早|今天早上)|(?:明早|明天早上|明晨|今早|今天早上)\s*我)\s*$")
_OTHER_ACTOR = re.compile(r"你|您|他|她|我(?:妈|爸|哥|姐|弟|妹)|室友|同事|同学|朋友|孩子|老师|别人")
_NOT_MORNING = re.compile(r"今晚|今夜|明晚|(?:中午|下午|傍晚|晚上|夜里)")
_SUBJECT = re.compile(r"我|你|您|他|她|哥哥|姐姐")
_RELATED_TAIL = re.compile(r"^(?:不然|否则|免得|省得).{0,20}(?:迟到|误了|错过|起不来)|^(?:别|可别)迟到")
_SLEEP_FALLBACK = "困了就先歇会儿吧。"
_BREAKS = r"[。！？!?；;…\r\n]+"


def _morning_day(now: datetime) -> date:
    # A bedtime reminder at 00:10 concerns this morning, not another day later.
    return now.date() + timedelta(days=now.hour >= 12)


@dataclass(frozen=True)
class MorningEvidence:
    day: date
    said_early: bool
    alarms: tuple[datetime, ...]

    def prompt_note(self) -> str:
        detail = []
        if self.said_early:
            detail.append("对方自己确认过这天早上要早起")
        if self.alarms:
            detail.append("已登记叫醒：" + "、".join(t.strftime("%H:%M") for t in self.alarms))
        if not detail:
            return "没有已确认的早起安排，只关心现在的休息；别猜明早有课、要早起或几点起床。"
        return f"{self.day:%Y-%m-%d}早晨：" + "；".join(detail) + "。只按这个日期和已知信息提醒，不猜其他日程。"


def _wake_intent(body, stamp, day):
    """Return the latest explicit personal early-rise statement for the target day."""
    for match in reversed(list(_EARLY.finditer(body))):
        idx = match.start()
        before = body[rules.clause_start(body, idx):idx]
        clause = body[rules.clause_start(body, idx):rules.clause_end(body, match.end())]
        if (_OTHER_ACTOR.search(before) or _UNCERTAIN.search(clause) or _NOT_MORNING.search(clause)
                or rules.is_reported_clause(body, idx) or rules.is_conditional_clause(body, idx)
                or rules.is_dream_clause(body, idx) or rules.is_question_clause(body, idx, len(match[0]))):
            continue
        marker = _selected_day(body, idx, len(match[0]), now=stamp)
        if day != (marker.target if marker is not None else _morning_day(stamp)):
            continue
        if _NO_NEED.search(before):
            return False
        if _NEED.search(before) or _EXPLICIT_SELF.fullmatch(before.strip()):
            return True
    return None


def morning_evidence(turns, appointments, now: datetime) -> MorningEvidence:
    day = _morning_day(now)
    intent, correction = None, None
    for body, stamp in sorted((t for t in turns if t[1] is not None), key=lambda t: t[1], reverse=True):
        if not now - timedelta(hours=24) <= stamp <= now:
            continue
        intent = _wake_intent(body, stamp, day)
        if intent is not None:
            correction = stamp if not intent else None
            break
    alarms = []
    for item in appointments:
        if (item.get("kind") != "wake" or item.get("stage") == "done" or item.get("due_sent_at")
                or item.get("deferred")):
            continue
        try:
            when = wall_time(float(item.get("at") or 0), now.tzinfo)
            if int(item.get("fails") or 0) >= 2:
                continue
            # History often has minute precision. Within a correction's minute,
            # prefer the user's correction over an appointment's second timestamp.
            newly_booked = not correction or float(item.get("created_at") or 0) >= epoch(
                correction + timedelta(minutes=1)
            )
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        if newly_booked and when > now and when.date() == day and when.hour < 12 and when not in alarms:
            alarms.append(when)
    return MorningEvidence(day, intent is True, tuple(sorted(alarms)))


def _unconfirmed_early(sentence, evidence, now):
    for match in (*_EARLY.finditer(sentence), *_WAKE.finditer(sentence)):
        idx = match.start()
        clause = sentence[rules.clause_start(sentence, idx):rules.clause_end(sentence, match.end())]
        clock = find_clock(clause)
        is_early_word = _EARLY.fullmatch(match[0]) is not None
        is_call = match[0].startswith(("叫", "喊", "提醒"))
        # A harmless question about when to wake up makes no factual claim.
        if not is_early_word and not clock and not is_call:
            continue
        if rules.is_reported_clause(sentence, idx) or rules.is_conditional_clause(sentence, idx):
            continue
        head = sentence[rules.clause_start(sentence, idx):idx]
        actors = _SUBJECT.findall(head)
        if is_call:
            tail = sentence[match.end():rules.clause_end(sentence, match.end())]
            if (actors and actors[-1] in {"你", "您", "他", "她"}) or re.match(r"(?:一下)?(?:我|他|她)", tail):
                return True
        elif actors and actors[-1] in {"我", "他", "她"}:
            return True
        marker = _selected_day(sentence, idx, len(match[0]), now=now)
        if (marker is not None and marker.target != evidence.day) or _NOT_MORNING.search(clause):
            return True
        if clock:
            hour = 0 if clock["period"] == "dawn" and clock["h"] == 12 else clock["h"]
            if clock["period"] in {"pm", "noon", "night"} or not any(
                (t.hour, t.minute) == (hour, clock["m"]) for t in evidence.alarms
            ):
                return True
        elif is_call and not evidence.alarms:
            return True
        elif is_early_word and not (evidence.said_early or evidence.alarms):
            return True
    return False


def ground_sleep_reply(text, evidence: MorningEvidence, now: datetime) -> tuple[str, bool]:
    kept, changed, preceding_rejected = [], False, False
    for sentence in split_text(text, pattern=_BREAKS, smart=True, min_length=0,
                               max_segments=len(text) + 1, balanced=False, trim=False):
        if _unconfirmed_early(sentence, evidence, now) or (preceding_rejected and _RELATED_TAIL.search(sentence)):
            changed = preceding_rejected = True
        else:
            kept.append(sentence)
            preceding_rejected = False
    return (("\n".join(kept) or _SLEEP_FALLBACK), True) if changed else (text, False)
