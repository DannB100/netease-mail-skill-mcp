"""Validate local attachments and take bounded snapshots before SMTP submission."""

import hashlib
import io
import os
import re
import stat
import zipfile
import zlib
from contextlib import suppress
from pathlib import Path

from mail_reader import MailError

MAX_ATTACHMENTS = 5
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ZIP_ENTRIES = 200
MAX_ZIP_UNCOMPRESSED = 50 * 1024 * 1024

ALLOWED_TYPES = {
    ".txt": ("text", "plain"),
    ".md": ("text", "markdown"),
    ".csv": ("text", "csv"),
    ".pdf": ("application", "pdf"),
    ".doc": ("application", "msword"),
    ".docx": ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".xls": ("application", "vnd.ms-excel"),
    ".xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".ppt": ("application", "vnd.ms-powerpoint"),
    ".pptx": ("application", "vnd.openxmlformats-officedocument.presentationml.presentation"),
    ".rtf": ("application", "rtf"),
    ".odt": ("application", "vnd.oasis.opendocument.text"),
    ".ods": ("application", "vnd.oasis.opendocument.spreadsheet"),
    ".odp": ("application", "vnd.oasis.opendocument.presentation"),
    ".png": ("image", "png"),
    ".jpg": ("image", "jpeg"),
    ".jpeg": ("image", "jpeg"),
    ".gif": ("image", "gif"),
    ".webp": ("image", "webp"),
    ".zip": ("application", "zip"),
}

BLOCKED_EXTS = {
    ".exe",
    ".bat",
    ".cmd",
    ".com",
    ".scr",
    ".msi",
    ".msp",
    ".ps1",
    ".psm1",
    ".psd1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".wsh",
    ".hta",
    ".lnk",
    ".url",
    ".dll",
    ".sys",
    ".drv",
    ".cpl",
    ".reg",
    ".inf",
    ".scf",
    ".pif",
    ".jar",
    ".py",
    ".pyw",
    ".sh",
    ".bash",
    ".pem",
    ".key",
    ".pfx",
    ".p12",
    ".p8",
    ".ppk",
    ".kdbx",
    ".jks",
    ".keystore",
    ".env",
    ".rdp",
    ".ovpn",
    ".kubeconfig",
    ".netrc",
    ".npmrc",
    ".pypirc",
}
RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    "clock$",
    "conin$",
    "conout$",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
SENSITIVE_DIRS = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".codex",
    ".claude",
    ".gemini",
    ".git",
    ".hg",
    ".svn",
    ".config",
    "netease-mail",
    "credentials",
    "protect",
    "vault",
}
SENSITIVE_TOKENS = {
    "credential",
    "credentials",
    "secret",
    "secrets",
    "password",
    "passwords",
    "passwd",
    "shadow",
    "privkey",
    "keystore",
    "keychain",
    "apikey",
    "netrc",
    "npmrc",
    "pypirc",
    "kubeconfig",
    "cookies",
    "ntds",
    "lsass",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "authorized_keys",
    "known_hosts",
}
SENSITIVE_SUBSTRINGS = (
    "private_key",
    "private-key",
    "api_key",
    "api-key",
    "access_key",
    "access-key",
    "secret_key",
    "secret-key",
    "auth_token",
    "auth-token",
    "client_secret",
    "master.key",
    "login data",
    "web data",
)


def _is_link(st):
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(stat.S_ISLNK(st.st_mode) or (attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _is_pe_binary(raw):
    if len(raw) < 64 or raw[:2] != b"MZ":
        return False
    offset = int.from_bytes(raw[60:64], "little")
    return 0 <= offset <= len(raw) - 4 and raw[offset : offset + 4] == b"PE\x00\x00"


def _is_sensitive_name(name):
    low = name.lower()
    if low.startswith(".") or any(item in low for item in SENSITIVE_SUBSTRINGS):
        return True
    parts = low.split(".")
    if any(f".{ext}" in BLOCKED_EXTS for ext in parts[1:]):
        return True
    stem = parts[0]
    if stem in SENSITIVE_TOKENS:
        return True
    tokens = {tok for tok in re.split(r"[^a-z0-9]+", low.rsplit(".", 1)[0]) if tok}
    return bool(tokens & SENSITIVE_TOKENS)


def _inspect_zip(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _inspect_entries(archive)
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, EOFError, zlib.error):
        raise MailError("无法完整校验 ZIP，请使用未加密、未损坏的普通 ZIP 文件。") from None


def _inspect_entries(archive):
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise MailError(f"ZIP 压缩包内文件过多，最多允许 {MAX_ZIP_ENTRIES} 项。")
    total = 0
    names = set()
    for info in infos:
        total += max(0, info.file_size)
        if total > MAX_ZIP_UNCOMPRESSED:
            raise MailError("ZIP 压缩包解压后体积过大，已拒绝发送。")
        if info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise MailError("ZIP 仅支持未加密的存储或 Deflate 格式。")
        if (
            stat.S_ISLNK(info.external_attr >> 16)
            or info.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise MailError("ZIP 压缩包内不得包含链接。")
        segs = _check_raw_path(info.orig_filename, relative_only=True)
        key = "/".join(segs).casefold()
        if key in names or any(s.startswith(".") or s.lower() in SENSITIVE_DIRS for s in segs):
            raise MailError("ZIP 中存在重复文件名或敏感路径。")
        names.add(key)
        if info.is_dir():
            if info.file_size:
                raise MailError("ZIP 目录条目异常。")
            continue
        leaf = segs[-1]
        ext = Path(leaf).suffix.lower()
        if _is_sensitive_name(leaf) or ext not in ALLOWED_TYPES or ext == ".zip":
            raise MailError("ZIP 内仅允许受支持的文档和图片，不允许嵌套压缩包。")
        # Read in memory only. ZipFile checks the local header and CRC on read.
        with archive.open(info) as member:
            data = member.read(info.file_size + 1)
        if len(data) != info.file_size:
            raise MailError("ZIP 条目长度异常。")
        _inspect_content(ext, data)


def _inspect_content(ext, raw):
    if (
        b"PRIVATE KEY-----" in raw
        or b"openssh-key-v1\x00" in raw
        or raw.startswith((b"\x03\xd9\xa2\x9a", b"SQLite format 3\x00"))
    ):
        raise MailError("附件内容疑似密钥或敏感凭据库，已停止处理。")
    if _is_pe_binary(raw) or raw.startswith(b"\x7fELF"):
        raise MailError("不支持将可执行程序或动态库作为附件处理。")
    if ext == ".zip":
        _inspect_zip(raw)
    elif ext not in {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"} and zipfile.is_zipfile(
        io.BytesIO(raw)
    ):
        raise MailError("附件实际为 ZIP 压缩包，请保留原始扩展名。")


def _check_raw_path(value, *, relative_only=False):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 1024
        or re.search(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]", value)
    ):
        raise MailError("附件路径无效。")
    if re.match(r"^[\\/]{2}", value):
        raise MailError("不允许从网络共享路径读取附件。")
    if relative_only:
        if value.startswith(("/", "\\")) or ":" in value:
            raise MailError("MCP 不接受本地绝对路径或盘符路径，请仅传入专用附件目录内的相对文件名。")
        body = value
    else:
        if re.match(r"^[a-zA-Z]:(?![/\\])", value):
            raise MailError("附件路径格式无效，请使用明确的本地文件路径。")
        body = value[2:] if re.match(r"^[a-zA-Z]:[/\\]", value) else value
        if ":" in body:
            raise MailError("附件路径不得包含备用数据流或非法冒号。")
    segments = [seg for seg in re.split(r"[/\\]+", body) if seg]
    if not segments or ".." in segments or (relative_only and "." in segments):
        raise MailError("附件路径不得包含上级目录跳转（..）。")
    if any(seg != seg.rstrip(" .") for seg in segments if seg != "."):
        raise MailError("附件文件名或目录名不得以空格或句点结尾。")
    if any(seg.partition(".")[0].rstrip().lower() in RESERVED_NAMES for seg in segments):
        raise MailError("附件路径不能使用 Windows 保留名称。")
    return segments


def _walk_existing_dirs(directory: Path):
    parts = directory.parts
    if not parts:
        raise MailError("附件目录无效。")
    sys_root = os.path.abspath(os.environ.get("SystemRoot", r"C:\Windows")).lower()
    cur = Path(parts[0])
    try:
        if _is_link(os.lstat(cur)):
            raise MailError("附件路径不得包含符号链接或目录联接。")
        for part in parts[1:]:
            if part.startswith(".") or part.lower() in SENSITIVE_DIRS:
                raise MailError("禁止从隐藏配置目录或凭据目录读取附件。")
            cur = cur / part
            if str(cur).lower() == sys_root:
                raise MailError("禁止从系统目录读取附件。")
            st = os.lstat(cur)
            if _is_link(st):
                raise MailError("附件路径不得包含符号链接或目录联接。")
            if not stat.S_ISDIR(st.st_mode):
                raise MailError("附件所在路径不是有效目录。")
    except FileNotFoundError:
        raise MailError("未找到指定的附件目录或文件。") from None
    except OSError:
        raise MailError("无法访问指定的附件路径。") from None


def attachment_root(directory):
    if isinstance(directory, Path):
        directory = os.fspath(directory)
    _check_raw_path(directory, relative_only=False)
    if not Path(directory).is_absolute():
        raise MailError("请用绝对路径指定专用附件目录。")
    target = Path(os.path.abspath(directory))
    _walk_existing_dirs(target)
    try:
        real = Path(os.path.realpath(target, strict=True))
    except OSError:
        raise MailError("无法确认专用附件目录。") from None
    if real.parent == real:
        raise MailError("专用附件目录不得为磁盘根目录。")
    forbidden = {Path.home().resolve(), Path.home().resolve().parent}
    for env_key in (
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "SystemRoot",
        "ProgramFiles",
        "ProgramData",
    ):
        val = os.environ.get(env_key)
        if val:
            with suppress(OSError):
                forbidden.add(Path(os.path.realpath(val)))
    if real in forbidden:
        raise MailError("请指定独立的专用附件子目录，不要使用用户主目录或系统目录。")
    return real


def _load_attachment(item, remaining, *, root_real=None, require_root=False):
    if require_root and root_real is None:
        raise MailError(
            "MCP 不接受任意本地路径；发附件请先在启动参数中通过 --attachment-dir 指定专用附件目录。"
        )
    segments = _check_raw_path(item, relative_only=require_root)
    if require_root:
        candidate = root_real.joinpath(*segments)
        _walk_existing_dirs(candidate.parent)
    else:
        base = Path(os.path.abspath(item))
        if root_real is not None and not Path(item).is_absolute():
            base = Path(os.path.abspath(root_real / item))
        candidate = base
        _walk_existing_dirs(candidate.parent)

    name = candidate.name
    if not 1 <= len(name) <= 180 or name.partition(".")[0].lower() in RESERVED_NAMES:
        raise MailError("附件文件名无效。")
    if _is_sensitive_name(name):
        raise MailError("禁止发送疑似凭据、密钥、脚本或隐藏敏感文件。")
    ext = candidate.suffix.lower()
    if ext not in ALLOWED_TYPES:
        raise MailError("不支持该附件类型，仅允许常见办公文档、文本、图片及 ZIP 压缩包。")
    maintype, subtype = ALLOWED_TYPES[ext]

    try:
        st = os.lstat(candidate)
    except FileNotFoundError:
        raise MailError("未找到指定的附件文件。") from None
    except OSError:
        raise MailError("无法读取指定的附件文件。") from None

    if _is_link(st):
        raise MailError("不允许发送符号链接、目录联接或快捷方式。")
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
        raise MailError("禁止发送隐藏文件或系统文件。")
    if not stat.S_ISREG(st.st_mode):
        raise MailError("附件必须是普通本地文件。")
    if st.st_nlink > 1:
        raise MailError("不允许发送硬链接文件，请使用独立的原始文件。")
    if st.st_size > remaining:
        raise MailError("附件总大小超出 10 MiB 限制。")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(candidate, flags)
        with os.fdopen(fd, "rb") as handle:
            fst = os.fstat(handle.fileno())
            if not stat.S_ISREG(fst.st_mode) or fst.st_nlink > 1:
                raise MailError("附件文件状态异常或包含链接，已拒绝读取。")
            if st.st_ino and (st.st_dev, st.st_ino) != (fst.st_dev, fst.st_ino):
                raise MailError("附件在读取过程中发生变化，请重试。")
            real = Path(os.path.realpath(candidate, strict=True))
            if root_real is not None and not real.is_relative_to(root_real):
                raise MailError("附件路径超出允许的专用目录。")
            raw = handle.read(remaining + 1)
    except MailError:
        raise
    except OSError:
        raise MailError("无法安全读取指定的附件文件。") from None

    if len(raw) > remaining:
        raise MailError("附件总大小超出 10 MiB 限制。")
    _inspect_content(ext, raw)
    meta = {
        "name": name,
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "content_type": f"{maintype}/{subtype}",
    }
    return meta, (name, maintype, subtype, raw)


def validate_paths(attachments, root, require_root):
    items = [] if attachments is None else attachments
    if not isinstance(items, list) or len(items) > MAX_ATTACHMENTS:
        raise MailError(f"attachments 须为附件列表，最多 {MAX_ATTACHMENTS} 个。")
    if items and require_root and root is None:
        raise MailError(
            "MCP 不接受任意本地路径；发附件请先在启动参数中通过 --attachment-dir 指定专用附件目录。"
        )
    for item in items:
        _check_raw_path(item, relative_only=require_root)
    return items


def load(items, root, require_root):
    root_real = attachment_root(root) if (items and root is not None) else None
    metas = []
    payloads = []
    seen_names = set()
    remaining = MAX_ATTACHMENT_BYTES
    for item in items:
        meta, payload = _load_attachment(item, remaining, root_real=root_real, require_root=require_root)
        key = meta["name"].lower()
        if key in seen_names:
            raise MailError("附件文件名重复，请核对后重试。")
        seen_names.add(key)
        remaining -= meta["size"]
        metas.append(meta)
        payloads.append(payload)

    return metas, payloads
