"""NetEase IMAP and approved SMTP operations."""

import argparse
import hashlib
import imaplib
import json
import re
import ssl
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from email import policy
from email.parser import BytesHeaderParser

import mail_accounts
import mail_digest
import mail_evidence
import mail_followup
import mail_incoming
import mail_providers
import mail_reply
import mail_sender
import mail_timeline
import win32cred  # noqa: F401 - setup compatibility
from imapclient.imap_utf7 import decode as decode_folder
from imapclient.imap_utf7 import encode as encode_folder
from imapclient.response_parser import parse_response
from mail_reader import (
    BATCH_SECTION,
    MAX_SECTION,
    MAX_UID,
    MESSAGE_ID,
    MailError,
    checked,
    criteria,
    date_arg,
    fetch,
    parse_ref,
    read_messages,
    reply_context,
    search_page,
)

TARGET = "netease-mail/imap/v1"
IMAP_PORT = 993
STUDENT_DOMAIN = mail_providers.STUDENT_DOMAIN
MAX_SEARCH_ACCOUNTS = 5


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
        raise MailError(f"连接 {host}:{service.imap_port} 超时或中断，请检查网络和代理能否访问 IMAP。") from None
    except imaplib.IMAP4.error:
        raise MailError("IMAP 请求被拒绝，请检查客户端访问权限。") from None


def mailbox_name(folder):
    if not isinstance(folder, str) or not folder.strip() or len(folder) > 512 or re.search(r"[\x00-\x1f\x7f]", folder):
        raise MailError("文件夹名称无效，请从 folders 的结果中选择。")
    if folder.upper() == "INBOX":
        return "INBOX"
    name = encode_folder(folder).decode("ascii")
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def list_folders():
    with connection() as (client, _):
        return {"folders": _folders(client)}


def _folders(client):
    items = parse_response(checked(client.list(), "无法获取邮件文件夹列表。"))
    folders = []
    for flags, raw_name in zip(items[::3], items[2::3]):
        flags = {flag.lower() for flag in flags}
        if b"\\noselect" in flags or b"\\nonexistent" in flags:
            continue
        name = decode_folder(raw_name) if isinstance(raw_name, bytes) else str(raw_name)
        roles = [
            f[1:].decode("ascii")
            for f in flags
            if f in (b"\\sent", b"\\drafts", b"\\junk", b"\\trash", b"\\archive", b"\\all", b"\\flagged")
        ]
        folders.append({"name": name, "roles": sorted(roles)})
    return folders


@contextmanager
def inbox(account=None, folder="INBOX"):
    mailbox = mailbox_name(folder)
    account = account or credentials()
    with connection(account) as (client, address):
        yield _selected(client, address, account, mailbox)


def _selected(client, address, account, mailbox):
    info = checked(
        client.select(mailbox, readonly=True),
        "只读打开文件夹失败，请检查文件夹名称和网易的客户端访问限制。",
    )
    epoch = client.response("UIDVALIDITY")[1]
    validity = epoch[0] if isinstance(epoch, (tuple, list)) and epoch else None
    if (not isinstance(validity, bytes) or not re.fullmatch(rb"[1-9][0-9]{0,9}", validity)
            or int(validity) > MAX_UID):
        raise MailError("无法确认文件夹标识，请重新查询该文件夹。")
    if (not info or not isinstance(info[0], bytes) or not re.fullmatch(rb"[0-9]{1,10}", info[0])
            or int(info[0]) > MAX_UID):
        raise MailError("服务器未返回有效的文件夹计数，请稍后重新查询。")
    # Preserve references from v1 for INBOX. A UID only identifies a message
    # within an account, folder and UIDVALIDITY epoch.
    scope = address.encode() + b"/" + validity
    profile = getattr(account, "profile", "auto")
    if profile != "auto":
        scope += b"/" + host_for(address, profile).encode("ascii")
    if mailbox != "INBOX":
        scope += b"/" + mailbox.encode("ascii")
    prefix = hashlib.sha256(scope).hexdigest()[:16]
    return client, prefix, int(info[0])


def _scan_delivery(client, address, account, folder, role, message_id, limit):
    query = "UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID IN-REPLY-TO REFERENCES CONTENT-TYPE)]<0.65536>"
    _, prefix, total = _selected(client, address, account, mailbox_name(folder))
    matches = []
    checked_count = 0
    if total:
        window = f"{max(1, total - limit + 1)}:{total}"
        data = checked(client.uid("SEARCH", "ALL", window), "无法列出最近邮件。")
        ids = sorted({int(v) for part in data if part for v in part.split()}, reverse=True)[:limit]
        for pos in range(0, len(ids), 10):
            batch = ids[pos : pos + 10]
            fetched = fetch(client, batch, query)
            for uid in batch:
                fields = fetched.get(uid, {})
                raw = next((v for k, v in fields.items() if k.startswith(b"BODY[HEADER.FIELDS")), None)
                if not isinstance(raw, bytes) or len(raw) >= 65536:
                    continue
                checked_count += 1
                kind = mail_evidence.classify(raw, message_id, role)
                if kind:
                    matches.append({"kind": kind, "ref": f"{prefix}-{uid}"})
    return {
        "scanned": checked_count,
        "missing": max(0, min(limit, total) - checked_count),
        "older_unchecked": total > limit,
        "matches": matches,
    }


def _sent_folders(folders):
    tagged = [f["name"] for f in folders if "sent" in f["roles"]]
    return tagged or [
        f["name"] for f in folders
        if not f["roles"] and f["name"].casefold() in ("已发送", "已发送邮件", "sent", "sent items")
    ]


def thread(ref, folder="INBOX", limit=50):
    """Read one default-account conversation from INBOX and the unique Sent folder."""
    parse_ref(ref)
    mailbox_name(folder)
    if type(limit) is not int or not 1 <= limit <= 200:
        raise MailError("每个文件夹允许检查 1–200 封邮件。")
    account = credentials()
    with connection(account) as (client, address):
        sent = _sent_folders(_folders(client))
        sent_name = sent[0] if len(sent) == 1 and sent[0].upper() != "INBOX" else None
        if folder.upper() == "INBOX":
            primary, secondary = ("inbox", "INBOX"), ("sent", sent_name)
        elif folder == sent_name:
            primary, secondary = ("sent", sent_name), ("inbox", "INBOX")
        else:
            raise MailError("时间线仅支持收件箱和可唯一确定的已发送文件夹。")

        def scan(role, name, anchor=""):
            _, prefix, total = _selected(client, address, account, mailbox_name(name))
            return mail_timeline.scan(client, prefix, total, name, role, limit, anchor)

        rows, first = scan(*primary, anchor=ref)
        if secondary[1] is None:
            other = {"ok": False, "role": "sent", "error": "无法唯一确定已发送文件夹。"}
        else:
            try:
                more, other = scan(*secondary)
                rows.extend(more)
            except MailError as exc:
                other = {"ok": False, "role": secondary[0], "folder": secondary[1], "error": str(exc)}
    return mail_timeline.assemble(rows, [first, other], ref)


def pending_replies(days=7, recipient="", limit=100):
    """Check recent Sent copies against INBOX without reading bodies or sending reminders."""
    if type(days) is not int or not 1 <= days <= 90:
        raise MailError("请选择最近 1–90 天。")
    if type(limit) is not int or not 1 <= limit <= 200:
        raise MailError("每个文件夹允许检查 1–200 封邮件。")
    if not isinstance(recipient, str) or len(recipient) > 256 or (recipient and not recipient.strip()):
        raise MailError("请指定有效的收件人名称或邮箱关键词。")
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    needle = recipient.strip().casefold()
    account = credentials()
    with connection(account) as (client, address):
        sent_names = _sent_folders(_folders(client))
        if len(sent_names) != 1 or sent_names[0].upper() == "INBOX":
            raise MailError("无法唯一确定已发送文件夹，未进行待回复判断。")
        reports = []
        for role, name in (("sent", sent_names[0]), ("inbox", "INBOX")):
            _, prefix, total = _selected(client, address, account, mailbox_name(name))
            rows, stats = mail_followup.scan(client, prefix, total, role, date_arg(since), limit, needle)
            reports.append({"role": role, "folder": name, **stats})
            if role == "sent":
                sent = rows
            else:
                incoming = rows
    items = mail_followup.correlate(sent, incoming, address, bool(needle))
    return {
        "since": since, "limit": limit, "folders": reports,
        "partial": any(r["missing"] or r["older_unchecked"] for r in reports),
        "counts": {key: sum(row["status"] == key for row in items) for key in ("candidate", "review", "related")},
        "messages": items,
        "notice": "仅按已发送和收件箱内已检查的邮件头判断。未找到关联记录不能证明对方未回复。",
    }


def delivery_check(message_id, limit=30):
    """Report sender-side evidence only. Never infer receipt or retry a submission."""
    if not isinstance(message_id, str) or not MESSAGE_ID.fullmatch(message_id):
        raise MailError("请传入发送结果中带尖括号的完整 Message-ID。")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise MailError("每个文件夹检查 1–100 封邮件。")
    account = credentials()
    with connection(account) as (client, address):
        folders = _folders(client)
        reports = []
        for role, aliases in (
            ("sent", ()),
            ("inbox", ("inbox",)),
            ("junk", ("垃圾邮件", "垃圾箱", "spam", "junk")),
        ):
            candidates = [f["name"] for f in folders if role in f["roles"]]
            if role == "sent":
                candidates = _sent_folders(folders)
            elif role == "inbox":
                candidates = ["INBOX"]
            elif not candidates:
                candidates = [
                    f["name"] for f in folders if not f["roles"] and f["name"].casefold() in aliases
                ]
            if len(candidates) != 1:
                reports.append({"role": role, "ok": False, "error": "无法唯一定位文件夹。"})
                continue
            folder = candidates[0]
            result = run(
                _scan_delivery,
                client=client,
                address=address,
                account=account,
                folder=folder,
                role=role,
                message_id=message_id,
                limit=limit,
            )
            reports.append({"role": role, "folder": folder, **result})
    if not any(r["ok"] for r in reports):
        raise MailError("未能检查任何文件夹，请检查连接及邮箱权限。")
    return {
        "message_id": message_id,
        "delivery": "unverified",
        "folders": reports,
        "partial": any(not r["ok"] or r["missing"] or r["older_unchecked"] for r in reports),
    }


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
    *,
    _account=None,
):
    if len(body) > 256 or (body and not body.strip()):
        raise MailError("正文关键词须为 1–256 个字符，不能全为空白。")
    if not 1 <= limit <= 50:
        raise MailError("每页允许返回 1 到 50 封邮件。")
    if len(cursor) > 64 or max(len(sender), len(subject), len(recipient)) > 1024:
        raise MailError("翻页标识或筛选词过长。")
    args = criteria(unread, since, before, flagged)
    with inbox(account=_account, folder=folder) as (client, prefix, total):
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


def _select_accounts(accounts, all_accounts):
    if type(all_accounts) is not bool or (accounts is not None and not isinstance(accounts, list)):
        raise MailError("请传入邮箱地址列表或明确选择全部账号。")
    if all_accounts:
        if accounts is not None:
            raise MailError("指定邮箱和全部账号不能同时使用。")
    elif not accounts or len(accounts) > MAX_SEARCH_ACCOUNTS:
        raise MailError("请指定 1–5 个已保存的邮箱，或明确选择全部账号。")
    requested = []
    for address in accounts or []:
        if not isinstance(address, str) or not address.strip() or len(address) > 320:
            raise MailError("请指定已保存的完整邮箱地址。")
        requested.append(address.strip().lower())
    if len(requested) != len(set(requested)):
        raise MailError("请勿重复指定邮箱。")

    saved = mail_accounts.list_accounts(TARGET)
    if all_accounts:
        if not saved:
            raise MailError(mail_accounts.NOT_CONFIGURED)
        if len(saved) > MAX_SEARCH_ACCOUNTS:
            raise MailError("账号超过 5 个，请分批指定邮箱。")
        requested = [item.email.lower() for item in saved]
    selected = []
    for address in requested:
        matches = [item for item in saved if item.email.lower() == address]
        if len(matches) != 1:
            raise MailError("无法唯一匹配指定邮箱，请在本机配置窗口核对已保存账号。")
        selected.append(matches[0])
    return selected


def _load_selected(item):
    # The legacy slot can be replaced between enumeration and connection.
    account = mail_accounts.get_account(item.account_id, TARGET)
    if account.email.lower() != item.email.lower() or account.profile != item.profile:
        raise MailError("邮箱配置已变化，请重新搜索。")
    return account


def _identity(address):
    """Only an omitted account may use the default. Pin credentials before opening IMAP."""
    if address is None:
        return credentials()
    return _load_selected(_select_accounts([address], False)[0])


def _received_time(row):
    value = row.get("received_at")
    if value:
        received = datetime.fromisoformat(value)
        if received.tzinfo is not None:
            return received
    return datetime.min.replace(tzinfo=UTC)


def _account_pages(operation, *, accounts, all_accounts, limit, cursor, folder="INBOX", **filters):
    """Merge independent read-only pages without changing the saved default."""
    if type(limit) is not int or not 1 <= limit <= 10:
        raise MailError("跨账号查询每个邮箱每页允许 1–10 封。")
    if cursor and (all_accounts or not isinstance(accounts, list) or len(accounts) != 1):
        raise MailError("翻页时请仅指定对应的一个邮箱和原筛选条件。")
    selected = _select_accounts(accounts, all_accounts)

    def query(item):
        return operation(_account=_load_selected(item), limit=limit, cursor=cursor, folder=folder, **filters)

    reports, messages = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [(item, pool.submit(run, query, item=item)) for item in selected]
        for item, future in futures:
            result = future.result()
            rows = result.pop("messages", [])
            reports.append({"account": item.email, "count": len(rows), **result})
            messages.extend({**row, "account": item.email} for row in rows)
    messages.sort(key=_received_time, reverse=True)
    succeeded = any(report["ok"] for report in reports)
    return {
        "ok": succeeded,
        **({} if succeeded else {"error": "所有邮箱查询均失败，请核对各账号的错误信息。"}),
        "partial": any(
            not report["ok"] or report.get("missing") or report.get("partial_bodies") or report.get("failed")
            for report in reports
        ) or any(row.get("partial_message") for row in messages),
        "folder": folder,
        "accounts": reports,
        "messages": messages,
        "count": len(messages),
    }


def search_accounts(*, accounts=None, all_accounts=False, limit=5, cursor="", **filters):
    return _account_pages(
        search, accounts=accounts, all_accounts=all_accounts, limit=limit, cursor=cursor, **filters
    )


def _digest_chars(max_segments):
    if type(max_segments) is not int or not 1 <= max_segments <= mail_digest.MAX_SEGMENTS:
        raise MailError(f"每封邮件允许分析 1–{mail_digest.MAX_SEGMENTS} 段正文。")
    return mail_digest.SEGMENT_CHARS * max_segments


def digest_accounts(
    *, accounts=None, all_accounts=False, unread=False, limit=5, cursor="", folder="INBOX", priority_first=False,
    max_segments=mail_digest.MAX_SEGMENTS,
):
    """Build redacted digests per account, then rank the merged page by priority and receipt time."""
    if not isinstance(priority_first, bool) or not isinstance(unread, bool):
        raise MailError("priority_first 和 unread 参数须为布尔值。")
    _digest_chars(max_segments)
    merged = _account_pages(
        digest, accounts=accounts, all_accounts=all_accounts, limit=limit, cursor=cursor,
        folder=folder, unread=unread, max_segments=max_segments,
    )
    return {
        **merged,
        "unread_only": unread,
        "limit": limit,
        "scanned": sum(report.get("scanned", 0) for report in merged["accounts"]),
        "missing": sum(report.get("missing", 0) for report in merged["accounts"]),
        **mail_digest.summarize_page(merged["messages"], priority_first),
    }


def read_account(account, ref, offset=0, max_chars=8000, folder="INBOX"):
    parse_ref(ref)
    item = _select_accounts([account], False)[0]
    result = read(ref, offset, max_chars, folder, _account=_load_selected(item))
    return {"account": item.email, **result}


def read(ref, offset=0, max_chars=8000, folder="INBOX", *, _account=None):
    if not 0 <= offset <= MAX_SECTION or not 1 <= max_chars <= 30000:
        raise MailError("正文偏移量或长度超出范围，每页最多 30000 字符。")
    parse_ref(ref)
    with inbox(account=_account, folder=folder) as (client, prefix, _):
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


def digest(
    unread=False, limit=mail_digest.DEFAULT_LIMIT, folder="INBOX", cursor="", priority_first=False,
    *, max_segments=mail_digest.MAX_SEGMENTS, _account=None,
):
    max_chars = _digest_chars(max_segments)
    if not isinstance(priority_first, bool):
        raise MailError("priority_first 参数须为布尔值。")
    if not isinstance(unread, bool):
        raise MailError("unread 参数须为布尔值。")
    if type(limit) is not int or not 1 <= limit <= mail_digest.MAX_LIMIT:
        raise MailError(f"收件摘要支持 1 到 {mail_digest.MAX_LIMIT} 封邮件。")
    if not isinstance(cursor, str) or len(cursor) > 64 or "-" in cursor:
        raise MailError("请使用相同筛选条件下的摘要翻页标识。")
    mailbox_name(folder)
    args = criteria(unread, "", "", False)
    show_to = folder.upper() != "INBOX"
    with inbox(account=_account, folder=folder) as (client, prefix, total):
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
                    max_chars,
                    show_to=show_to,
                    cap=BATCH_SECTION,
                    for_summary=True,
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
        priority_first=priority_first,
    )
    return {**result, "next_cursor": page["next_cursor"]}


def attachment_account(address=None, expected=None):
    """Pin one identity per operation; an explicit account never falls back to the default."""
    account = _identity(address)
    if expected is not None and account[0].casefold() != expected.casefold():
        raise MailError("原查询的账号已变化，请重新查询附件清单。")
    return account


def _receive(ref, index, folder, extract, account=None):
    parse_ref(ref)
    if type(index) is not int or not 1 <= index <= 50:
        raise MailError("附件编号须为 1–50。")
    mailbox_name(folder)
    identity = attachment_account(account)
    with inbox(account=identity, folder=folder) as (client, prefix, _):
        return identity[0], mail_incoming.receive(client, prefix, ref, index, extract=extract)


def read_attachment(ref, index, folder="INBOX", offset=0, max_chars=8000, *, account=None):
    if type(offset) is not int or type(max_chars) is not int or not 0 <= offset < 200000 or not 1 <= max_chars <= 30000:
        raise MailError("附件文本偏移量或长度超出范围。")
    address, part = _receive(ref, index, folder, True, account)
    return {**({"account": address} if account is not None else {}),
            "folder": folder, **mail_incoming.text_page(part, offset, max_chars)}


def download_attachment(ref, index, directory, folder="INBOX"):
    if mail_sender.read_only():
        raise MailError("当前为全局只读模式，禁止写入附件。")
    root = mail_incoming.attachment_root(directory)
    _, part = _receive(ref, index, folder, False)
    return {"folder": folder, **mail_incoming.save(part, root)}


def search_attachments(
    *, name="", kind="", min_kib=None, max_kib=None, sender="", subject="", unread=False,
    since="", before="", limit=10, cursor="", folder="INBOX", account=None,
    _expected=None, _include_source=False,
):
    """Search one page of message headers and named parts in one read-only IMAP session."""
    if any(not isinstance(v, str) or len(v) > 256 for v in (name, kind, subject, sender)):
        raise MailError("名称、类型、主题和发件人筛选词最多 256 字符。")
    if not isinstance(unread, bool) or type(limit) is not int or not 1 <= limit <= 10:
        raise MailError("unread 须为布尔值，每页可检查 1–10 封匹配邮件。")
    if not isinstance(cursor, str) or len(cursor) > 64 or "-" in cursor:
        raise MailError("请使用原附件搜索返回的翻页标识。")
    if any(v is not None and (type(v) is not int or not 0 <= v <= 999999999) for v in (min_kib, max_kib)):
        raise MailError("附件大小须为非负整数 KiB。")
    if min_kib is not None and max_kib is not None and min_kib > max_kib:
        raise MailError("最小附件大小不能超过最大值。")
    key = name.strip().casefold()
    fmt = kind.strip().casefold().removeprefix(".")
    if (name and not key) or (kind and not re.fullmatch(r"[\w+.-]+(?:/[\w+.-]+)?", fmt)):
        raise MailError("请指定有效附件名、单个扩展名或完整 MIME 类型，例如 pdf 或 application/pdf。")
    mailbox_name(folder)
    args = criteria(unread, since, before, False)
    identity = attachment_account(account, _expected)
    scope = ["attachments", key, fmt, min_kib, max_kib, account is not None]
    with inbox(account=identity, folder=folder) as (client, prefix, total):
        page = search_page(
            client, prefix, total, args, sender, subject, limit, cursor, cursor_scope=scope,
        )
        messages = {msg["ref"]: msg for msg in page["messages"]}
        listing = mail_incoming.inventory(client, prefix, list(messages))
    rows = []
    for item in listing["attachments"]:
        if mail_incoming.matches(item, key, fmt, min_kib, max_kib):
            msg = messages[item["ref"]]
            rows.append({
                **item, "sender": msg["from"], "subject": msg["subject"],
                "received_at": msg.get("received_at") or "", "unread": msg["unread"],
            })
    return {
        **({"account": identity[0]} if account is not None or _include_source else {}),
        "folder": folder, "attachments": rows, "count": len(rows), "message_count": len(messages),
        "scanned": page["scanned"], "missing": page["missing"], "next_cursor": page["next_cursor"],
        "errors": listing["errors"], "failed": listing["failed"], "truncated_refs": listing["truncated_refs"],
        "partial": bool(page["missing"] or listing["failed"] or listing["truncated_refs"]),
    }


def list_attachments(refs, folder="INBOX", *, account=None):
    mail_incoming.validate_batch(refs)
    for ref in refs:
        parse_ref(ref)
    mailbox_name(folder)
    identity = attachment_account(account)
    with inbox(account=identity, folder=folder) as (client, prefix, _):
        listing = mail_incoming.inventory(client, prefix, refs)
    return {**({"account": identity[0]} if account is not None else {}), "folder": folder, **listing}


def download_attachments(selections, directory, folder="INBOX", *, account=None, _expected=None, _progress=None):
    if mail_sender.read_only():
        raise MailError("当前为全局只读模式，禁止写入附件。")
    items = mail_incoming.parse_selections(selections)
    root = mail_incoming.attachment_root(directory)
    mailbox_name(folder)
    identity = attachment_account(account, _expected)
    with inbox(account=identity, folder=folder) as (client, prefix, _):
        parts = mail_incoming.receive_batch(client, prefix, items, _progress)
    return {**({"account": identity[0]} if account is not None else {}),
            "folder": folder, **mail_incoming.save_batch(parts, root, _progress)}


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


def draft_reply(ref, folder="INBOX", style: mail_reply.Style = "polite", *, account=None):
    """Prepare editable reply fields only. No APPEND, tickets or SMTP."""
    if style not in mail_reply.STYLES:
        raise MailError("草稿风格请选择 formal、concise 或 polite。")
    parse_ref(ref)
    mailbox_name(folder)
    identity = _identity(account)
    with inbox(account=identity, folder=folder) as (client, prefix, _):
        uid = parse_ref(ref, prefix)
        row = read_messages(
            client, prefix, [ref], 0, _digest_chars(mail_digest.MAX_SEGMENTS), cap=BATCH_SECTION, for_summary=True,
        )[0]
        if not row["ok"]:
            raise MailError(row["error"])
        info = mail_digest.summarize_message(row, row)
        if info["category"] in ("security", "promotion"):
            raise MailError("安全或推广类邮件不自动拟回复，请先人工核实。")
        query = "UID BODY.PEEK[HEADER.FIELDS (FROM REPLY-TO AUTO-SUBMITTED LIST-ID MESSAGE-ID)]<0.65536>"
        fields = fetch(client, [uid], query).get(uid, {})
        raw = next((v for k, v in fields.items() if k.startswith(b"BODY[HEADER.FIELDS")), None)
        if not isinstance(raw, bytes) or len(raw) >= 65536:
            raise MailError("原信邮件头不完整，无法生成草稿。")
        headers = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        if "List-Id" in headers or any(
            str(v).casefold() != "no" for v in headers.get_all("Auto-Submitted", [])
        ):
            raise MailError("不为自动通知或邮件列表拟回复。")
        origins = headers.get_all("From", [])
        if len(origins) != 1 or origins[0].defects or len(origins[0].addresses) != 1:
            raise MailError("原信发件地址不明确，请人工核实。")
        dest = mail_providers.address(origins[0].addresses[0].addr_spec)
        if dest.lower() == identity[0].lower() or re.match(
            r"^(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer-daemon)(?:[+@])", dest, re.IGNORECASE
        ):
            raise MailError("不为自己或无人接收的地址拟回复。")
        ids = headers.get_all("Message-ID", [])
        threaded = len(ids) == 1 and bool(MESSAGE_ID.fullmatch(str(ids[0]).strip()))
    subject = re.sub(r"^(?:(?:re|回复)\s*[:：]\s*)+", "", info["subject"], flags=re.IGNORECASE)
    subject = re.sub(r"[\u202a-\u202e\u2066-\u2069]", "", subject)
    body, notes = mail_reply.render(info, row.get("body") or "", style)
    draft = {
        "sender": identity[0],
        "to": [dest],
        "subject": "Re: " + (subject or "来信")[:196],
        "body": body,
    }
    if threaded:
        draft.update(reply_ref=ref, reply_folder=folder)
    return {
        "account": identity[0],
        "folder": folder,
        "draft": draft,
        "style": style,
        "review_notes": notes,
        "saved": False,
        "sent": False,
        "threaded": threaded,
        "reply_to_ignored": "Reply-To" in headers,
        "partial_message": info["partial_message"],
        "summary": info["summary"],
        "todos": info["todos"],
        "deadlines": info["deadlines"],
    }


def save_draft(sender, to, subject, body, reply_ref="", reply_folder="INBOX"):
    """Append one plain-text draft, never submit to SMTP."""
    if mail_sender.read_only():
        raise MailError("全局只读模式禁止保存草稿。")
    if not isinstance(to, list) or len(to) != 1 or (not reply_ref and reply_folder != "INBOX"):
        raise MailError("草稿须有一位收件人，关联原信时请同时提供有效的标识。")
    if reply_ref:
        parse_ref(reply_ref)
    account = credentials()
    if sender != account[0]:
        raise MailError("默认账号已改变，请重新拟稿。")
    message, _ = mail_sender.prepare(
        sender, to, subject, body, profile=getattr(account, "profile", "auto")
    )
    if reply_ref:
        with inbox(account=account, folder=reply_folder) as (client, prefix, _):
            message["reply"] = reply_context(client, prefix, reply_ref, reply_folder)
    wire, mid = mail_sender.encode(message)
    with connection(account) as (client, _):
        folders = _folders(client)
        targets = [f for f in folders if "drafts" in f["roles"]]
        if not targets:
            targets = [
                f
                for f in folders
                if not f["roles"] and f["name"].casefold() in ("草稿箱", "草稿", "drafts")
            ]
        if (
            len(targets) != 1
            or targets[0]["roles"] not in ([], ["drafts"])
            or targets[0]["name"].upper() == "INBOX"
        ):
            raise MailError("无法唯一确定草稿箱，未保存。")
        name = targets[0]["name"]
        target = mailbox_name(name)
        try:
            result = client.append(target, r"(\Draft \Seen)", None, wire)
        except (OSError, imaplib.IMAP4.error):
            raise MailError(f"保存结果未知，请检查草稿箱，勿自动重试。Message-ID {mid}") from None
        checked(result, "服务器拒绝保存草稿。")
    return {"saved": True, "sent": False, "folder": name, "message_id": mid}


def save_draft_input():
    try:
        data = sys.stdin.buffer.read(512001)
        if len(data) > 512000:
            raise ValueError
        obj = json.loads(data.decode("utf-8-sig"))
        required = {"sender", "to", "subject", "body"}
        if not isinstance(obj, dict) or not required <= obj.keys() <= required | {
            "reply_ref",
            "reply_folder",
        }:
            raise ValueError
    except (ValueError, RecursionError):
        raise MailError("请从标准输入传入已核对的 draft 对象。") from None
    return save_draft(**obj)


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
    timeline = sub.add_parser("thread", help="只读查看收件箱和已发送之间的会话时间线")
    timeline.set_defaults(action=thread)
    timeline.add_argument("ref", help="原信的邮件标识")
    timeline.add_argument("--folder", default="INBOX", help="原信所在的收件箱或已发送文件夹")
    timeline.add_argument("--limit", type=int, default=50, help="每文件夹最近 1–200 封，另含原信")
    pending = sub.add_parser("pending-replies", help="只读核对近期已发送邮件可能缺少的回信")
    pending.set_defaults(action=pending_replies)
    pending.add_argument("--days", type=int, default=7, help="最近 1–90 天，含今天，默认 7 天")
    pending.add_argument("--recipient", default="", help="收件人或抄送人的名称或邮箱子串")
    pending.add_argument("--limit", type=int, default=100, help="每个文件夹最多检查 1–200 封，默认 100")
    trace = sub.add_parser("delivery-check", help="只读核对已发送副本和关联记录，不能证明送达")
    trace.add_argument("message_id", help="含尖括号的 Message-ID")
    trace.add_argument("--limit", type=int, default=30)
    trace.set_defaults(action=delivery_check)
    sub.add_parser("check-smtp", help="测试 SMTP 登录，不发信").set_defaults(action=check_smtp)
    sub.add_parser("preview", help="从标准输入预览 JSON 邮件，不发信").set_defaults(action=compose)
    draft = sub.add_parser("draft-reply", help="只读拟回复，不保存、不发送")
    draft.add_argument("ref")
    draft.add_argument("--account", action="append", help="单个已保存的来源邮箱，不切换默认账号")
    draft.add_argument("--folder", default="INBOX")
    draft.add_argument("--style", choices=mail_reply.STYLES, default="polite", help="正式、简洁或礼貌（默认）")
    draft.set_defaults(action=draft_reply)
    sub.add_parser("save-draft", help="从标准输入读取 draft 并新增到草稿箱，不发送").set_defaults(
        action=save_draft_input
    )
    send = sub.add_parser("send", help="提交与预览一致的 JSON 邮件")
    send.add_argument("--confirm", required=True, dest="confirmation", help="预览返回的一次性标识")
    send.set_defaults(action=compose)
    sub.add_parser("folders", help="列出可用的文件夹").set_defaults(action=list_folders)
    s = sub.add_parser("search", help="按收件日期、发件人、主题筛选邮件头")
    s.set_defaults(action=search)
    files = sub.add_parser("search-attachments", help="按文件名、类型、大小和邮件头只读查找附件")
    files.set_defaults(action=search_attachments)
    files.add_argument("--name", default="", help="附件名包含的文字")
    files.add_argument("--kind", default="", help="一个扩展名或完整 MIME 类型，例如 .pdf 或 text/csv")
    files.add_argument("--min-kib", type=int, help="最小编码大小，含边界，单位 KiB")
    files.add_argument("--max-kib", type=int, help="最大编码大小，含边界，单位 KiB")
    files.add_argument("--limit", type=int, default=10, help="每页最多 1–10 封匹配邮件，默认 10")
    for command in (s, files):
        command.add_argument("--unread", action="store_true", help="只查未读")
        command.add_argument("--since", default="", help="起始收件日期，含当天 YYYY-MM-DD")
        command.add_argument("--before", default="", help="截止收件日期，不含当天 YYYY-MM-DD")
        command.add_argument("--sender", default="", help="发件人名称或地址子串")
        command.add_argument("--subject", default="", help="主题子串")
        command.add_argument("--cursor", default="", help="上次同条件搜索的 next_cursor")
    s.add_argument("--flagged", action="store_true", help="只查标星邮件")
    s.add_argument("--recipient", default="", help="收件人或抄送人名称、地址子串")
    s.add_argument("--body", default="", help="正文关键词，每页最多检查 20 封候选正文")
    s.add_argument("--limit", type=int, default=10, help="默认账号 1–50 封，指定账号时每账号 1–10 封")
    r = sub.add_parser("read", help="读取单封邮件的正文和附件名")
    r.set_defaults(action=read)
    r.add_argument("--account", default=argparse.SUPPRESS, help="使用搜索结果中的来源邮箱，不切换默认账号")
    r.add_argument("ref")
    r.add_argument("--offset", type=int, default=0, help="从上次返回的 next_offset 继续")
    r.add_argument("--max-chars", type=int, default=8000, help="每页最多 30000 字符")
    batch = sub.add_parser("read-many", help="一次登录批量读取最多 10 封邮件")
    batch.set_defaults(action=read_many)
    batch.add_argument("refs", nargs="+")
    batch.add_argument("--max-chars", type=int, default=2000, help="每封最多 3000 字符")
    d = sub.add_parser("digest", help="按本地规则只读生成收件摘要、分类与候选待办")
    d.set_defaults(action=digest)
    for command in (s, d):
        scope = command.add_mutually_exclusive_group()
        scope.add_argument(
            "--account", dest="accounts", action="append", default=argparse.SUPPRESS,
            help="已保存的完整邮箱地址，可重复指定",
        )
        scope.add_argument(
            "--all-accounts", action="store_true", default=argparse.SUPPRESS, help="查全部已保存账号，最多 5 个"
        )
    d.add_argument("--priority-first", action="store_true", help="仅在当前页按阅读优先级排序")
    d.add_argument(
        "--max-segments", type=int, default=mail_digest.MAX_SEGMENTS,
        help=f"每封分析 1–{mail_digest.MAX_SEGMENTS} 段，每段约 {mail_digest.SEGMENT_CHARS} 字符，默认取上限",
    )
    d.add_argument("--unread", action="store_true", help="只汇总未读邮件")
    d.add_argument("--cursor", default="", help="原筛选条件下上一页返回的 next_cursor")
    d.add_argument(
        "--limit",
        type=int,
        default=mail_digest.DEFAULT_LIMIT,
        help=f"默认 {mail_digest.DEFAULT_LIMIT} 封，默认账号最多 {mail_digest.MAX_LIMIT} 封，指定账号每个最多 10 封",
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
    inventory = sub.add_parser("list-attachments", help="只列出 1–10 封邮件的附件信息")
    inventory.set_defaults(action=list_attachments)
    inventory.add_argument("refs", nargs="+")
    collect = sub.add_parser("download-attachments", help="按邮件分目录保存选中的附件")
    collect.set_defaults(action=download_attachments)
    collect.add_argument("selections", nargs="+", help="清单返回的 1–10 个 selection")
    collect.add_argument("--directory", required=True, help="已有专用目录的绝对路径")
    for command in (extract, inventory, collect, files):
        command.add_argument("--account", default=None, help="原搜索结果的已保存邮箱；不改变默认账号")
    for command in (s, r, batch, d, extract, download, inventory, collect, files):
        command.add_argument("--folder", default="INBOX", help="使用 folders 返回的名称，默认 INBOX")
    params = vars(parser.parse_args())
    if "accounts" in params or "all_accounts" in params:
        params["action"] = {search: search_accounts, digest: digest_accounts}[params["action"]]
    elif params["action"] is read and "account" in params:
        params["action"] = read_account
    elif params["action"] is draft_reply and params["account"] is not None:
        if len(params["account"]) != 1:
            parser.error("拟回复只能指定一个来源邮箱。")
        params["account"] = params["account"][0]
    result = run(**params)
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
