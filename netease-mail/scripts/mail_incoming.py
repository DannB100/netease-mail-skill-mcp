"""Read exactly one named MIME part. Never use a remote name as a local path."""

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
from mail_reader import BAD_FORMAT, MailError, fetch, parse_ref

MAX_WIRE = 15 * 1024 * 1024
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


def receive(client, prefix, ref, index, *, extract):
    uid = parse_ref(ref, prefix)
    # Only structure metadata is requested before validating the part index and size.
    result = fetch(client, [uid], "UID BODYSTRUCTURE").get(uid, {})
    entries = []
    try:
        body_plan(result.get(b"BODYSTRUCTURE"), entries)
    except BAD_FORMAT:
        raise MailError("无法识别邮件结构，可能已移动或删除。") from None
    if not 1 <= index <= len(entries):
        raise MailError("附件编号无效，请先用 read_mail 查看 attachments。")
    entry = entries[index - 1]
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
    ext = Path(name).suffix.lower()
    if re.search(r'[\\/:<>"|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', name) or name.startswith("."):
        raise MailError("附件名异常，未下载。")
    if ext not in TEXT | DOCUMENT and (extract or ext not in IMAGES):
        raise MailError("支持提取 PDF、DOCX、TXT、MD、CSV，下载还支持 PNG 和 JPEG。")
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
        "index": index,
        "name": name,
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
