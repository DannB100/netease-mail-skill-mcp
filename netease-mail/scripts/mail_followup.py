"""Match bounded Sent and INBOX header scans. No persistent tracking or delivery claims."""

from collections import Counter, defaultdict
from datetime import datetime
from email import policy
from email.parser import BytesHeaderParser

import mail_evidence
from mail_content import headers
from mail_reader import BAD_FORMAT, checked, fetch


def _addresses(raw, names, needle=""):
    msg = BytesHeaderParser(policy=policy.default).parsebytes(raw)
    found = set()
    for name in names:
        values = msg.get_all(name, [])
        if len(values) > 1 or any(v.defects for v in values):
            return set()
        for value in values:
            for addr in value.addresses:
                if addr.username and addr.domain and needle in str(addr).casefold():
                    found.add(addr.addr_spec.casefold())
    return found


def _sent(raw, msg, needle):
    fields = headers(raw)
    addresses = _addresses(raw, ("To", "Cc"), needle)
    return {
        "mid": mail_evidence.original_id(msg),
        "targets": addresses,
        "subject": fields["subject"],
        "to": fields.get("to", ""),
        "cc": fields.get("cc", ""),
    }


def _incoming(raw, msg):
    links = mail_evidence.reply_links(msg)
    if links is None:
        return None
    direct, thread = links
    flags = msg.get_all("Auto-Submitted", [])
    automatic = (
        len(flags) > 1 or any(str(v).strip().lower() != "no" for v in flags)
        or "X-Autoreply" in msg or "X-Autorespond" in msg
        or "List-Id" in msg
        or len(msg.get_all("Content-Type", [])) > 1
        or msg.get_content_type() in ("multipart/report", "message/delivery-status")
        or str(msg.get("Precedence", "")).strip().lower() in ("bulk", "list", "junk")
    )
    return {
        "direct": direct, "links": set(direct + thread), "automatic": automatic,
        "mid": mail_evidence.original_id(msg),
        "authors": _addresses(raw, ("From",)) if direct else set(),
    }


def scan(client, prefix, total, role, since, limit, needle=""):
    """One bounded UID search, then batches of at most ten header fetches."""
    names = (
        "MESSAGE-ID SUBJECT TO CC" if role == "sent" else
        "MESSAGE-ID IN-REPLY-TO REFERENCES FROM AUTO-SUBMITTED CONTENT-TYPE "
        "X-AUTOREPLY X-AUTORESPOND PRECEDENCE LIST-ID"
    )
    query = f"UID INTERNALDATE BODY.PEEK[HEADER.FIELDS ({names})]<0.65536>"
    ids = []
    if total:
        window = f"{max(1, total - limit + 1)}:{total}"
        data = checked(client.uid("SEARCH", "SINCE", since, window), "无法按日期筛选邮件。")
        ids = sorted({int(v) for part in data if part for v in part.split()}, reverse=True)[:limit]
    rows = []
    for pos in range(0, len(ids), 10):
        batch = ids[pos : pos + 10]
        fetched = fetch(client, batch, query)
        for uid in batch:
            fields = fetched.get(uid, {})
            raw = next((v for k, v in fields.items() if k.startswith(b"BODY[HEADER.FIELDS")), None)
            stamp = fields.get(b"INTERNALDATE")
            try:
                msg = mail_evidence.parse_headers(raw)
                if msg is None or not isinstance(stamp, datetime) or stamp.tzinfo is None:
                    continue
                row = _sent(raw, msg, needle) if role == "sent" else _incoming(raw, msg)
                if row is not None:
                    rows.append(dict(row, stamp=stamp, ref=f"{prefix}-{uid}"))
            except BAD_FORMAT:
                continue
    return rows, {
        "scanned": len(rows), "missing": len(ids) - len(rows), "older_unchecked": total > limit,
    }


def correlate(sent, inbox, account, filtered):
    """Strong matches require an exact direct parent and a matching non-self sender."""
    ids = Counter(item["mid"] for item in sent)
    by_parent = defaultdict(list)
    for reply in inbox:
        for mid in reply["links"] & ids.keys():
            by_parent[mid].append(reply)
    items = []
    for item in sent:
        mid, targets = item["mid"], item["targets"]
        if filtered and not targets:
            continue
        matches = by_parent[mid]
        direct = [
            row for row in matches if row["direct"] == [mid] and row["mid"] != mid and not row["automatic"]
            and row["authors"] == targets and row["stamp"] >= item["stamp"]
        ]
        if not mid or ids[mid] != 1:
            status, reason = "review", "invalid_or_duplicate_id"
        elif len(targets) != 1 or account.casefold() in targets:
            status, reason = "review", "ambiguous_recipient"
        elif direct:
            status, reason = "related", "direct_reference"
        elif matches:
            status, reason = "review", "indirect_or_unverified"
        else:
            status, reason = "candidate", "no_match_in_scan"
        items.append({
            "ref": item["ref"], "stored_at": item["stamp"].isoformat(), "subject": item["subject"],
            "to": item["to"], "cc": item["cc"], "status": status, "reason": reason,
            "inbox_ref": (direct or matches)[0]["ref"] if matches else None,
        })
    return items
