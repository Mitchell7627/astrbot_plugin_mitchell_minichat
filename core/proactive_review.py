"""Small, inspectable outcomes for the single-call proactive review."""

import json
import math
import os
import re
from pathlib import Path


_SEND = {"FOLLOW_UP": "model_follow_up", "CONFIRMED_TOPIC": "model_confirmed_topic",
         "GREETING": "model_greeting"}
_SKIP = {"ANSWERED": "model_answered", "NO_CONTEXT": "model_no_context", "NO_NATURAL_LINE": "model_no_natural_line"}
_BASIS = {"RECENT", "RECALL", "APPOINTMENT", "NO_TOPIC", "ANSWERED", "TOGETHER", "MEAL"}
_INTENT = {"QUESTION", "CONTINUE", "GREET", "WAIT", "GESTURE", "TEASE", "SUGGEST", "NUDGE", "REMARK"}
_OPEN = r"(?:\[\[|［［)"
_CLOSE = r"(?:\]\]|］］)"
_PAIR_START = rf"(?:{'|'.join(sorted(_BASIS))})[ \t]*[/／]"
_PAIR = rf"{_PAIR_START}[ \t]*[A-Z_]+"
_CONTROL = re.compile(
    rf"{_OPEN}[ \t]*(?:(?:NO_SEND|SEND|REVIEW)\b|{_PAIR_START})"
    r"|^[ \t]*(?:发前自检(?:摘要)?|自检(?:摘要)?|review summary)[ \t]*[:：]", re.I | re.M,
)
_HEADER = re.compile(rf"{_OPEN}[ \t]*(SEND|NO_SEND)(?:[ \t]*[:：][ \t]*([A-Z_]+))?[ \t]*{_CLOSE}", re.I)
_SUMMARY = re.compile(
    rf"[ \t]*{_OPEN}[ \t]*(?:(REVIEW)[ \t]*[:：][ \t]*|(?={_PAIR}))"
    rf"([^\r\n\[\]［］]{{1,240}}){_CLOSE}[ \t]*(?:\r?\n|$)", re.I,
)
_REVIEW_LINE = re.compile(rf"^{_OPEN}[ \t]*REVIEW[ \t]*[:：][^\[\]［］\r\n]{{1,240}}{_CLOSE}[ \t]*$", re.I)
_FINAL_MARK = re.compile(r"^(?:正文|最终回复|正式回复|final(?: answer)?)[ \t]*[:：][ \t]*", re.I)
_UNCERTAIN_BODY = re.compile(r"^[ \t]*(?:思考|推理|分析|草稿|analysis|reasoning|draft|notes?)\s*[:：]", re.I | re.M)
_DRAFT_CODE = re.compile(r"THOUGHT|PRIVATE|REASON|ANALYSIS|DRAFT|SKIP|NO_SEND", re.I)
_SUMMARY_TEXT = re.compile(r"""[\x00-\x1f\x7f<>\[\]{}‘’“”「」『』"'=\\/<>]|\d{5,}|https?:|@""", re.I)
_LABEL_SEPARATORS = str.maketrans("／｜", "/|")
PROMPT = (
    "\n发前在心里过一遍：先看对方实际有没有回、上一句你是否已经接过，"
    "再看有没有一句自然的新话。问句、打趣或你自己说过的话都不等于对方同意，"
    "不猜饭点或倒计时，不把对方简短回话说成他没回。"
    "只有你提出、对方没确认的建议不要追着要结论。简短的含糊回应不代表对方在挑饭菜。"
    "发前核对最终正文和理由是否一致。说好过的事要有对方确认或登记依据。别替对方编忙碌、爽约或欠你的情节。"
    "没具体话题时，按人格表达此刻想法或打趣，不必每次先叫称呼再提问。每句尽量能独立读懂。"
    "想吃、选了菜、家里有、已经给人留好是不同的事。没依据就只表达兴趣，别编出刚做过的事。"
    "别用上次的玩笑推断对方不在，别一转到吃饭就揽下做饭。收尾可以邀请，不强留。"
    "前两行各放一个完整标签，标签后换行，不加称呼、口癖或解释。角色口癖只用于正文。"
    "首行选 [[SEND:FOLLOW_UP]]、[[SEND:CONFIRMED_TOPIC]] 或 [[SEND:GREETING]]。"
    "第二行格式 [[REVIEW:依据/意图|一句简短的发送理由]]，必须带 REVIEW:，用以下标签替换依据和意图。"
    "依据选 RECENT（最近对话）、RECALL（回顾旧话题）、APPOINTMENT（已确认约定）、NO_TOPIC（没具体话题）、"
    "ANSWERED（已接过）、TOGETHER（确实在一起）或 MEAL（本轮习惯饭点）。"
    "意图选 QUESTION（问一句）、CONTINUE（接着聊）、GREET（问候）、WAIT（跳过）、GESTURE（小动作）、"
    "TEASE（打趣）、SUGGEST（提议）、REMARK（随口说一句）或 NUDGE（轻提醒）。"
    "竖线后只用一句话说明发送理由，最多72字；不原样引用聊天，不写个人资料或推理草稿。"
    "第三行起只写正文。可以一句，也可以自然写两三句。第二句有新反应或新意思就写，各句完整表达并单独换行。别把整句话拆开凑段，也别为收尾重复提问。"
    "实在连轻问候也不适合时，可以首行写 [[NO_SEND:NO_NATURAL_LINE]]，第二行写同样格式的跳过理由，之后不写正文。"
)


def _safe_summary(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"[|｜](?:QUESTION|CONTINUE|GREET|WAIT|GESTURE|TEASE|SUGGEST|NUDGE|REMARK)$", "", value.strip()).strip()
    if len(value) > 72 or _SUMMARY_TEXT.search(value) or _CONTROL.search(value):
        return ""
    return value


def _safe_outline(value):
    if not isinstance(value, str):
        return ""
    basis, _, intent = (part.strip() for part in value.upper().partition("/"))
    return f"{basis}/{intent}" if basis in _BASIS and intent in _INTENT else ""


def blocked_format(text):
    """Record only a fixed diagnostic code, never the malformed output."""
    body = text.strip()
    header = _HEADER.match(body)
    if not header:
        return "header_missing"
    tag, code = header[1].upper(), (header[2] or "").upper()
    if tag == "SEND" and code not in _SEND:
        return "unknown_label"
    tail = body[header.end():].lstrip(" \t")
    if tail and not tail.startswith(("\n", "\r\n")):
        return "joined_header"
    return "body_boundary"


def parse_review(text):
    """Separate the send envelope before any text can reach segmentation."""
    body = text.strip()
    header = _HEADER.match(body)
    if header is None:
        if _CONTROL.search(body):
            return "", "model_bad_label", "", "", "review_metadata_blocked"
        return text, "model_unreported", "", "", None
    tag, code = header[1].upper(), (header[2] or "").upper()
    tail = body[header.end():].lstrip(" \t")
    summary = ""
    outline = ""
    repaired = False
    if tail.startswith(("\n", "\r\n")):
        tail = tail.split("\n", 1)[1].lstrip("\r\n")
        review = _SUMMARY.match(tail)
        if review:
            choice, sep, detail = review[2].translate(_LABEL_SEPARATORS).partition("|")
            outline = _safe_outline(choice) if sep or not review[1] else ""
            summary = _safe_summary(detail if sep else choice)
            repaired = review[1] is None
            tail = tail[review.end():]
    elif tail and tag == "SEND":
        return "", "model_bad_label", "", "", "review_metadata_blocked"
    if tag == "NO_SEND":
        model = _SKIP.get(code, "model_self_skip" if not code else "model_bad_label")
        return "", model, summary, outline, "review_metadata_removed" if repaired else None
    tail = tail.strip()
    first, _, rest = tail.partition("\n")
    final = _FINAL_MARK.match(first)
    explicit_body = bool(final)
    if not final and _REVIEW_LINE.fullmatch(first.rstrip("\r")):
        next_line = rest.lstrip("\r\n")
        final = _FINAL_MARK.match(next_line)
        if final:
            tail, explicit_body = next_line, True
    if final:
        tail = tail[final.end():].strip()
        repaired = True
    if not tail or _CONTROL.search(tail) or (code not in _SEND and (
            _DRAFT_CODE.search(code) or not (explicit_body or summary and outline))):
        if code in _SEND and not tail:
            return "", _SEND[code], summary, outline, None
        return "", "model_bad_label", "", "", "review_metadata_blocked"
    if (repaired or code not in _SEND) and _UNCERTAIN_BODY.search(tail):
        return "", "model_bad_label", "", "", "review_metadata_blocked"
    model = _SEND.get(code, "model_unreported")
    return tail, model, summary, outline, "review_metadata_removed" if repaired or code not in _SEND else None


def read_review(text):
    body, label, summary, outline, _ = parse_review(text)
    return body, label, summary, outline


def read_draft(text):
    body, label, _, _ = read_review(text)
    return body, label


def strip_review_artifacts(text, protected=()):
    """Read old assistant messages without displaying or learning their review lines."""
    spans = []
    for marker in _CONTROL.finditer(text):
        if any(start <= marker.start() and marker.end() <= end for start, end in protected):
            continue
        start = text.rfind("\n", 0, marker.start()) + 1
        end = text.find("\n", marker.end())
        end = len(text) if end == -1 else end + 1
        line = text[start:end].strip()
        header = _HEADER.fullmatch(line)
        if (header and header[1].upper() == "NO_SEND"
                or not (header or _SUMMARY.fullmatch(line))):
            return "", "review_metadata_blocked"
        if not spans or spans[-1] != (start, end):
            spans.append((start, end))
    if not spans:
        return text, None
    for start, end in reversed(spans):
        text = text[:start] + text[end:]
    return text.strip(), "review_metadata_removed"


_ROUTES = {"topic", "catch_up", "persona_greeting", "greeting", "quiet", "social_answered", "together", "meal_habit", "short_rest"}
_MODELS = {*_SEND.values(), *_SKIP.values(), "model_self_skip", "model_unreported", "model_bad_label", "not_needed"}
_RESULTS = {
    "delivery", "quiet_request", "proactive_self_skip", "proactive_filtered", "review_metadata_blocked", "event_followup_wait", "clock_conflict", "same_text", "similar_text", "same_topic",
    "outreach_waiting_for_reply", "social_answered", "stale_generation", "empty_generation", "sleeping", "cancelled", "error",
    "meal_window_changed", "habit_not_grounded", "short_rest",
}
_CHECKS = {
    "blocked_unknown_label", "blocked_body_boundary", "blocked_joined_header", "blocked_header_missing",
    "recent_line", "disliked_gesture", "recent_intent", "quiet_request",
    "unconfirmed_proposal", "interaction_commentary", "command_tail",
    "comfort_mismatch", "unsupported_promise", "closed_dessert", "orphan_followup",
    "draft_removed", "draft_blocked", "review_metadata_removed", "review_metadata_blocked", "answered_echo",
    "reply_received", "no_reply_unverified", "reply_pressure", "unconfirmed_hair", "unconfirmed_meal_pressure", "unconfirmed_idle_guess",
    "same_reply", "unconfirmed_schedule", "unconfirmed_presence", "unconfirmed_bath", "unconfirmed_dessert", "unconfirmed_inventory",
    "unconfirmed_sleep_duration", "unsolicited_sleep_nudge",
    "unconfirmed_experience", "repeated_status_opening", "unsupported_followup", "unsupported_plan", "unconfirmed_catch_up",
    "unconfirmed_wash_progress", "unconfirmed_scene_detail", "meal_already_assigned", "closed_meal_followup", "timed_sleep_pending",
    "meal_topic_paused", "topic_deferred", "unconfirmed_interaction", "closed_wash_followup", "repeated_wake_opening",
}
_PERSONA_STATES = {"loaded", "disabled", "unavailable"}
_VOICE_SOURCES = {"recent_voice", "persona_cadence", "recent_opening", "preferred_address"}


class ProactiveReview:
    limit = 50

    def __init__(self, path):
        self.path = Path(path)
        self._rows = []
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(rows, list):
                for row in rows[-self.limit:]:
                    normalized = self._safe(row)
                    if normalized:
                        self._rows.append(normalized)
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def _safe(row):
        if not isinstance(row, dict):
            return None
        at, umo = row.get("at"), row.get("umo")
        if not isinstance(at, (int, float)) or not math.isfinite(at) or not isinstance(umo, str) or len(umo) > 180:
            return None

        def enum(key, choices, default):
            value = row.get(key)
            return value if isinstance(value, str) and value in choices else default

        def segments(key):
            value = row.get(key)
            return min(99, max(0, value)) if type(value) is int else 0

        checks = row.get("checks")
        normalized = {
            "at": at, "umo": umo,
            "route": enum("route", _ROUTES, "topic"),
            "model": enum("model", _MODELS, "not_needed"),
            "reason": enum("reason", _RESULTS, "other"),
            "checks": sorted({x for x in checks if isinstance(x, str) and x in _CHECKS})
                      if isinstance(checks, list) else [],
            "planned_segments": segments("planned_segments"),
            "delivered_segments": segments("delivered_segments"),
        }
        for key in ("generated_segments", "filtered_segments", "split_segments"):
            if type(row.get(key)) is int:
                normalized[key] = segments(key)
        evidence = row.get("evidence")
        if isinstance(evidence, dict) and evidence:
            from .rhythm import ACTIONS, MOODS
            enums = {"presence": ("away","together","unknown"), "subject":("self","together","her"),
                     "phase":("active","returning","ending"), "activity": (*ACTIONS, "other"),
                     "tone": ("quiet","rest","play","comfort"), "pace": ("often","rare","quiet"), "preference": (*MOODS, "like","open")}
            safe = {k:v for k,v in evidence.items() if k in enums and v in enums[k]}
            for name in ("elapsed","remaining","samples","turn_count","plans","recalled","preference_days","habit_days"):
                if type(evidence.get(name)) is int:
                    safe[name] = min(1440,max(0,evidence[name]))
            for name in ("answered","comfort","arrived","persona_loaded","declared","note"):
                if type(evidence.get(name)) is bool:
                    safe[name] = evidence[name]
            if safe:
                normalized["evidence"] = safe
        summary = _safe_summary(row.get("summary"))
        if summary:
            normalized["summary"] = summary
        outline = _safe_outline(row.get("outline"))
        if outline:
            normalized["outline"] = outline
        persona_state = enum("persona_state", _PERSONA_STATES, None)
        if persona_state:
            normalized["persona_state"] = persona_state
            persona = _safe_summary(row.get("persona"))
            if persona and persona_state == "loaded":
                normalized["persona"] = persona
        voice = row.get("voice_sources")
        if isinstance(voice, list):
            sources = sorted({x for x in voice if isinstance(x, str) and x in _VOICE_SOURCES})
            if sources:
                normalized["voice_sources"] = sources
        return normalized

    def add(self, row):
        normalized = self._safe(row)
        if normalized is None:
            return
        self._rows.append(normalized)
        self._rows = self._rows[-self.limit:]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self._rows, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            pass  # Losing an audit row must not stop the schedule.

    def recent(self, limit=30):
        return list(reversed(self._rows[-max(1, min(self.limit, limit)):]))
