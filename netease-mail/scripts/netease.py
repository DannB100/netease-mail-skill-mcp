"""NetEase IMAP and approved SMTP operations."""

import argparse
import hashlib
import imaplib
import json
import re
import ssl
import sys
from contextlib import contextmanager

import mail_accounts
import mail_digest
import mail_incoming
import mail_providers
import mail_sender
import win32cred  # noqa: F401 - setup compatibility
from imapclient.imap_utf7 import decode as decode_folder
from imapclient.imap_utf7 import encode as encode_folder
from imapclient.response_parser import parse_response
from mail_reader import (
    BATCH_SECTION,
    MAX_SECTION,
    MailError,
    checked,
    criteria,
    parse_ref,
    read_messages,
    reply_context,
    search_page,
)

TARGET = "netease-mail/imap/v1"
IMAP_PORT = 993
STUDENT_DOMAIN = mail_providers.STUDENT_DOMAIN


def host_for(address, profile="auto"):
    return mail_providers.resolve(address, profile).imap_host


def credentials():
    return mail_accounts.credentials(TARGET)


@contextmanager
def connection(account=None):
    account = account or credentials()
    address, code = account
    service = mail_providers.resolve(address, getattr(account, "profile", "auto"))
    host = service.imap_host
    if not re.fullmatch(r"[!-~]{1,256}", code):
        raise MailError("请使用网易客户端授权码，检查是否包含空格。")
    try:
        with imaplib.IMAP4_SSL(
            host, service.imap_port, ssl_context=ssl.create_default_context(), timeout=30
        ) as client:
            try:
                client.login(address, code)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error:
                if address.lower().endswith("@" + STUDENT_DOMAIN):
                    raise MailError(
                        "学生邮箱登录失败。请使用完整地址，并在网页版「设置 → 客户端设置」"
                        "确认 IMAP 已开启，使用新生成的客户端授权密码。"
                    ) from None
                raise MailError("登录失败，请检查邮箱地址、客户端授权码、服务区及 IMAP 权限。") from None
            checked(
                client.xatom("ID", '("name" "netease-mail" "version" "1.1" "os" "Windows")'),
                "服务器未接受 IMAP ID。",
            )
            yield client, address.lower()
    except ssl.SSLError:
        raise MailError("TLS 连接或证书验证失败，请检查系统时间和网络。") from None
    except (TimeoutError, OSError, imaplib.IMAP4.abort):
        raise MailError(f"连接 {host}:{IMAP_PORT} 超时或中断，请检查网络和代理能否访问 IMAP。") from None
    except imaplib.IMAP4.error:
        raise MailError("IMAP 请求被拒绝，请检查客户端访问权限。") from None


def mailbox_name(folder):
    if not folder.strip() or len(folder) > 512 or re.search(r"[\x00-\x1f\x7f]", folder):
        raise MailError("文件夹名称无效，请从 folders 的结果中选择。")
    if folder.upper() == "INBOX":
        return "INBOX"
    name = encode_folder(folder).decode("ascii")
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def list_folders():
    with connection() as (client, _):
        data = checked(client.list(), "无法获取邮件文件夹列表。")
        items = parse_response(data)
        folders = []
        for flags, raw_name in zip(items[::3], items[2::3]):
            flags = {flag.lower() for flag in flags}
            if b"\\noselect" in flags or b"\\nonexistent" in flags:
                continue
            name = decode_folder(raw_name) if isinstance(raw_name, bytes) else str(raw_name)
            roles = [
                f[1:].decode("ascii")
                for f in flags
                if f
                in (b"\\sent", b"\\drafts", b"\\junk", b"\\trash", b"\\archive", b"\\all", b"\\flagged")
            ]
            folders.append({"name": name, "roles": sorted(roles)})
        return {"folders": folders}


@contextmanager
def inbox(account=None, folder="INBOX"):
    mailbox = mailbox_name(folder)
    account = account or credentials()
    with connection(account) as (client, address):
        info = checked(
            client.select(mailbox, readonly=True),
            "只读打开文件夹失败，请检查文件夹名称和网易的客户端访问限制。",
        )
        validity = client.response("UIDVALIDITY")[1][0]
        if not validity or not validity.isdigit():
            raise MailError("无法确认文件夹标识，请稍后重试。")
        # Preserve references from v1 for INBOX. A UID only identifies a message
        # within an account, folder and UIDVALIDITY epoch.
        scope = address.encode() + b"/" + validity
        profile = getattr(account, "profile", "auto")
        if profile != "auto":
            scope += b"/" + host_for(address, profile).encode("ascii")
        if mailbox != "INBOX":
            scope += b"/" + mailbox.encode("ascii")
        prefix = hashlib.sha256(scope).hexdigest()[:16]
        yield client, prefix, int(info[0])


def check(account=None):
    with inbox(account) as (_, _, total):
        return {"connected": True, "inbox_count": total}


def search(
    unread=False,
    since="",
    before="",
    sender="",
    subject="",
    limit=10,
    cursor="",
    folder="INBOX",
    flagged=False,
    recipient="",
    body="",
):
    if len(body) > 256 or (body and not body.strip()):
        raise MailError("正文关键词须为 1–256 个字符，不能全为空白。")
    if not 1 <= limit <= 50:
        raise MailError("每页允许返回 1 到 50 封邮件。")
    if len(cursor) > 64 or max(len(sender), len(subject), len(recipient)) > 1024:
        raise MailError("翻页标识或筛选词过长。")
    args = criteria(unread, since, before, flagged)
    with inbox(folder=folder) as (client, prefix, total):
        page = search_page(
            client,
            prefix,
            total,
            args,
            sender,
            subject,
            limit,
            cursor,
            recipient=recipient,
            body=body,
            show_to=folder.upper() != "INBOX",
        )
        return {"folder": folder, **page}


def read(ref, offset=0, max_chars=8000, folder="INBOX"):
    if not 0 <= offset <= MAX_SECTION or not 1 <= max_chars <= 30000:
        raise MailError("正文偏移量或长度超出范围，每页最多 30000 字符。")
    parse_ref(ref)
    with inbox(folder=folder) as (client, prefix, _):
        message = read_messages(
            client, prefix, [ref], offset, max_chars, show_to=folder.upper() != "INBOX"
        )[0]
        if not message.pop("ok"):
            raise MailError(message["error"])
        return {"folder": folder, **message}


def read_many(refs, max_chars=2000, folder="INBOX"):
    if not 1 <= len(refs) <= 10 or not 1 <= max_chars <= 3000:
        raise MailError("每次可批量读取 1 到 10 封，每封最多 3000 字符。")
    for ref in refs:
        parse_ref(ref)
    if len(set(refs)) != len(refs):
        raise MailError("批量读取时请去除重复邮件标识。")
    with inbox(folder=folder) as (client, prefix, _):
        messages = read_messages(client, prefix, refs, 0, max_chars, show_to=folder.upper() != "INBOX")
        return {"folder": folder, "messages": messages, "failed": sum(not m["ok"] for m in messages)}


def digest(unread=False, limit=mail_digest.DEFAULT_LIMIT, folder="INBOX", cursor=""):
    if not isinstance(unread, bool):
        raise MailError("unread 参数须为布尔值。")
    if type(limit) is not int or not 1 <= limit <= mail_digest.MAX_LIMIT:
        raise MailError(f"收件摘要支持 1 到 {mail_digest.MAX_LIMIT} 封邮件。")
    if not isinstance(cursor, str) or len(cursor) > 64 or "-" in cursor:
        raise MailError("请使用相同筛选条件下的摘要翻页标识。")
    mailbox_name(folder)
    args = criteria(unread, "", "", False)
    show_to = folder.upper() != "INBOX"
    with inbox(folder=folder) as (client, prefix, total):
        page = search_page(client, prefix, total, args, "", "", limit, cursor, show_to=show_to)
        rows = page["messages"]
        refs = [row["ref"] for row in rows]
        records = []
        for start in range(0, len(refs), 10):
            records.extend(
                read_messages(
                    client,
                    prefix,
                    refs[start : start + 10],
                    0,
                    mail_digest.DIGEST_MAX_CHARS,
                    show_to=show_to,
                    cap=BATCH_SECTION,
                )
            )
    result = mail_digest.build_digest(
        rows,
        records,
        folder=folder,
        unread_only=unread,
        limit=limit,
        scanned=page["scanned"],
        missing=page["missing"],
    )
    return {**result, "next_cursor": page["next_cursor"]}


def _receive(ref, index, folder, extract):
    parse_ref(ref)
    if type(index) is not int or not 1 <= index <= 50:
        raise MailError("附件编号须为 1–50。")
    with inbox(folder=folder) as (client, prefix, _):
        return mail_incoming.receive(client, prefix, ref, index, extract=extract)


def read_attachment(ref, index, folder="INBOX", offset=0, max_chars=8000):
    if not 0 <= offset < 200000 or not 1 <= max_chars <= 30000:
        raise MailError("附件文本偏移量或长度超出范围。")
    part = _receive(ref, index, folder, True)
    return {"folder": folder, **mail_incoming.text_page(part, offset, max_chars)}


def download_attachment(ref, index, directory, folder="INBOX"):
    if mail_sender.read_only():
        raise MailError("当前为全局只读模式，禁止写入附件。")
    root = mail_incoming.attachment_root(directory)
    part = _receive(ref, index, folder, False)
    return {"folder": folder, **mail_incoming.save(part, root)}


def check_smtp():
    mail_sender.require_sending()
    return mail_sender.submit(credentials())


def _outgoing(to, subject, body, cc, bcc, attachments, reply_ref, reply_folder, root, require_root):
    mail_sender.require_sending()
    if not isinstance(reply_folder, str) or not isinstance(reply_ref, str):
        raise MailError("回复标识和文件夹名称须为字符串。")
    if reply_ref:
        parse_ref(reply_ref)
    elif reply_folder != "INBOX":
        raise MailError("指定原信文件夹时必须传入 reply_ref。")
    options = {
        "cc": cc,
        "bcc": bcc,
        "attachments": attachments,
        "root": root,
        "require_root": require_root,
    }
    mail_sender.validate_fields(to, subject, body, **options)
    account = credentials()
    message, payloads = mail_sender.prepare(
        account[0], to, subject, body, profile=getattr(account, "profile", "auto"), **options
    )
    if reply_ref:
        with inbox(account=account, folder=reply_folder) as (client, prefix, _):
            message["reply"] = reply_context(client, prefix, reply_ref, reply_folder)
    return account, message, payloads


def preview_mail(
    to,
    subject,
    body,
    cc=None,
    bcc=None,
    attachments=None,
    *,
    reply_ref="",
    reply_folder="INBOX",
    root=None,
    require_root=False,
):
    _, message, _ = _outgoing(
        to, subject, body, cc, bcc, attachments, reply_ref, reply_folder, root, require_root
    )
    return mail_sender.preview(message)


def send_mail(
    to,
    subject,
    body,
    confirmation,
    cc=None,
    bcc=None,
    attachments=None,
    *,
    reply_ref="",
    reply_folder="INBOX",
    root=None,
    require_root=False,
):
    account, message, payloads = _outgoing(
        to, subject, body, cc, bcc, attachments, reply_ref, reply_folder, root, require_root
    )
    return mail_sender.submit(account, message, confirmation, payloads)


def compose(confirmation=None):
    try:
        data = sys.stdin.buffer.read(512001)
        if len(data) > 512000:
            raise MailError("输入的 JSON 超过 512000 字节，请缩短正文或附件路径。")
        obj = json.loads(data.decode("utf-8-sig"))
        if not isinstance(obj, dict) or not {"to", "subject", "body"} <= obj.keys() <= {
            "to",
            "subject",
            "body",
            "cc",
            "bcc",
            "attachments",
            "reply_ref",
            "reply_folder",
        }:
            raise ValueError
    except (ValueError, RecursionError):
        raise MailError(
            "请提供 UTF-8 JSON，包含 to、subject、body，可选 cc、bcc、attachments、reply_ref、reply_folder。"
        ) from None
    if confirmation is None:
        return preview_mail(**obj)
    return send_mail(**obj, confirmation=confirmation)


def run(action, **params):
    try:
        return {"ok": True, **action(**params)}
    except MailError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:  # noqa: BLE001
        # Do not put raw server responses, message data or credentials in diagnostics.
        return {"ok": False, "error": "处理失败，可能是邮件格式或服务器响应异常。"}


def main():
    parser = argparse.ArgumentParser(description="网易邮箱收信、预览与确认发信")
    sub = parser.add_subparsers(required=True)
    sub.add_parser("check", help="验证连接并获取收件箱总数").set_defaults(action=check)
    sub.add_parser("check-smtp", help="测试 SMTP 登录，不发信").set_defaults(action=check_smtp)
    sub.add_parser("preview", help="从标准输入预览 JSON 邮件，不发信").set_defaults(action=compose)
    send = sub.add_parser("send", help="提交与预览一致的 JSON 邮件")
    send.add_argument("--confirm", required=True, dest="confirmation", help="预览返回的一次性标识")
    send.set_defaults(action=compose)
    sub.add_parser("folders", help="列出可用的文件夹").set_defaults(action=list_folders)
    s = sub.add_parser("search", help="按收件日期、发件人、主题筛选邮件头")
    s.set_defaults(action=search)
    s.add_argument("--unread", action="store_true", help="只查未读")
    s.add_argument("--flagged", action="store_true", help="只查标星邮件")
    s.add_argument("--since", default="", help="起始收件日期，含当天 YYYY-MM-DD")
    s.add_argument("--before", default="", help="截止收件日期，不含当天 YYYY-MM-DD")
    s.add_argument("--sender", default="", help="发件人名称或地址子串")
    s.add_argument("--recipient", default="", help="收件人或抄送人名称、地址子串")
    s.add_argument("--subject", default="", help="主题子串")
    s.add_argument("--body", default="", help="正文关键词，每页最多检查 20 封候选正文")
    s.add_argument("--cursor", default="", help="上次搜索的 next_cursor")
    s.add_argument("--limit", type=int, default=10, help="每页 1–50 封")
    r = sub.add_parser("read", help="读取单封邮件的正文和附件名")
    r.set_defaults(action=read)
    r.add_argument("ref")
    r.add_argument("--offset", type=int, default=0, help="从上次返回的 next_offset 继续")
    r.add_argument("--max-chars", type=int, default=8000, help="每页最多 30000 字符")
    batch = sub.add_parser("read-many", help="一次登录批量读取最多 10 封邮件")
    batch.set_defaults(action=read_many)
    batch.add_argument("refs", nargs="+")
    batch.add_argument("--max-chars", type=int, default=2000, help="每封最多 3000 字符")
    d = sub.add_parser("digest", help="按本地规则只读生成收件摘要、分类与候选待办")
    d.set_defaults(action=digest)
    d.add_argument("--unread", action="store_true", help="只汇总未读邮件")
    d.add_argument("--cursor", default="", help="原筛选条件下上一页返回的 next_cursor")
    d.add_argument(
        "--limit",
        type=int,
        default=mail_digest.DEFAULT_LIMIT,
        help=f"汇总 1–{mail_digest.MAX_LIMIT} 封，默认 {mail_digest.DEFAULT_LIMIT} 封",
    )
    extract = sub.add_parser("read-attachment", help="提取指定附件文本，不保存文件")
    extract.set_defaults(action=read_attachment)
    extract.add_argument("--offset", type=int, default=0)
    extract.add_argument("--max-chars", type=int, default=8000)
    download = sub.add_parser("download-attachment", help="保存指定附件到已有的独立本地目录")
    download.set_defaults(action=download_attachment)
    download.add_argument("--directory", required=True, help="专用目录的绝对路径")
    for command in (extract, download):
        command.add_argument("ref")
        command.add_argument("index", type=int, help="read 返回的附件编号，从 1 开始")
    for command in (s, r, batch, d, extract, download):
        command.add_argument("--folder", default="INBOX", help="使用 folders 返回的名称，默认 INBOX")
    result = run(**vars(parser.parse_args()))
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
