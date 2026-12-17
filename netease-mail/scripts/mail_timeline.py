"""Build a bounded conversation from exact, observed header references only."""

from collections import Counter, defaultdict
from datetime import datetime

import mail_evidence
from mail_content import headers
from mail_reader import BAD_FORMAT, MailError, checked, fetch, parse_ref

QUERY = (
    "UID INTERNALDATE BODY.PEEK[HEADER.FIELDS "
    "(MESSAGE-ID IN-REPLY-TO REFERENCES FROM TO SUBJECT)]<0.65536>"
)


def _parse(fields, ref, folder, role):
    raw = next((v for k, v in fields.items() if k.startswith(b"BODY[HEADER.FIELDS")), None)
    stamp = fields.get(b"INTERNALDATE")
    msg = mail_evidence.parse_headers(raw)
    if msg is None or not isinstance(stamp, datetime) or stamp.tzinfo is None:
        return None
    mid = mail_evidence.original_id(msg)
    if not mid:
        return None
    links = mail_evidence.reply_links(msg)
    direct, history = links or ([], [])
    values = headers(raw)
    return {
        "id": mid,
        "stamp": stamp,
        "direct": direct,
        "history": history,
        "ambiguous": links is None or len(direct) > 1 or mid in direct or mid in history,
        "message": {
            "ref": ref,
            "folder": folder,
            "role": role,
            "stored_at": stamp.isoformat(),
            "from": values["from"],
            "to": values.get("to", ""),
            "subject": values["subject"],
        },
    }


def scan(client, prefix, total, folder, role, limit, anchor=""):
    """Fetch the latest window and the selected message even if it is older."""
    anchor_uid = parse_ref(anchor, prefix) if anchor else None
    ids = []
    if total:
        window = f"{max(1, total - limit + 1)}:{total}"
        data = checked(client.uid("SEARCH", "ALL", window), "无法列出近期邮件。")
        ids = sorted({int(v) for part in data if part for v in part.split()}, reverse=True)[:limit]
    missing = max(0, min(total, limit) - len(ids))
    if anchor_uid is not None and anchor_uid not in ids:
        ids.append(anchor_uid)
    rows = []
    for pos in range(0, len(ids), 10):
        batch = ids[pos : pos + 10]
        fetched = fetch(client, batch, QUERY)
        for uid in batch:
            try:
                row = _parse(fetched.get(uid, {}), f"{prefix}-{uid}", folder, role)
            except BAD_FORMAT:
                row = None
            if row is None:
                if uid == anchor_uid:
                    raise MailError("原信缺失、邮件头不完整或没有有效的 Message-ID，无法建立时间线。")
                missing += 1
            else:
                rows.append(row)
    return rows, {
        "role": role,
        "folder": folder,
        "ok": True,
        "scanned": len(rows),
        "missing": missing,
        "ambiguous_links": sum(row["ambiguous"] for row in rows),
        "older_unchecked": total > len(ids),
    }


def assemble(rows, reports, anchor):
    """Walk both directions so a middle reply can recover parents, siblings and children."""
    counts = Counter(row["id"] for row in rows)
    unique = {row["id"]: row for row in rows if counts[row["id"]] == 1}
    root = next((mid for mid, row in unique.items() if row["message"]["ref"] == anchor), None)
    if root is None:
        raise MailError("原信的 Message-ID 不唯一，无法可靠区分会话。")

    edges = defaultdict(set)
    parents = {}
    unresolved = set()
    for mid, row in unique.items():
        if row["ambiguous"]:
            unresolved.add(mid)
            continue
        direct, history = row["direct"], row["history"]
        if not direct and not history:
            continue
        # Never connect two messages merely because they cite the same absent ID.
        parent = direct[0] if direct else history[-1]
        if parent not in unique:
            unresolved.add(mid)
            continue
        edges[mid].add(parent)
        edges[parent].add(mid)
        parents[mid] = (parent, "in_reply_to" if direct else "references")

    seen, pending = set(), [root]
    while pending:
        mid = pending.pop()
        if mid not in seen:
            seen.add(mid)
            pending.extend(edges[mid] - seen)

    messages = []
    for mid in sorted(seen, key=lambda key: (unique[key]["stamp"], unique[key]["message"]["ref"])):
        entry = {**unique[mid]["message"], "anchor": mid == root}
        if mid in parents:
            parent, evidence = parents[mid]
            entry.update(parent_ref=unique[parent]["message"]["ref"], link=evidence)
        messages.append(entry)
    # One parent at most per node. A connected component with no root has a cycle.
    cycle = all(mid in parents for mid in seen)
    duplicates = sum(n for n in counts.values() if n > 1)
    return {
        "folders": reports,
        "partial": bool(
            duplicates or cycle or unresolved.intersection(seen)
            or any(not f["ok"] or f["missing"] or f["ambiguous_links"] or f["older_unchecked"] for f in reports)
        ),
        "duplicate_messages": duplicates,
        "unresolved": len(unresolved.intersection(seen)),
        "cycle": cycle,
        "count": len(messages),
        "messages": messages,
    }
