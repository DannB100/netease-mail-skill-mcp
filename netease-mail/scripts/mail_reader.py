"""Bounded UID queries for a previously opened, read-only mailbox."""

import hashlib
import json
import re
from collections import defaultdict
from datetime import date
from email.errors import MessageError
from email.parser import BytesHeaderParser

from imapclient.exceptions import ProtocolError
from imapclient.response_parser import parse_fetch_response
from mail_content import body_plan, body_text, headers
from mail_digest import contains_code
from mail_evidence import MESSAGE_ID

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MAX_SECTION = 4 * 1024 * 1024
BATCH_SECTION = 512 * 1024
MAX_SCAN = 200
MAX_BODY_SCAN = 20
MAX_UID = 2**32 - 1
BAD_FORMAT = (ValueError, TypeError, IndexError, AttributeError, RecursionError, MessageError)


class MailError(Exception):
    """Only explicitly constructed messages may be returned to the caller."""


class ParseError(MailError):
    """Only malformed multi-message replies warrant a per-message retry."""


def checked(response, message):
    status, data = response
    if status != "OK":
        raise MailError(message)
    return data


def header_query(recipients):
    names = "FROM DATE SUBJECT TO CC" if recipients else "FROM DATE SUBJECT"
    return f"UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({names})]<0.65536>"


def date_arg(value):
    try:
        d = date.fromisoformat(value)
        if d.isoformat() != value:
            raise ValueError
    except (ValueError, TypeError):
        raise MailError("日期应为有效的 YYYY-MM-DD。") from None
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year:04d}"


def criteria(unread, since, before, flagged):
    args = ["UNSEEN" if unread else "ALL"]
    if flagged:
        args.append("FLAGGED")
    if since:
        args += ["SINCE", date_arg(since)]
    if before:
        args += ["BEFORE", date_arg(before)]
    if since and before and before <= since:
        raise MailError("截止日期须晚于起始日期。")
    return args


def parse_ref(ref, prefix=None):
    if not isinstance(ref, str) or len(ref) > 27:
        raise MailError("邮件标识无效，请使用原邮件清单中的 ref。")
    match = re.fullmatch(r"([0-9a-f]{16})-([1-9][0-9]{0,9})", ref)
    if not match or int(match[2]) > MAX_UID or (prefix and match[1] != prefix):
        raise MailError("邮件标识无效或文件夹已变化，请在原文件夹重新搜索。")
    return int(match[2])


def fetch(client, ids, fields):
    """Parse literals, quoted strings and attributes in any wire order."""
    data = checked(client.uid("FETCH", ",".join(map(str, ids)), f"({fields})"), "读取邮件失败。")
    try:
        # Using the implicit sequence as UID on unsolicited FETCH could mix two
        # messages. Only trust the explicit UID from a requested message.
        parsed = parse_fetch_response(data, normalise_times=False, uid_is_key=False)
    except (ProtocolError, *BAD_FORMAT):
        raise ParseError("邮件服务器返回的数据格式异常。") from None
    return {fields[b"UID"]: fields for fields in parsed.values() if fields.get(b"UID") in ids}


def metadata(fields, ref):
    header = next((v for k, v in fields.items() if k.startswith(b"BODY[HEADER.FIELDS")), None)
    if not isinstance(header, bytes):
        raise TypeError("missing headers")
    raw_flags = fields.get(b"FLAGS")
    flags = {f.lower() for f in raw_flags} if raw_flags is not None else None
    received = fields.get(b"INTERNALDATE")
    result = headers(header)
    result.update(
        ref=ref,
        received_at=received.isoformat() if received else None,
        bytes=fields.get(b"RFC822.SIZE"),
        unread=None if flags is None else b"\\seen" not in flags,
        flagged=None if flags is None else b"\\flagged" in flags,
    )
    return result


def reply_context(client, prefix, ref, folder):
    """Derive threading headers from the scoped message, never its envelope recipients."""
    uid = parse_ref(ref, prefix)
    query = (
        "UID BODY.PEEK[HEADER.FIELDS (FROM REPLY-TO SUBJECT MESSAGE-ID REFERENCES IN-REPLY-TO)]<0.65536>"
    )
    fields = fetch(client, [uid], query).get(uid, {})
    raw = next((v for k, v in fields.items() if k.startswith(b"BODY[HEADER.FIELDS")), None)
    if not isinstance(raw, bytes) or len(raw) >= 65536:
        raise MailError("原邮件不存在或邮件头不完整，请重新搜索。")
    source = BytesHeaderParser().parsebytes(raw)
    ids = source.get_all("Message-ID", [])
    parent = str(ids[0]).strip() if len(ids) == 1 else ""
    if not MESSAGE_ID.fullmatch(parent):
        raise MailError("原信没有唯一有效的 Message-ID，无法关联回复。可改为新邮件。")
    # Copy only complete identifiers. Keep the root and recent ancestors of long threads.
    chain = str(source.get("References") or source.get("In-Reply-To") or "").split()
    refs = list(dict.fromkeys(item for item in chain if item != parent and MESSAGE_ID.fullmatch(item)))
    if len(refs) > 10:
        refs = refs[:1] + refs[-9:]
    display = headers(raw)
    return {
        "ref": ref,
        "folder": folder,
        "from": display["from"],
        "reply_to": display.get("reply-to", ""),
        "subject": display["subject"],
        "in_reply_to": parent,
        "references": [*refs, parent],
    }


def page_start(cursor, signature, prefix, total):
    if not cursor:
        return total, MAX_UID + 1
    if "-" in cursor:  # Accept first-release cursors until they age out.
        return total, parse_ref(cursor, prefix)
    match = re.fullmatch(r"([0-9a-f]{16})\.([1-9][0-9]{0,9})\.([1-9][0-9]{0,9})", cursor)
    if not match or match[1] != signature or int(match[3]) > MAX_UID + 1:
        raise MailError("翻页标识无效或查询条件已改变，请从第一页重新搜索。")
    return min(total, int(match[2])), int(match[3])


def match_excerpt(text, needle):
    """Match collapsed whitespace and folded case while returning the original spelling."""
    visible = " ".join(text.split())
    folded = visible.casefold()
    start = folded.find(needle)
    if start < 0:
        return None
    if len(folded) != len(visible):
        n = 0
        for i, char in enumerate(visible):
            n += len(char.casefold())
            if n > start:
                start = i
                break
    return visible[max(0, start - 60) : start + min(256, len(needle)) + 80]


def search_page(
    client, prefix, total, args, sender, subject, limit, cursor, recipient="", show_to=False, body="",
    *, cursor_scope=None,
):
    """Bound SEARCH replies by sequence range and guard against page drift with UIDs."""
    sender, subject, recipient = sender.casefold(), subject.casefold(), recipient.casefold()
    needle = " ".join(body.split()).casefold()
    filters = [prefix, args, sender, subject, recipient]
    if cursor_scope is not None:
        # A legacy bare ref has no filter binding. Never accept it in new workflows.
        if "-" in cursor:
            raise MailError("请使用原筛选条件下返回的翻页标识。")
        filters.append(cursor_scope)
    if needle:
        filters.append(needle)
        if "-" in cursor:
            raise MailError("正文搜索需要使用相同条件返回的翻页标识。")
    signature = hashlib.sha256(json.dumps(filters).encode()).hexdigest()[:16]
    high, ceiling = page_start(cursor, signature, prefix, total)
    rows = []
    scanned = missing = 0
    body_scanned = partial = 0

    def finish():
        more = high > 0 and ceiling > 1
        return {
            "messages": rows,
            "scanned": scanned,
            "missing": missing,
            **({"body_scanned": body_scanned, "partial_bodies": partial} if needle else {}),
            "next_cursor": f"{signature}.{high}.{ceiling}" if more else None,
        }

    # In UID SEARCH, a bare sequence range and an explicit UID range intersect.
    # Cap very sparse searches too; an empty page can still have a next_cursor.
    window = MAX_SCAN if args == ["ALL"] else 8192
    for _ in range(8):
        if high < 1 or ceiling <= 1:
            break
        low = max(1, high - window + 1)
        query = [*args, f"{low}:{high}"]
        if ceiling <= MAX_UID:
            query.extend(["UID", f"1:{ceiling - 1}"])
        data = checked(client.uid("SEARCH", *query), "搜索失败，请检查日期范围。")
        ids = sorted(
            {int(val) for line in data if line for val in line.split() if 0 < int(val) < ceiling},
            reverse=True,
        )
        pos = 0
        while pos < len(ids):
            size = 25 if sender or subject or recipient else min(25, limit - len(rows))
            batch = ids[pos : pos + min(size, MAX_SCAN - scanned)]
            fetched = fetch(client, batch, header_query(show_to or recipient))
            matches = {}
            for uid in batch:
                try:
                    row = metadata(fetched.get(uid, {}), f"{prefix}-{uid}")
                except BAD_FORMAT:
                    matches[uid] = None
                    continue
                if (
                    sender in row["from"].casefold()
                    and subject in row["subject"].casefold()
                    and any(recipient in row.get(field, "").casefold() for field in ("to", "cc"))
                ):
                    matches[uid] = row
            texts = {}
            pending = [r["ref"] for r in matches.values() if r] if needle else []
            for uid in batch:
                pos += 1
                scanned += 1
                ceiling = uid
                fields = fetched.get(uid, {})
                row = matches.get(uid)
                if uid in matches and not row:
                    missing += 1
                elif row and not needle:
                    rows.append(row)
                elif row:
                    if row["ref"] not in texts:
                        count = min(10, MAX_BODY_SCAN - body_scanned, limit - len(rows))
                        group, pending = pending[:count], pending[count:]
                        texts = {
                            result["ref"]: result
                            for result in read_messages(
                                client, prefix, group, 0, MAX_SECTION, cap=BATCH_SECTION
                            )
                        }
                    body_scanned += 1
                    record = texts[row["ref"]]
                    if not record["ok"]:
                        missing += 1
                    else:
                        partial += int(record["partial_message"] or record["next_offset"] is not None)
                        excerpt = match_excerpt(record["body"], needle)
                        if excerpt is not None:
                            row["snippet"] = excerpt
                            row["partial_message"] = record["partial_message"]
                            rows.append(row)
                if len(rows) >= limit or scanned >= MAX_SCAN or body_scanned >= MAX_BODY_SCAN:
                    # Sequence numbers of existing messages can decrease after
                    # EXPUNGE. New messages cannot displace a lower UID upward.
                    if pos == len(ids):
                        high = low - 1
                    elif fields.get(b"SEQ"):
                        high = min(high, fields[b"SEQ"] - 1)
                    return finish()
        high = low - 1
    return finish()


def read_messages(client, prefix, refs, offset, max_chars, show_to=False, *, cap=None, for_summary=False):
    """Share the metadata fetch and group messages by the selected MIME section."""
    uids = [parse_ref(ref, prefix) for ref in refs]
    cap = cap or (MAX_SECTION if len(refs) == 1 else BATCH_SECTION)
    records = {}
    plans = {}

    def fail(uid, message):
        records[uid] = {"ref": f"{prefix}-{uid}", "ok": False, "error": message}

    def load(ids, fields):
        try:
            return fetch(client, ids, fields)
        except ParseError:
            # A malformed response for one message must not hide its peers.
            if len(ids) > 1:
                return {k: v for uid in ids for k, v in load([uid], fields).items()}
            fail(ids[0], "无法读取此邮件的结构或正文。")
            return {}

    initial = load(uids, f"{header_query(show_to)} BODYSTRUCTURE")
    for uid, ref in zip(uids, refs):
        if uid in records:
            continue
        fields = initial.get(uid)
        if not fields:
            fail(uid, "找不到此邮件，可能已移动或删除。")
            continue
        try:
            attachments = []
            choices, names = body_plan(fields.get(b"BODYSTRUCTURE"), attachments)
            records[uid] = {
                "ok": True,
                **metadata(fields, ref),
                "attachment_names": names,
                "attachments": [
                    {k: a[k] for k in ("index", "name", "content_type", "encoded_bytes")}
                    for a in attachments
                ],
                "body": "",
                "body_status": "no_text",
                "next_offset": None,
                "partial_message": False,
            }
            if choices:
                plans[uid] = choices
        except BAD_FORMAT:
            fail(uid, "无法解析此邮件的结构。")

    # Try plain text first, then the HTML alternative only if necessary.
    for attempt in range(2):
        groups = defaultdict(list)
        for uid, parts in plans.items():
            if attempt < len(parts) and records[uid].get("body_status") in ("no_text", "empty"):
                groups[parts[attempt].number].append(uid)
        for section, members in groups.items():
            items = load(members, f"UID BODY.PEEK[{section}]<0.{cap}>")
            key = f"BODY[{section}]".encode("ascii")
            for uid in members:
                if not records[uid]["ok"]:
                    continue
                fields = items.get(uid, {})
                raw = fields.get(key + b"<0>", fields.get(key))
                if not isinstance(raw, bytes):
                    fail(uid, "未读到此邮件的正文，邮件可能已移动。")
                    continue
                part = plans[uid][attempt]
                try:
                    quotes = set() if for_summary and part.html else None
                    text = body_text(part, raw[:cap], quoted_lines=quotes)
                except BAD_FORMAT:
                    if attempt + 1 < len(plans[uid]):
                        continue
                    fail(uid, "无法解码此邮件的正文。")
                    continue
                end = offset + max_chars
                excerpt = text[offset:end]
                # A code in the subject or first segment may only be identified
                # by a label later in the already decoded part. Never fetch more.
                if for_summary and end < len(text) and contains_code(text):
                    records[uid]["code_detected"] = True
                if quotes:
                    # Mark only the bounded excerpt, after calculating offsets
                    # against the original text returned by read_mail.
                    first = text.count("\n", 0, offset)
                    excerpt = "\n".join(
                        ("> " if i in quotes else "") + line
                        for i, line in enumerate(excerpt.split("\n"), first)
                    )
                partial = part.size > len(raw) or len(raw) > cap
                records[uid].update(
                    body=excerpt,
                    body_status="truncated" if partial else "ok" if text else "empty",
                    next_offset=end if end < len(text) else None,
                    partial_message=partial,
                )
    return [records[uid] for uid in uids]
