"""TLS-only NetEase SMTP with single-use previews, verified attachments and explicit envelopes."""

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
from mail_approval import approve
from mail_providers import address, resolve
from mail_reader import MailError

TTL = 600
INVALID = "预览已过期、已使用或内容发生变化，请重新预览。"


def read_only():
    return os.environ.get("NETEASE_MAIL_READ_ONLY", "").strip().casefold() not in ("", "0", "false", "off")


def require_sending():
    if read_only():
        raise MailError("已启用全局只读模式，不允许 SMTP 或发信预览。")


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
    sender,
    to,
    subject,
    body,
    cc=None,
    bcc=None,
    attachments=None,
    *,
    root=None,
    require_root=False,
    profile="auto",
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
    sender = address(sender)
    service = resolve(sender, profile)
    metas, payloads = mail_attachments.load(items, root, require_root)
    message = {
        "sender": sender,
        "smtp": f"{service.smtp_host}:{service.smtp_port}",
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
    # Bind issuance time to the random token and draft digest. Windows file
    # timestamps may be slightly ahead of time.time() on a fresh write.
    token = f"{int(time.time() * 1000):012x}" + secrets.token_hex(18)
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
        path.unlink()  # Only one caller can claim a preview, even across processes.
    except OSError:
        raise MailError(INVALID) from None
    created = int(confirmation[:12], 16) / 1000
    if not 0 <= time.time() - created < TTL:
        raise MailError(INVALID)
    return created + TTL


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
    msg["Message-ID"] = make_msgid(domain=message["sender"].split("@")[1])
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
    require_sending()
    sender, code = account
    sender = address(sender)
    service = resolve(sender, getattr(account, "profile", "auto"))
    if not re.fullmatch(r"[!-~]{1,256}", code):
        raise MailError("请检查本机客户端授权密码。")
    if message is not None:
        if (
            message["sender"] != sender
            or message.get("smtp") != f"{service.smtp_host}:{service.smtp_port}"
        ):
            raise MailError(INVALID)
        wire, mid = encode(message, payloads)
        expires_at = consume(message, confirmation)
        if not approve(message, expires_at) or time.time() >= expires_at:
            raise MailError("未获本机确认或预览已过期，未发送。请重新预览。")
    smtp = None
    transmitting = False
    try:
        smtp = smtplib.SMTP_SSL(
            service.smtp_host, service.smtp_port, context=ssl.create_default_context(), timeout=30
        )
        smtp.login(sender, code)
        if message is None:
            return {"connected": True, "host": service.smtp_host, "port": service.smtp_port}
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
            "delivery": "unverified",
            "message_id": mid,
            "recipient_count": len(recipients),
            "attachment_count": len(payloads),
        }
    except smtplib.SMTPAuthenticationError:
        raise MailError("SMTP 登录失败，请检查客户端授权密码、邮箱服务区和 SMTP 权限。") from None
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
