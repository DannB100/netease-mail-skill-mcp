"""Retrieve explicitly selected MIME parts. Never use a remote name as a local path."""

import base64
import binascii
import hashlib
import json
import os
import quopri
import re
import secrets
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

from mail_attachments import MAX_ATTACHMENT_BYTES, _inspect_content, attachment_root
from mail_content import body_plan, decode_bytes
from mail_reader import BAD_FORMAT, MailError, ParseError, fetch, parse_ref

MAX_WIRE = 15 * 1024 * 1024
MAX_BATCH_WIRE = 25 * 1024 * 1024
TEXT = {".txt", ".md", ".csv"}
DOCUMENT = {".docx", ".pdf"}
IMAGES = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}


def decode_payload(data, encoding):
    try:
        if encoding == b"BASE64":
            return base64.b64decode(re.sub(rb"[\t\r\n ]+", b"", data), validate=True)
        if encoding == b"QUOTED-PRINTABLE":
            return quopri.decodestring(data)
        if encoding in (b"7BIT", b"8BIT", b"BINARY"):
            return data
    except (ValueError, binascii.Error):
        pass
    raise MailError("附件传输编码异常，未保存。")


def _entries(result, *, name_limit=50):
    entries = []
    try:
        body_plan(result.get(b"BODYSTRUCTURE"), entries, name_limit=name_limit)
    except BAD_FORMAT:
        raise MailError("无法识别邮件结构，可能已移动或删除。") from None
    return entries


def receive(client, prefix, ref, index, *, extract):
    uid = parse_ref(ref, prefix)
    entries = _entries(fetch(client, [uid], "UID BODYSTRUCTURE").get(uid, {}))
    if not 1 <= index <= len(entries):
        raise MailError("附件编号无效，请先用 read_mail 查看 attachments。")
    return _read_part(client, uid, ref, entries[index - 1], extract=extract)


def _validate(entry, *, extract=False):
    number = entry["number"]
    size = entry["encoded_bytes"]
    if (
        not number
        or not re.fullmatch(r"[1-9]\d*(?:\.[1-9]\d*)*", number)
        or not isinstance(entry["encoding"], bytes)
    ):
        raise MailError("不支持嵌套邮件或复合附件。")
    if size is None or not 0 <= size <= MAX_WIRE:
        raise MailError("附件长度未知或编码后超过 15 MiB。")
    name = entry["name"]
    if entry.get("invalid_name"):
        raise MailError("原附件名过长或包含控制字符，未下载。")
    ext = Path(name).suffix.lower()
    if re.search(r'[\\/:<>"|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', name) or name.startswith("."):
        raise MailError("附件名异常，未下载。")
    if ext not in TEXT | DOCUMENT and (extract or ext not in IMAGES):
        raise MailError("支持提取 PDF、DOCX、TXT、MD、CSV，下载还支持 PNG 和 JPEG。")
    if entry["encoding"].upper() not in (b"BASE64", b"QUOTED-PRINTABLE", b"7BIT", b"8BIT", b"BINARY"):
        raise MailError("附件传输编码不受支持。")
    return ext


def _read_part(client, uid, ref, entry, *, extract=False):
    ext = _validate(entry, extract=extract)
    number, size = entry["number"], entry["encoded_bytes"]
    fields = fetch(client, [uid], f"UID BODY.PEEK[{number}]<0.{size + 1}>").get(uid, {})
    key = f"BODY[{number}]".encode("ascii")
    wire = fields.get(key + b"<0>", fields.get(key))
    if not isinstance(wire, bytes) or len(wire) != size:
        raise MailError("附件内容不完整或大小变化，未保存。")
    raw = decode_payload(wire, entry["encoding"].upper())
    if len(raw) > MAX_ATTACHMENT_BYTES:
        raise MailError("解码后附件超过 10 MiB。")
    _inspect_content(ext, raw)
    marker = {**IMAGES, ".pdf": b"%PDF-", ".docx": b"PK\x03\x04"}.get(ext)
    if (marker and not raw.startswith(marker)) or (ext in TEXT and b"\x00" in raw):
        raise MailError("附件与声明的文件类型不匹配。")
    meta = {
        "ref": ref,
        "index": entry["index"],
        "name": entry["name"],
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    return meta, raw, ext, entry["charset"]


def document(ext, raw):
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-E",
                "-P",
                "-X",
                "utf8",
                str(Path(__file__).with_name("mail_extract.py")),
                ext,
            ],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(proc.stdout)
        return data["text"], data["partial"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        raise MailError("文档无法解析，可能已加密、损坏、超出资源限制或缺少依赖。") from None


def text_page(part, offset, max_chars):
    meta, raw, ext, charset = part
    if ext in TEXT:
        text = decode_bytes(raw, charset)
        partial = len(text) > 200000
        text = text[:200000]
    else:
        text, partial = document(ext, raw)
    end = offset + max_chars
    return {
        **meta,
        "text": text[offset:end],
        "partial": partial,
        "next_offset": end if end < len(text) else None,
        "text_status": "ok" if text.strip() else "no_text",
    }


def save(part, root):
    meta, raw, ext, _ = part
    path = attachment_root(root) / f"mail-{meta['sha256'][:12]}-{secrets.token_hex(5)}{ext}"
    stage = path.with_suffix(".part")
    created = False
    try:
        with stage.open("xb") as stream:
            created = True
            stream.write(raw)
        # Mark downloaded content as originating from the Internet. A Windows
        # rename preserves the stream, and fails if the target already exists.
        with open(str(stage) + ":Zone.Identifier", "xb") as zone:
            zone.write(b"[ZoneTransfer]\r\nZoneId=3\r\n")
        os.rename(stage, path)
        created = False
    except OSError:
        raise MailError(
            "附件保存失败，请使用支持来源标记的本地 NTFS 目录，并检查写入权限和空间。"
        ) from None
    finally:
        if created:
            with suppress(OSError):
                stage.unlink()
    return {**meta, "saved_as": str(path)}


def validate_batch(values):
    if (
        not isinstance(values, list) or not 1 <= len(values) <= 10
        or not all(isinstance(v, str) for v in values) or len(set(values)) != len(values)
    ):
        raise MailError("每批请提供 1–10 个不重复的标识。")


def _structures(client, prefix, refs):
    ids = {ref: parse_ref(ref, prefix) for ref in refs}
    try:
        data = fetch(client, list(ids.values()), "UID BODYSTRUCTURE")
    except ParseError:
        # Some servers return malformed BODYSTRUCTURE for just one message.
        # Isolate it without retrying network failures or fetching any bodies.
        data = {}
        if len(ids) > 1:
            for uid in ids.values():
                with suppress(ParseError):
                    data.update(fetch(client, [uid], "UID BODYSTRUCTURE"))
    return {ref: data.get(uid, {}) for ref, uid in ids.items()}


def _selection(ref, entry):
    # Detect metadata changes across requests. This is not an access credential.
    fields = [ref, entry["index"], entry["number"], entry["name"], entry["content_type"],
              entry["encoded_bytes"], entry["encoding"].hex()]
    digest = hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:24]
    return f"{ref}:{entry['index']}:{digest}"


def inventory(client, prefix, refs):
    attachments, errors, truncated = [], [], []
    if not refs:
        return {"attachments": [], "errors": [], "failed": 0, "truncated_refs": []}
    for ref, result in _structures(client, prefix, refs).items():
        try:
            entries = _entries(result, name_limit=51)
        except MailError as exc:
            errors.append({"ref": ref, "error": str(exc)})
            continue
        if len(entries) > 50:
            truncated.append(ref)
        for entry in entries[:50]:
            item = {key: entry[key] for key in ("index", "name", "content_type", "encoded_bytes")}
            item.update(ref=ref, subdirectory=f"mail-{ref}")
            try:
                _validate(entry)
                item["selection"] = _selection(ref, entry)
            except MailError as exc:
                item["error"] = str(exc)
            attachments.append(item)
    return {"attachments": attachments, "errors": errors, "failed": len(errors), "truncated_refs": truncated}


def matches(item, name, kind, min_kib, max_kib):
    """Match the display name and the transfer size, never inspect file contents."""
    filename = item["name"].casefold()
    if name not in filename:
        return False
    if kind and kind not in (Path(filename).suffix.lstrip("."), item["content_type"].casefold()):
        return False
    size = item["encoded_bytes"]
    if min_kib is not None and (size is None or size < min_kib * 1024):
        return False
    if max_kib is not None and (size is None or size < 0 or size > max_kib * 1024):
        return False
    return True


def parse_selections(selections):
    validate_batch(selections)
    items = []
    for value in selections:
        match = re.fullmatch(r"([^:]+):([1-9]|[1-4][0-9]|50):[a-f0-9]{24}", value)
        if not match:
            raise MailError("请使用附件清单返回的 selection。")
        parse_ref(match[1])
        items.append((match[1], int(match[2]), value))
    return items


def receive_batch(client, prefix, items, progress=None):
    # Validate the entire plan before requesting the first piece of content.
    structures = _structures(client, prefix, [ref for ref, _, _ in items])
    try:
        entries = {ref: _entries(result) for ref, result in structures.items()}
    except MailError:
        raise MailError("选中邮件已移动、删除或结构不可读。尚未下载本批附件，请刷新清单。") from None
    plan = []
    for ref, index, selection in items:
        if index > len(entries[ref]):
            raise MailError("附件编号已变化，请重新获取清单。")
        entry = entries[ref][index - 1]
        _validate(entry)
        if _selection(ref, entry) != selection:
            raise MailError("附件信息已变化，请重新获取清单。")
        plan.append((ref, selection, entry))
    if sum(entry["encoded_bytes"] for _, _, entry in plan) > MAX_BATCH_WIRE:
        raise MailError("附件编码后合计超过 25 MiB，请分批保存。")

    # Finish IMAP (including logout) before writing files. A lost connection
    # cannot hide existing successes from the caller's retry decision.
    parts = []
    for ref, selection, entry in plan:
        row = {"selection": selection, "ref": ref, "index": entry["index"], "name": entry["name"]}
        try:
            part = _read_part(client, parse_ref(ref, prefix), ref, entry)
        except MailError as exc:
            row["error"] = str(exc)
            part = None
        parts.append((row, part))
        if progress:
            progress("核对并接收", len(parts), len(plan))
    return parts


def save_batch(parts, root, progress=None):
    results = []
    for row, part in parts:
        result = {**row, "ok": False}
        results.append(result)
        if part is None:
            if progress:
                progress("保存", len(results), len(parts))
            continue
        try:
            directory = attachment_root(root) / f"mail-{row['ref']}"
            directory.mkdir(exist_ok=True)
            if attachment_root(directory) != directory or directory.parent != root:
                raise MailError("附件目录已变化，未保存。")
            result.update(save(part, directory), ok=True)
        except MailError as exc:
            result["error"] = str(exc)
        except OSError:
            result["error"] = "无法创建或访问邮件子目录，请检查同名文件、目录权限和磁盘空间。"
        if progress:
            progress("保存", len(results), len(parts))
    saved = sum(row["ok"] for row in results)
    return {
        "ok": saved == len(results), "saved": saved, "failed": len(results) - saved,
        "results": results,
    }
