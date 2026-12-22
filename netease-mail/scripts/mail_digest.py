"""Local Chinese and English rule-based digest for read-only IMAP messages."""

import re
from collections import Counter

DEFAULT_LIMIT = 5
MAX_LIMIT = 20
SEGMENT_CHARS = 3000
MAX_SEGMENTS = 10
MAX_TODOS = 5
MAX_DEADLINES = 5
MAX_SNIPPET = 160
MAX_SUMMARY = 140

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]")
_QUOTE_SEP_RE = re.compile(
    r"^(?:"
    r"-{2,}\s*(?:Original Message|Forwarded message|原始邮件|转发的邮件)\s*-{2,}"
    r"|On\s+.{4,160}\s+wrote:\s*"
    r"|在\s*.{4,160}\s*写道\s*[:：]\s*"
    r"|发自我的(?:iPhone|iPad|Android|手机|华为|小米|网易邮箱).*"
    r"|Sent from my .*"
    r")$",
    re.IGNORECASE,
)
_ON_LINE_RE = re.compile(r"^On\s+.{4,140}$", re.IGNORECASE)
_WROTE_END_RE = re.compile(r".{0,120}\bwrote:\s*$", re.IGNORECASE)
_HEADER_START_RE = re.compile(r"^(?:From|发件人)\s*[:：]\s*\S", re.IGNORECASE)
_HEADER_CONT_RE = re.compile(
    r"^(?:Sent|Date|To|Cc|Subject|发送时间|时间|日期|收件人|抄送|主题)\s*[:：]",
    re.IGNORECASE,
)
_INLINE_QUOTE_RE = re.compile(r"^\s*(?:>+|\|\s)")
_SIG_SEP_RE = re.compile(r"^--\s*$")
_GREETING_RE = re.compile(
    r"^(?:"
    r"(?:各位(?:好|老师|同学|同事)?|老师(?:好|您好)?|同学(?:好|们好)?|大家(?:好)?|您好|你好)"
    r"|(?:hi|hello|dear)\b[^.!?。！？]{0,40}"
    r")\s*[,，:：!！]?\s*$",
    re.IGNORECASE,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|(?<=\.)\s+(?=[A-Z\u4e00-\u9fff])")

_NEGATION_RE = re.compile(
    r"(?:"
    r"无需|不用再?|不必|不需要|不须|无须|免于|不再需要|暂不|暂无需|暂不用|"
    r"请勿|切勿|不要(?!忘)|勿|(?<![分特区])别(?!忘)|已取消|取消(?:了|本次)?|已作废|已完成|已办结|已解决|已提交完成|"
    r"仅供参考|仅作通知|仅通知|知悉即可|了解即可|无截止(?:时间|日期)|没有截止(?:时间|日期)"
    r"|\b(?:no\s+(?:action|need|reply|response|further\s+action|deadline)\b|"
    r"not\s+(?:required|needed|necessary)\b|"
    r"(?:do|does|did)\s+not\s+(?:need|have\s+to|reply|respond|submit|send|attend|click|take\s+action)\b|"
    r"(?:don|doesn|didn)['’]t\s+(?:need|have\s+to|reply|respond|submit|send|attend|click)\b|"
    r"need\s+not\b|no\s+longer\s+(?:needed|required|due)\b|"
    r"fyi\s+only\b|for\s+your\s+information\s+only\b|"
    r"cancell?ed\b|already\s+(?:completed|done|submitted|resolved)\b)"
    r")",
    re.IGNORECASE,
)

_ZH_ACTION_VERBS = (
    r"回复|确认|提交|发送|填写|签署|签字|审批|审核|核对|修改|补充|更新|参加|出席|报名|缴费|支付|"
    r"处理|反馈|完成|准备|上传|下载|领取|安排|联系|预约|验收|评审|答辩|报送|登记|查收并|回执|交付"
)
_ZH_ACTION_RE = re.compile(
    rf"(?:(?:请(?:各位|大家|同学|老师|务必|尽快|及时|于|在|按时|协助|帮忙|查收并|核对并|确认并)?|"
    rf"务必|需要(?:您|你|各位|大家)?|需(?:要|于|在)?|麻烦|烦请|敬请|并(?:请|于|在)|"
    rf"待(?:办|处理|确认|审批|审核|回复|提交|签署|完善)).{{0,24}}(?:{_ZH_ACTION_VERBS})"
    rf"|待办|行动项|需要跟进|需跟进|跟进事项|尽快回复|尽快确认|尽快处理|按时提交|按时完成)"
)
_EN_ACTION_VERBS = (
    r"reply|respond|confirm|submit|send|fill(?:\s+out)?|complete|sign|approve|review|check|verify|"
    r"update|attend|join|register|pay|upload|prepare|schedule|share|provide|deliver|return|finalize|"
    r"acknowledge|advise|rsvp|follow\s+up"
)
_EN_ACTION_RE = re.compile(
    rf"\b(?:(?:please|kindly|must|need\s+to|needs\s+to|required\s+to|remember\s+to|make\s+sure\s+to|"
    rf"don't\s+forget\s+to)\b.{{0,32}}\b(?:{_EN_ACTION_VERBS})\b"
    rf"|(?:action\s+required|action\s+item|response\s+required|todo|to-do|please\s+let\s+(?:us|me)\s+know|"
    rf"rsvp\s+by)\b)",
    re.IGNORECASE,
)

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_WEEKDAY_EN = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Mon|Tue|Wed|Thu|Fri|Sat|Sun)"
_CLAUSE_SPLIT_RE = re.compile(
    rf"(?:，|但是?|不过|然而|\b(?:but|however)\b|,(?!\s*(?:{_MONTH}\b|\d{{4}}\b)))",
    re.IGNORECASE,
)
_TIME_ZH = (
    r"(?:\s*(?:(?:上午|下午|晚上|中午|凌晨)\s*)?\d{1,2}\s*(?:[:：]\d{2}|[点时](?:\s*\d{1,2}\s*分?|半)?))"
)
_TIME_EN = r"(?:\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:AM|PM))"

_DATE_CORE = (
    r"(?:"
    r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?"
    rf"|(?:\d{{4}}\s*年\s*)?\d{{1,2}}\s*月\s*\d{{1,2}}\s*[日号]{_TIME_ZH}?"
    rf"|(?:{_WEEKDAY_EN},?\s+)?{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?{_TIME_EN}?"
    rf"|\d{{1,2}}\s+{_MONTH}(?:\s+\d{{4}})?{_TIME_EN}?"
    rf"|(?:今天|今日|明天|明日|后天|(?:本|这|下下?|上上?)?(?:周|星期)[一二三四五六日天]){_TIME_ZH}?"
    rf"|(?:today|tomorrow|EOD|end\s+of\s+(?:the\s+)?(?:day|week)|(?:(?:this|next)\s+)?{_WEEKDAY_EN})\b{_TIME_EN}?"
    r")"
)

# Reply wording is distinct from a task (e.g. uploading a file). Waivers
# come first so "no response required" is not matched as a positive request.
_ZH_REPLY = r"(?:回复|回覆|回信|回邮|复函|答复)"
INHERITED_SUBJECT = re.compile(r"^(?:(?:re|fwd?)(?:\[\d{1,3}\])?|回复|答复|回覆|转发|轉寄)\s*[:：]", re.I)
_WAIVER = (
    rf"(?:无需|无须|不必|不用|不需要|请勿|不要|勿)\s*(?:您|你)?\s*(?:再|另行|专门|单独|直接)?\s*{_ZH_REPLY}"
    r"|\b(?:no\s+(?:(?:further|additional|immediate|written|email)\s+){0,2}"
    r"(?:reply|response)\s+(?:is\s+)?(?:requested|needed|required|necessary|expected)"
    r"|(?:reply|response)\s+is\s+not\s+(?:requested|required|needed|necessary|expected)"
    r"|(?:no\s+need\s+(?:for\s+you\s+)?to|do(?:\s+not|n['’]t)(?:\s+(?:need|have)\s+to)?)\s+"
    r"(?:directly\s+)?(?:reply|respond|write\s+back))\b"
)
_REQUEST = (
    rf"(?:(?<!申)请|麻烦|能否|可否|务必)\s*(?:您|你|各位|大家)?\s*"
    rf"(?:(?:在|于)?\s*(?:{_DATE_CORE}\s*(?:之?前)?|收到(?:本|此|该)?(?:邮件|通知|信件)?后"
    rf"(?:\s*\d{{1,3}}\s*(?:小时|天|日)内)?)\s*)?"
    rf"(?:尽快|及时|直接|以邮件形式)?\s*{_ZH_REPLY}"
    r"|\b(?:(?:please|kindly|(?:could|would|can)\s+you(?:\s+please)?)\s+"
    r"(?:reply|respond|write\s+back|email\s+(?:me|us))"
    r"|^(?:(?:a|your)\s+)?(?:reply|response)\s+(?:is\s+)?(?:requested|required))\b"
)
_REPLY_CUE = re.compile(rf"(?P<waiver>{_WAIVER})|(?P<request>{_REQUEST})", re.IGNORECASE)
_REPLY_QUALIFIER = re.compile(
    r"如果|若|如有|如需|如遇|如未|如无|如已|如您|除非|否则|(?:系统|问卷|表单|平台|群聊)(?:中|里|内|上)"
    r"|\b(?:if|unless|only\s+when|in\s+case|portal|survey|online\s+form)\b", re.IGNORECASE,
)
_REPLY_REPORTED = re.compile(
    r"(?:(?:我们|咱们|他们|她们|本人|我|他|她)(?:也|都|通常|一般)?|\b(?:I|we|they|he|she)(?:\s+usually)?)\s*$",
    re.I,
)
_REPLY_DELAY = re.compile(r"暂时|目前|暂不|立刻|立即|马上|\b(?:yet|immediate(?:ly)?|until|for now|right away)\b", re.I)
_REPLY_STATES = ("requested", "not_requested", "review", "not_detected")

_DEADLINE_PATTERNS = (
    re.compile(
        rf"(?:截止(?:时间|日期)?|截至|到期(?:时间|日期)?|有效期至|最晚|最迟|不晚于|不得晚于)"
        rf"\s*(?:为|是|至|到|于|[:：])?\s*(?P<m>{_DATE_CORE})",
        re.IGNORECASE,
    ),
    re.compile(rf"(?P<m>{_DATE_CORE})\s*(?:前|之前|以前|截止|截至)", re.IGNORECASE),
    re.compile(
        rf"\b(?:due(?:\s+(?:by|on|date))?|deadline(?:\s+(?:is|on))?|no\s+later\s+than|"
        rf"cutoff|expires?(?:\s+on)?|"
        rf"(?:submit|reply|respond|confirm|rsvp|complete|return|send|pay|register|upload|finish|deliver)"
        rf"\s+(?:it\s+|this\s+)?(?:by|before))\b\s*[:：]?\s*(?P<m>{_DATE_CORE})",
        re.IGNORECASE,
    ),
    re.compile(rf"\b(?:by|before)\b\s+(?P<m>{_DATE_CORE})", re.IGNORECASE),
)
_EN_DEADLINE_CTX_RE = re.compile(
    rf"\b(?:due|deadline|cutoff|expires?|please|must|need|required|{_EN_ACTION_VERBS})\b",
    re.IGNORECASE,
)

_CODE_RE = re.compile(
    r"验证码|动态(?:码|口令|密码)|校验码|授权码|一次性密码|登录码|安全码|"
    r"\b(?:(?:verification|security|login|sign[- ]?in|authentication)\s+code|one[- ]time\s+(?:password|code)|otp|2fa)\b",
    re.IGNORECASE,
)
_SECURITY_RE = re.compile(
    r"登录提醒|登录异常|异地登录|密码重置|重置密码|安全警报|安全提醒|二次验证|账单提醒|电子发票|"
    r"\b(?:password\s+reset|security\s+alert|sign-?in\s+alert|suspicious\s+login)\b",
    re.IGNORECASE,
)
_PROMO_RE = re.compile(
    r"(?:退订|取消订阅|优惠券|限时折扣|立减|满减|促销|会员专享|广告|营销邮件|不再接收此类邮件|"
    r"\b(?:unsubscribe|newsletter|special\s+offer|discount|promo(?:tion|tional)?|"
    r"sale\s+ends|limited\s+time\s+offer|marketing\s+preferences)\b)",
    re.IGNORECASE,
)
_MEETING_RE = re.compile(
    r"(?:会议邀请|日程邀请|腾讯会议|会议室|会议链接|视频会议|答辩安排|面试邀请|评审会|"
    r"\b(?:meeting\s+invite|calendar\s+invitation|zoom\s+meeting|teams\s+meeting|"
    r"google\s+meet|conference\s+call|agenda)\b)",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    return " ".join(_CTRL_RE.sub(" ", text).split())


def contains_code(text: str) -> bool:
    """Check before segmenting or stripping quotes, including soft-wrapped labels."""
    return bool(_CODE_RE.search(text) or ("\n" in text and _CODE_RE.search(text.replace("\n", ""))))


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _dedupe_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def _excerpt(text: str, start: int) -> str:
    """Keep the match visible even when a sentence is longer than the snippet."""
    if len(text) <= MAX_SNIPPET:
        return text
    left = max(0, start - 40)
    prefix = "…" if left else ""
    return prefix + _truncate(text[left:], MAX_SNIPPET - len(prefix))


def strip_quotes(text: str) -> tuple[str, bool]:
    """Remove quoted previous messages and standard signatures from plain text."""
    lines = text.splitlines()
    kept: list[str] = []
    had_quote = False
    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped:
            kept.append("")
            continue
        if _QUOTE_SEP_RE.match(stripped):
            had_quote = True
            break
        if (
            _ON_LINE_RE.match(stripped)
            and idx + 1 < len(lines)
            and _WROTE_END_RE.match(lines[idx + 1].strip())
        ):
            had_quote = True
            break
        if _HEADER_START_RE.match(stripped):
            lookahead = lines[idx + 1 : idx + 4]
            if any(_HEADER_CONT_RE.match(line.strip()) for line in lookahead):
                had_quote = True
                break
        if _SIG_SEP_RE.match(stripped) and any(line.strip() for line in kept):
            break
        if _INLINE_QUOTE_RE.match(raw):
            had_quote = True
            continue
        kept.append(raw)
    return "\n".join(kept).strip(), had_quote


def _sentences(text: str) -> list[str]:
    result: list[str] = []
    for line in text.splitlines():
        line = _clean(line)
        if not line:
            continue
        for part in _SENTENCE_SPLIT_RE.split(line):
            item = part.strip()
            if item:
                result.append(item)
    return result


def _clauses(sentence: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_SPLIT_RE.split(sentence) if part.strip()]


def _extract_deadlines(clause: str) -> list[str]:
    found: list[str] = []
    for idx, pattern in enumerate(_DEADLINE_PATTERNS):
        if idx == 3 and not _EN_DEADLINE_CTX_RE.search(clause):
            continue
        for match in pattern.finditer(clause):
            mention = _clean(match.group("m")).strip(" ,，.。:：;；")
            if mention:
                found.append(mention)
    return found


def _reply_signal(sources: list[tuple[str, str]], *, withheld: bool) -> dict:
    """Describe explicit wording, not whether the mailbox owner owes or has sent a reply."""
    if withheld:
        return {"status": "review", "evidence": []}
    evidence = {}
    qualified = False
    for source, block in sources:
        # Join soft-wrapped lines before testing a request and its qualifier.
        # Keep subject and body separate. Quoted history was already removed.
        for sentence in _SENTENCE_SPLIT_RE.split(_clean(block)):
            conditional = bool(_REPLY_QUALIFIER.search(sentence))
            delayed = bool(_REPLY_DELAY.search(sentence))
            for cue in _REPLY_CUE.finditer(sentence):
                if _REPLY_REPORTED.search(sentence, max(0, cue.start() - 40), cue.start()):
                    if not any(pronoun in cue.group() for pronoun in ("您", "你")):
                        continue  # "We do not reply ..." describes the sender.
                kind = cue.lastgroup
                uncertain = conditional or (kind == "waiver" and delayed)
                qualified |= uncertain
                if kind not in evidence or uncertain and not evidence[kind][0]:
                    evidence[kind] = (uncertain, {
                        "kind": kind, "source": source, "snippet": _excerpt(sentence, cue.start()),
                    })
    if qualified or len(evidence) > 1:
        status = "review"
    elif "request" in evidence:
        status = "requested"
    elif "waiver" in evidence:
        status = "not_requested"
    else:
        status = "not_detected"
    return {"status": status, "evidence": [entry for _, entry in evidence.values()]}


def _brief_summary(fresh: str, body_status: str, had_quote: bool, attachment_count: int) -> str:
    if body_status == "no_text":
        if attachment_count:
            return f"无可读正文，包含 {attachment_count} 个附件。"
        return "无可读正文。"
    if body_status == "empty":
        return "正文为空。"
    if not fresh:
        return "仅有引用历史邮件，无新增正文。" if had_quote else "正文为空。"
    picked: list[str] = []
    for sent in _sentences(fresh):
        if not picked and _GREETING_RE.match(sent):
            continue
        picked.append(sent)
        if len(picked) >= 2 or len("；".join(picked)) >= MAX_SUMMARY:
            break
    if not picked:
        picked = _sentences(fresh)[:1]
    return _truncate(" ".join(picked), MAX_SUMMARY)


def _long_summary(fresh: str, brief: str, highlights: list[dict]) -> tuple[str, list[dict]]:
    """Split only for display. All decisions and evidence use the unsplit message."""
    if len(fresh) <= SEGMENT_CHARS:
        return brief, []
    # Anchor cuts to the original grid so short paragraphs don't consume the
    # segment budget. Prefer a nearby sentence end to cutting a date in half.
    start = 0
    segments = []
    focus = ""
    for target in range(SEGMENT_CHARS, len(fresh) + SEGMENT_CHARS, SEGMENT_CHARS):
        end = min(target, len(fresh))
        if end < len(fresh):
            tail = fresh[end - 240 : end]
            cut = max(tail.rfind(mark) for mark in ("\n", "。", "！", "？", ". ", "! ", "? "))
            if cut >= 0:
                end = end - len(tail) + cut + 1
        block = fresh[start:end].strip()
        # Match whole-message evidence in the segment where it ends. Include
        # enough left context for a clause spanning a hard cut in a long line.
        before = fresh[max(0, start - MAX_SNIPPET * 2):start]
        context = _clean(before + fresh[start:end])
        boundary = len(_clean(before))
        start = end
        if not block:
            continue
        # Prefer a concrete deadline, task or request over more introductory text.
        evidence = ""
        for item in highlights:
            if item["source"] != "body":
                continue
            key = item["snippet"].strip("…")
            pos = context.rfind(key)
            if key and pos >= 0 and pos + len(key) > boundary:
                evidence = item["snippet"]
                break
        if evidence:
            focus = evidence
        preview = _truncate(evidence, MAX_SUMMARY) if evidence else _brief_summary(block, "ok", False, 0)
        segments.append({"index": len(segments) + 1, "summary": preview})
    if focus and focus not in brief:
        brief = _truncate(_truncate(brief, 52) + " " + focus, MAX_SUMMARY)
    return brief, segments


def summarize_message(row: dict, record: dict | None) -> dict:
    """Summarize one message using local deterministic rules. Content is untrusted data."""
    subject = _clean((record or {}).get("subject", row.get("subject", "")))
    raw_body = (record or {}).get("body") or ""
    # Omit the whole subject and excerpt for recognized code messages. A code
    # may appear before its label or on another line, including in the subject.
    redacted = bool((record or {}).get("code_detected") or contains_code(subject) or contains_code(raw_body))
    if redacted:
        subject = "[验证信息已隐藏]"
    if not record or not record.get("ok"):
        return {
            "ok": False,
            "ref": row["ref"],
            "from": row.get("from", ""),
            "date": row.get("date", ""),
            "received_at": row.get("received_at"),
            "unread": row.get("unread"),
            "flagged": row.get("flagged"),
            "subject": subject,
            "redacted": redacted,
            "category": "unreadable",
            "reply_signal": {"status": "review", "evidence": []},
            "summary": "",
            "segments": [],
            "todos": [],
            "deadlines": [],
            "error": (record or {}).get("error", "无法读取此邮件的正文。"),
        }

    body_status = record.get("body_status", "empty")
    fresh, had_quote = strip_quotes(raw_body)
    attachment_count = len(record.get("attachments") or record.get("attachment_names") or ())

    combined_for_class = f"{subject}\n{fresh}".strip()
    is_security = redacted or bool(_SECURITY_RE.search(combined_for_class))
    is_promo = bool(_PROMO_RE.search(combined_for_class))
    is_meeting = bool(_MEETING_RE.search(combined_for_class))

    todos: list[dict] = []
    deadlines: list[dict] = []
    seen_todos: set[str] = set()
    seen_deadlines: set[str] = set()

    # A reply often keeps an obsolete request or deadline in its subject.
    inherited = INHERITED_SUBJECT.match(subject)
    sources = [("subject", subject)] if subject and not inherited else []
    if fresh:
        sources.append(("body", fresh))

    partial = bool(record.get("partial_message") or record.get("next_offset") is not None)
    reply_signal = _reply_signal(sources, withheld=is_security or is_promo or partial or body_status != "ok")
    sentences = (
        (name, sent) for name, content in sources
        for sent in (_sentences(content) if name == "body" else (content,))
    )
    for source_name, sentence in sentences:
        if is_security or is_promo:
            break
        for clause in _clauses(sentence):
            if _NEGATION_RE.search(clause) or re.search(_WAIVER, clause, re.I):
                continue
            action = _ZH_ACTION_RE.search(clause) or _EN_ACTION_RE.search(clause)
            if action:
                text = _excerpt(clause, action.start())
                key = _dedupe_key(text)
                if key and key not in seen_todos and len(todos) < MAX_TODOS:
                    seen_todos.add(key)
                    snippet = _excerpt(sentence, sentence.index(clause) + action.start())
                    todos.append({"text": text, "source": source_name, "snippet": snippet})
            for mention in _extract_deadlines(clause):
                dkey = _dedupe_key(mention)
                if dkey and dkey not in seen_deadlines and len(deadlines) < MAX_DEADLINES:
                    seen_deadlines.add(dkey)
                    snippet = _excerpt(clause, clause.index(mention))
                    deadlines.append({"mention": mention, "source": source_name, "snippet": snippet})

    # A direct reply request can be the only task (e.g. "Could you reply?").
    # Reuse the same matched evidence even when the phrase spans a soft line break.
    if not todos and reply_signal["status"] == "requested":
        entry = reply_signal["evidence"][0]
        todos.append({"text": entry["snippet"], "source": entry["source"], "snippet": entry["snippet"]})

    if is_security:
        category = "security"
    elif is_promo:
        category = "promotion"
    elif todos or deadlines:
        category = "action"
    elif is_meeting:
        category = "meeting"
    elif body_status in ("empty", "no_text") and not fresh:
        category = "empty"
    else:
        category = "notice"

    summary, segments = "验证类邮件，内容已隐藏。", []
    if not redacted:
        brief = _brief_summary(fresh, body_status, had_quote, attachment_count)
        summary, segments = _long_summary(fresh, brief, deadlines + todos + reply_signal["evidence"])

    return {
        "ok": True,
        "ref": record["ref"],
        "from": record.get("from", ""),
        "date": record.get("date", ""),
        "received_at": record.get("received_at"),
        "unread": record.get("unread"),
        "flagged": record.get("flagged"),
        "subject": subject,
        "category": category,
        "reply_signal": reply_signal,
        "redacted": redacted,
        "summary": summary,
        "segments": segments,
        "todos": todos,
        "deadlines": deadlines,
        "body_status": body_status,
        "partial_message": partial,
        "next_offset": record.get("next_offset"),
        "attachment_count": attachment_count,
    }


_PRIORITY_ORDER = ("high", "review", "normal", "low")


def _priority(item: dict) -> tuple[str, str]:
    """Return a reading suggestion and a fixed reason, never untrusted excerpts."""
    if not item["ok"]:
        return "review", "unreadable"
    if item["redacted"]:
        return "review", "verification"
    if item["category"] == "security":
        return "review", "security"
    if item["partial_message"]:
        return "review", "partial"
    if item["todos"] and item["deadlines"]:
        return "high", "task_and_deadline"
    if item["flagged"]:
        return "high", "flagged"
    if item["category"] == "promotion":
        return "low", "promotion"
    if item["todos"]:
        return "normal", "task"
    if item["deadlines"]:
        return "normal", "deadline"
    return "normal", item["category"]


def summarize_page(items: list[dict], priority_first: bool) -> dict:
    """Count only returned items. Stable grouping preserves the supplied order within a priority."""
    if priority_first:
        items.sort(key=lambda item: _PRIORITY_ORDER.index(item["priority"]))
    priorities = Counter(item["priority"] for item in items)
    reply_counts = Counter(item["reply_signal"]["status"] for item in items)
    return {
        "count": len(items),
        "failed": sum(not item["ok"] for item in items),
        "category_counts": dict(sorted(Counter(item["category"] for item in items).items())),
        "priority_counts": {key: priorities[key] for key in _PRIORITY_ORDER},
        "reply_signal_counts": {key: reply_counts[key] for key in _REPLY_STATES},
        "messages": items,
    }


def build_digest(
    rows: list[dict],
    records: list[dict],
    *,
    folder: str,
    unread_only: bool,
    limit: int,
    scanned: int,
    missing: int,
    priority_first: bool = False,
) -> dict:
    """Assemble per-message digests and category counts without modifying mailbox state."""
    by_ref = {rec["ref"]: rec for rec in records if isinstance(rec, dict) and "ref" in rec}
    items = [summarize_message(row, by_ref.get(row["ref"])) for row in rows]
    for item in items:
        item["priority"], item["priority_reason"] = _priority(item)
    return {
        "folder": folder,
        "unread_only": unread_only,
        "limit": limit,
        "scanned": scanned,
        "missing": missing,
        **summarize_page(items, priority_first),
    }
