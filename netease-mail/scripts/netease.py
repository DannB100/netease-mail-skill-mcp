"""Read-only NetEase inbox client. No arbitrary IMAP commands or destinations."""

import argparse
import hashlib
import imaplib
import json
import re
import ssl
import sys
from contextlib import contextmanager
from datetime import date
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

import pywintypes
import win32cred

TARGET = "netease-mail/imap/v1"
HOSTS = {
    d: "imap." + d for d in ("163.com", "126.com", "yeah.net", "vip.163.com", "vip.126.com", "188.com")
}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MAX_RAW = 4 * 1024 * 1024
HEADER_QUERY = "(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM DATE SUBJECT)])"


class MailError(Exception):
    """Only these messages may be passed to the caller."""


def host_for(address):
    local, _, domain = address.rpartition("@")
    if not re.fullmatch(r"[a-zA-Z0-9_.+-]{1,64}", local) or domain.lower() not in HOSTS:
        raise MailError("请填写完整的网易个人邮箱地址，暂不支持企业自定义域名。")
    return HOSTS[domain.lower()]


def credentials():
    try:
        entry = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC)
        return entry["UserName"], entry["CredentialBlob"].decode("utf-16-le")
    except pywintypes.error as exc:
        if exc.winerror == 1168:
            raise MailError(
                "尚未配置网易邮箱。请在本机运行 scripts/setup_mail.pyw，授权码不要发到聊天中。"
            ) from None
        raise MailError("无法访问当前用户的 Windows 凭据管理器。") from None
    except (KeyError, UnicodeError):
        raise MailError("本地凭据格式异常，请重新配置。") from None


def checked(response, message):
    status, data = response
    if status != "OK":
        raise MailError(message)
    return data


@contextmanager
def inbox(account=None):
    address, code = account or credentials()
    host = host_for(address)
    if not re.fullmatch(r"[!-~]{1,256}", code):
        raise MailError("请使用网易客户端授权码，检查是否包含空格。")
    try:
        with imaplib.IMAP4_SSL(
            host, 993, ssl_context=ssl.create_default_context(), timeout=30
        ) as client:
            try:
                client.login(address, code)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error:
                raise MailError("登录失败，请检查邮箱地址、客户端授权码和 IMAP 服务。") from None
            checked(
                client.xatom("ID", '("name" "netease-mail" "version" "1.0" "os" "Windows")'),
                "服务器未接受 IMAP ID。",
            )
            info = checked(
                client.select("INBOX", readonly=True), "只读打开收件箱失败，请检查网易的客户端访问限制。"
            )
            validity = client.response("UIDVALIDITY")[1][0]
            if not validity or not validity.isdigit():
                raise MailError("无法确认收件箱标识，请稍后重试。")
            prefix = hashlib.sha256(address.lower().encode() + b"/" + validity).hexdigest()[:16]
            yield client, prefix, int(info[0])
    except ssl.SSLError:
        raise MailError("TLS 连接或证书验证失败，请检查系统时间和网络。") from None
    except (TimeoutError, OSError, imaplib.IMAP4.abort):
        raise MailError(f"连接 {host}:993 超时或中断，请检查网络和代理能否访问 IMAP。") from None
    except imaplib.IMAP4.error:
        raise MailError("IMAP 请求被拒绝，请检查客户端访问权限。") from None


def check(account=None):
    with inbox(account) as (_, _, total):
        return {"connected": True, "inbox_count": total}


def date_arg(value):
    try:
        d = date.fromisoformat(value)
        if d.isoformat() != value:
            raise ValueError
    except ValueError:
        raise MailError("日期应为有效的 YYYY-MM-DD。") from None
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year:04d}"


def literals(data):
    # UID and FLAGS may follow the literal instead of preceding it.
    for i, item in enumerate(data):
        if not isinstance(item, tuple):
            continue
        meta, raw = item
        if i + 1 < len(data) and isinstance(data[i + 1], bytes):
            meta += b" " + data[i + 1]
        uid = re.search(rb"\bUID +([0-9]+)\b", meta, re.IGNORECASE)
        if not uid:
            raise MailError("服务器未返回邮件标识。")
        yield int(uid[1]), meta, raw


def headers(msg):
    return {key: " ".join(str(msg.get(key, "")).split())[:1024] for key in ("from", "subject", "date")}


def search(unread=False, since="", before="", sender="", subject="", limit=10, cursor=""):
    if not 1 <= limit <= 50:
        raise MailError("每页允许返回 1 到 50 封邮件。")
    args = ["UNSEEN" if unread else "ALL"]
    if since:
        args += ["SINCE", date_arg(since)]
    if before:
        args += ["BEFORE", date_arg(before)]
    if since and before and before <= since:
        raise MailError("截止日期须晚于起始日期。")
    with inbox() as (client, prefix, _):
        ceiling = parse_ref(cursor, prefix) if cursor else 2**32
        data = checked(client.uid("SEARCH", *args), "搜索失败，请缩小日期范围。")
        ids = sorted((int(x) for x in (data[0] or b"").split() if int(x) < ceiling), reverse=True)
        rows = []
        scanned = 0
        missing = 0
        # Decode locally so Chinese filters work even without server UTF-8 SEARCH.
        while scanned < min(len(ids), 200) and len(rows) < limit:
            size = 25 if sender or subject else min(25, limit - len(rows))
            batch = ids[scanned : min(scanned + size, 200)]
            data = checked(
                client.uid("FETCH", ",".join(map(str, batch)), HEADER_QUERY), "读取邮件头失败。"
            )
            fetched = {uid: (meta, raw) for uid, meta, raw in literals(data)}
            for uid in batch:
                scanned += 1
                if uid not in fetched:
                    missing += 1
                    continue
                meta, raw = fetched[uid]
                row = headers(BytesParser(policy=policy.default).parsebytes(raw, headersonly=True))
                if (
                    sender.casefold() not in row["from"].casefold()
                    or subject.casefold() not in row["subject"].casefold()
                ):
                    continue
                flags = re.search(rb"FLAGS\s+\(([^)]*)\)", meta, re.IGNORECASE)
                size_match = re.search(rb"RFC822\.SIZE\s+(\d+)", meta, re.IGNORECASE)
                row.update(
                    ref=f"{prefix}-{uid}",
                    unread=b"\\seen" not in flags[1].lower().split() if flags else None,
                    bytes=int(size_match[1]) if size_match else None,
                )
                rows.append(row)
                if len(rows) == limit:
                    break
        return {
            "messages": rows,
            "scanned": scanned,
            "missing": missing,
            "next_cursor": f"{prefix}-{ids[scanned - 1]}" if scanned < len(ids) else None,
        }


def parse_ref(ref, prefix):
    match = re.fullmatch(prefix + r"-([1-9][0-9]{0,9})", ref)
    if not match or int(match[1]) >= 2**32:
        raise MailError("邮件标识无效或收件箱已变化，请重新搜索。")
    return int(match[1])


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "template"):
            self.skip += 1
        if tag in ("br", "p", "div", "li", "tr", "td", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "template"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def body_text(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None or part.get_filename():
        return ""
    raw = part.get_payload(decode=True) or b""
    for encoding in (part.get_content_charset(), "utf-8", "gb18030"):
        if encoding:
            try:
                text = raw.decode(encoding)
                break
            except (LookupError, UnicodeError):
                continue
    else:
        text = raw.decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        parser = VisibleText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def read(ref, offset=0, max_chars=8000):
    if not 0 <= offset <= MAX_RAW or not 1 <= max_chars <= 30000:
        raise MailError("正文偏移量或长度超出范围，每页最多 30000 字符。")
    with inbox() as (client, prefix, _):
        uid = parse_ref(ref, prefix)
        data = checked(
            client.uid("FETCH", str(uid), f"(UID RFC822.SIZE BODY.PEEK[]<0.{MAX_RAW}>)"),
            "读取邮件失败。",
        )
        for found, meta, raw in literals(data):
            if found != uid:
                continue
            msg = BytesParser(policy=policy.default).parsebytes(raw)
            text = body_text(msg)
            size = re.search(rb"RFC822\.SIZE\s+(\d+)", meta, re.IGNORECASE)
            end = offset + max_chars
            return {
                **headers(msg),
                "ref": ref,
                "body": text[offset:end],
                "next_offset": end if end < len(text) else None,
                "partial_message": int(size[1]) > len(raw) if size else len(raw) >= MAX_RAW,
                "attachment_names": [p.get_filename()[:256] for p in msg.walk() if p.get_filename()][
                    :50
                ],
            }
        raise MailError("找不到此邮件，可能已移动或删除。")


def run(action, **params):
    try:
        return {"ok": True, **action(**params)}
    except MailError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:  # noqa: BLE001
        # Do not put raw server responses, message data or credentials in diagnostics.
        return {"ok": False, "error": "处理失败，可能是邮件格式或服务器响应异常。"}


def main():
    parser = argparse.ArgumentParser(description="只读查询网易邮箱收件箱")
    sub = parser.add_subparsers(required=True)
    sub.add_parser("check").set_defaults(action=check)
    s = sub.add_parser("search")
    s.set_defaults(action=search)
    s.add_argument("--unread", action="store_true")
    for name in ("since", "before", "sender", "subject", "cursor"):
        s.add_argument("--" + name, default="")
    s.add_argument("--limit", type=int, default=10)
    r = sub.add_parser("read")
    r.set_defaults(action=read)
    r.add_argument("ref")
    r.add_argument("--offset", type=int, default=0)
    r.add_argument("--max-chars", type=int, default=8000)
    result = run(**vars(parser.parse_args()))
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
