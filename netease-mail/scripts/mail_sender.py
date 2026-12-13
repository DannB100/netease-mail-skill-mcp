"""TLS-only student SMTP with single-use previews, verified attachments and explicit envelopes."""

import hashlib
import json
import os
import re
import secrets
import smtplib
import ssl
import time
from contextlib import suppress
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import mail_attachments
from mail_reader import MailError

STUDENT_DOMAIN = "stu.shmtu.edu.cn"
SMTP_HOST = "smtphz.qiye.163.com"
SMTP_PORT = 994
TTL = 600
INVALID = "预览已过期、已使用或内容发生变化，请重新预览。"


def address(value):
    if isinstance(value, str) and len(value) <= 254:
        local, _, domain = value.partition("@")
        if (
            re.fullmatch(r"[a-zA-Z0-9_+.-]{1,64}", local)
            and not local.startswith(".")
            and not local.endswith(".")
            and ".." not in local
            and "." in domain
            and all(
                re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
                for part in domain.split(".")
            )
        ):
            return local + "@" + domain.lower()
    raise MailError("请逐项提供完整的邮箱地址，不含显示名、逗号或换行。")


def student(sender):
    sender = address(sender)
    if sender.split("@")[1] != STUDENT_DOMAIN:
        raise MailError("当前仅支持上海海事大学学生邮箱发信。")
    return sender


def validate_fields(
    to, subject, body, cc=None, bcc=None, attachments=None, *, root=None, require_root=False
):
    groups = [to, [] if cc is None else cc, [] if bcc is None else bcc]
    if not all(isinstance(g, list) for g in groups) or not to or sum(map(len, groups)) > 20:
        raise MailError("to、cc、bcc 须为地址列表，至少一位收件人，合计最多 20 人。")
    to, cc, bcc = [[address(item) for item in group] for group in groups]
    recipients = to + cc + bcc
    if len({r.lower() for r in recipients}) != len(recipients):
        raise MailError("收件地址重复，请核对收件、抄送和密送列表。")
    if (
        not isinstance(subject, str)
        or not subject.strip()
        or len(subject) > 200
        or re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", subject)
    ):
        raise MailError("主题应为 1–200 个字符，不得包含换行或控制符。")
    if not isinstance(body, str) or not body.strip() or len(body) > 50000 or "\0" in body:
        raise MailError("请输入 1–50000 个字符的纯文本正文。")

    items = mail_attachments.validate_paths(attachments, root, require_root)
    return to, cc, bcc, items


def prepare(
    sender, to, subject, body, cc=None, bcc=None, attachments=None, *, root=None, require_root=False
):
    to, cc, bcc, items = validate_fields(
        to,
        subject,
        body,
        cc=cc,
        bcc=bcc,
        attachments=attachments,
        root=root,
        require_root=require_root,
    )
    sender = student(sender)
    metas, payloads = mail_attachments.load(items, root, require_root)
    message = {
        "sender": sender,
        "to": to,
        "cc": cc,
        "bcc": bcc,
        "subject": subject,
        "body": body,
        "attachments": metas,
    }
    return message, payloads


def draft(
    sender, to, subject, body, cc=None, bcc=None, attachments=None, *, root=None, require_root=False
):
    return prepare(
        sender,
        to,
        subject,
        body,
        cc=cc,
        bcc=bcc,
        attachments=attachments,
        root=root,
        require_root=require_root,
    )[0]


def ticket_path(message, token):
    root = Path(os.environ["LOCALAPPDATA"]) / "netease-mail" / "previews"
    payload = json.dumps([token, message], sort_keys=True).encode("ascii")
    return root / (hashlib.sha256(payload).hexdigest() + ".ticket")


def preview(message):
    token = secrets.token_hex(24)
    path = ticket_path(message, token)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob("*.ticket"):
            with suppress(OSError):
                if (
                    re.fullmatch(r"[0-9a-f]{64}\.ticket", old.name)
                    and time.time() - old.stat().st_mtime > TTL
                ):
                    old.unlink()
        path.touch(exist_ok=False)
    except OSError:
        raise MailError("无法保存本机预览标识。") from None
    return {"preview": message, "confirmation": token, "expires_in_seconds": TTL}


def consume(message, confirmation):
    if not isinstance(confirmation, str) or not re.fullmatch("[0-9a-f]{48}", confirmation):
        raise MailError(INVALID)
    path = ticket_path(message, confirmation)
    try:
        age = time.time() - path.stat().st_mtime
        path.unlink()  # Only one caller can claim a preview, even across processes.
    except OSError:
        raise MailError(INVALID) from None
    if not 0 <= age < TTL:
        raise MailError(INVALID)


def encode(message, payloads=()):
    expected = message.get("attachments", ())
    if len(payloads) != len(expected):
        raise MailError(INVALID)
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = message["sender"]
    msg["To"] = ", ".join(message["to"])
    if message["cc"]:
        msg["Cc"] = ", ".join(message["cc"])
    msg["Subject"] = message["subject"]
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=STUDENT_DOMAIN)
    if reply := message.get("reply"):
        msg["In-Reply-To"] = reply["in_reply_to"]
        msg["References"] = " ".join(reply["references"])
    msg.set_content(message["body"], charset="utf-8", cte="base64")
    for meta, (name, maintype, subtype, raw) in zip(expected, payloads, strict=True):
        if (
            meta["name"] != name
            or meta["size"] != len(raw)
            or meta["content_type"] != f"{maintype}/{subtype}"
            or meta["sha256"] != hashlib.sha256(raw).hexdigest()
        ):
            raise MailError(INVALID)
        msg.add_attachment(raw, maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes(), str(msg["Message-ID"])


def submit(account, message=None, confirmation=None, payloads=()):
    sender, code = account
    sender = student(sender)
    if not re.fullmatch(r"[!-~]{1,256}", code):
        raise MailError("请检查本机客户端授权密码。")
    if message is not None:
        if message["sender"] != sender:
            raise MailError(INVALID)
        wire, mid = encode(message, payloads)
        consume(message, confirmation)
    smtp = None
    transmitting = False
    try:
        smtp = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(), timeout=30)
        smtp.login(sender, code)
        if message is None:
            return {"connected": True, "host": SMTP_HOST, "port": SMTP_PORT}
        recipients = message["to"] + message["cc"] + message["bcc"]
        if smtp.mail(sender)[0] != 250:
            raise MailError("SMTP 拒绝发件人，未发送。")
        for dest in recipients:
            if smtp.rcpt(dest)[0] not in (250, 251):
                raise MailError("SMTP 拒绝了部分或全部收件地址，整封邮件未发送。")
        transmitting = True
        if smtp.data(wire)[0] != 250:
            raise MailError("SMTP 未接受邮件，请检查发信限制。")
        return {
            "accepted": True,
            "message_id": mid,
            "recipient_count": len(recipients),
            "attachment_count": len(payloads),
        }
    except smtplib.SMTPAuthenticationError:
        raise MailError("SMTP 登录失败，请检查客户端授权密码和学校邮箱 SMTP 权限。") from None
    except smtplib.SMTPDataError:
        raise MailError("SMTP 拒绝接收邮件内容，未发送。") from None
    except OSError:
        if transmitting:
            raise MailError(
                f"提交后连接中断，结果未知，切勿自动重发。请核对 Message-ID {mid}。"
            ) from None
        raise MailError("SMTP 加密连接或认证失败，未发送。") from None
    finally:
        if smtp is not None:
            with suppress(OSError):
                smtp.quit()
            with suppress(OSError):
                smtp.close()
