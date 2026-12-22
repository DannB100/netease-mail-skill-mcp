"""Render editable Chinese acknowledgements locally, without mailbox access."""

import re
from typing import Literal, get_args

from mail_digest import INHERITED_SUBJECT, strip_quotes

Style = Literal["formal", "concise", "polite"]
STYLES = get_args(Style)

_NO_REPLY = re.compile(
    r"(?:无[须需]|不必|不用|请勿|不要|不需要)\s*(?:直接)?\s*(?:回复|回信)"
    r"|\b(?:do not reply|please don't reply|no (?:reply|response) (?:is )?(?:required|needed|necessary))\b",
    re.I,
)
_INVITE = re.compile(
    r"会议邀请|日程邀请|面试邀请|邀请.{0,12}(?:参加|出席)|请.{0,8}(?:参会|出席)"
    r"|(?:回复|回信|确认)\s*(?:确认)?\s*是否(?:能|可以)?(?:参加|参会|出席)"
    r"|\b(?:meeting invit(?:e|ation)|calendar invitation|rsvp|please attend)\b", re.I
)
_CANCELLED = re.compile(r"取消|作废|延期|改期|\b(?:cancell?ed|postponed|rescheduled)\b", re.I)
_SUBMIT = re.compile(r"提交|报送|上传|\b(?:submit|upload)\b", re.I)

# Keep free-form instructions, links and quoted text out of the suggested body.
_TEXT = {
    "formal": {
        "notice": "您好，\n\n来信已收悉，感谢您告知相关情况。",
        "invitation": "您好，\n\n感谢您的邀请。是否能够出席，尚需核对日程后再作确认。",
        "submission": "您好，\n\n已收到您的通知，具体提交要求还需进一步核对。",
        "action": "您好，\n\n来信已收悉。您提到的事项尚需进一步核实。",
        "date": "我已留意来信中提到的时间「{}」。",
    },
    "concise": {
        "notice": "收到，谢谢。",
        "invitation": "谢谢邀请，能否出席还需核对日程。",
        "submission": "收到，提交要求还需核对。",
        "action": "收到，具体安排还需核实。",
        "date": "已留意「{}」。",
    },
    "polite": {
        "notice": "您好，\n\n您的邮件已收到，谢谢告知。",
        "invitation": "您好，\n\n谢谢您的邀请！我还需要看一下日程，暂时无法确认是否参加。",
        "submission": "您好，\n\n谢谢您的提醒！我还需要核对一下具体的提交要求。",
        "action": "您好，\n\n来信已收到，谢谢提醒。相关事项我还需要进一步核实。",
        "date": "您提到的时间「{}」我也留意到了。",
    },
}


def render(info: dict, body: str, style: Style) -> tuple[str, list[str]]:
    fresh, _ = strip_quotes(body)
    subject = info["subject"]
    text = fresh if INHERITED_SUBJECT.match(subject) else f"{subject}\n{fresh}"
    notes = []
    signal = info.get("reply_signal", {})
    if _NO_REPLY.search(text) or any(e["kind"] == "waiver" for e in signal.get("evidence", [])):
        notes.append("原信可能注明无需回复，请先确认是否需要回信。")
    elif signal.get("status") == "review" and signal.get("evidence"):
        notes.append("回信要求可能有条件或指定了其他渠道，请核对后再决定是否回复。")
    dates = info["deadlines"]
    if len(dates) > 1:
        notes.append("原信提到多个截止时间，请核对各自对应的事项。")
    if info["partial_message"]:
        notes.append("原信未读完整，请核对全文后再决定如何回复。")
    changed = _CANCELLED.search(text)
    if changed:
        notes.append("原信可能涉及取消或改期，请核对最新安排。")

    kind = "notice"
    if not info["partial_message"] and not changed:
        if _INVITE.search(text):
            kind = "invitation"
        elif any(_SUBMIT.search(item["text"]) for item in info["todos"]):
            kind = "submission"
        elif info["category"] == "action":
            kind = "action"
    phrases = _TEXT[style]
    reply = phrases[kind]
    if len(dates) == 1 and not info["partial_message"] and not changed:
        reply += phrases["date"].format(dates[0]["mention"])
    return reply, notes
