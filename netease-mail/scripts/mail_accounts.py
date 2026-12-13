"""Multi-account Windows Credential Manager storage with legacy target compatibility."""

import hashlib
import re
from dataclasses import dataclass

import mail_providers
import pywintypes
import win32cred
from mail_reader import MailError

LEGACY_TARGET = "netease-mail/imap/v1"
LEGACY_ID = "legacy"
AUTO_PROFILE = "auto"
AUTO_LABEL = "自动识别（个人 / VIP / 上海海事大学）"

NOT_CONFIGURED = "尚未配置网易邮箱。请在本机运行 scripts/setup_mail.pyw，授权码不要发到聊天中。"
NO_DEFAULT = "当前未设置默认账号，请在本机运行 scripts/setup_mail.pyw 选择或添加默认账号。"
MISSING_DEFAULT = "当前默认账号已删除或不可用，请在本机运行 scripts/setup_mail.pyw 重新选择默认账号。"
CRED_ERROR = "无法访问当前用户的 Windows 凭据管理器。"
CORRUPT_ERROR = "本地凭据格式异常，请在配置窗口重新保存或删除该账号。"
INVALID_PROFILE = "不支持该服务区预设，请在列表中重新选择。"

_ID_RE = re.compile(r"[0-9a-f]{16}")
_CODE_RE = re.compile(r"[!-~]{1,256}")


class Account(tuple):
    """Unpacks as (email, code) while exposing the selected provider .profile."""

    def __new__(cls, email: str, code: str, profile: str = AUTO_PROFILE):
        obj = super().__new__(cls, (email, code))
        obj.profile = profile
        return obj

    @property
    def email(self) -> str:
        return self[0]

    @property
    def code(self) -> str:
        return self[1]

    def __repr__(self) -> str:
        return f"Account(email={self[0]!r}, profile={self.profile!r})"

    def __str__(self) -> str:
        return repr(self)


@dataclass(frozen=True)
class AccountSummary:
    """Password-free account metadata for selection UI and inspection."""

    account_id: str
    email: str
    profile: str
    is_default: bool
    legacy: bool = False


def list_profiles() -> dict[str, mail_providers.Provider]:
    return dict(mail_providers.PROFILES)


def normalize_profile(profile: str | None) -> str:
    if profile is None or profile == AUTO_PROFILE:
        return AUTO_PROFILE
    if isinstance(profile, str) and profile in list_profiles():
        return profile
    raise MailError(INVALID_PROFILE)


def profile_label(profile: str) -> str:
    if profile == AUTO_PROFILE:
        return AUTO_LABEL
    info = list_profiles().get(profile)
    return getattr(info, "label", profile) if info is not None else f"未知预设（{profile}）"


def resolve_profile(address: str, profile: str = AUTO_PROFILE):
    """Resolve provider endpoints without ever accepting arbitrary server hostnames."""
    profile = normalize_profile(profile)
    return mail_providers.resolve(address, profile)


def _acct_prefix(target: str) -> str:
    return f"{target}/acct/"


def _default_target(target: str) -> str:
    return f"{target}/default"


def _account_id(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:16]


def _read_raw(target_name: str):
    try:
        return win32cred.CredRead(target_name, win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as exc:
        if exc.winerror == 1168:
            return None
        raise MailError(CRED_ERROR) from None


def _enum_v2(target: str) -> list[dict]:
    prefix = _acct_prefix(target)
    try:
        entries = win32cred.CredEnumerate(prefix + "*", 0)
    except pywintypes.error as exc:
        if exc.winerror == 1168:
            return []
        raise MailError(CRED_ERROR) from None
    result = []
    for entry in entries or ():
        name = entry.get("TargetName", "")
        if isinstance(name, str) and name.startswith(prefix) and _ID_RE.fullmatch(name[len(prefix) :]):
            result.append(entry)
    return result


def _write_raw(target_name: str, username: str, blob: str, comment: str = "") -> None:
    payload = {
        "Type": win32cred.CRED_TYPE_GENERIC,
        "TargetName": target_name,
        "UserName": username,
        "CredentialBlob": blob,
        "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
    }
    if comment:
        payload["Comment"] = comment
    try:
        win32cred.CredWrite(payload, 0)
    except pywintypes.error:
        raise MailError(CRED_ERROR) from None


def _delete_raw(target_name: str) -> None:
    try:
        win32cred.CredDelete(target_name, win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as exc:
        if exc.winerror != 1168:
            raise MailError(CRED_ERROR) from None


def _decode_blob(entry: dict) -> str:
    try:
        raw = entry["CredentialBlob"]
        code = raw.decode("utf-16-le") if isinstance(raw, (bytes, bytearray)) else str(raw)
    except (KeyError, UnicodeError, TypeError):
        raise MailError(CORRUPT_ERROR) from None
    if not _CODE_RE.fullmatch(code):
        raise MailError(CORRUPT_ERROR)
    return code


def _parse_profile(comment, *, strict: bool = True) -> str:
    if not comment:
        return AUTO_PROFILE
    if isinstance(comment, str) and comment.startswith("profile="):
        value = comment[len("profile=") :]
        return normalize_profile(value) if strict else value
    if strict:
        raise MailError(CORRUPT_ERROR)
    return AUTO_PROFILE


def _entry_to_account(entry: dict, profile: str) -> Account:
    email = entry.get("UserName")
    if not isinstance(email, str) or not email.strip():
        raise MailError(CORRUPT_ERROR)
    return Account(email.strip(), _decode_blob(entry), normalize_profile(profile))


def _read_default_state(target: str) -> tuple[bool, str]:
    entry = _read_raw(_default_target(target))
    if entry is None:
        return False, ""
    comment = entry.get("Comment")
    if isinstance(comment, str) and comment.startswith("default="):
        return True, comment[len("default=") :]
    user = entry.get("UserName")
    if isinstance(user, str) and user and user != "(none)":
        return True, user
    return True, ""


def _write_default(target: str, account_id: str) -> None:
    _write_raw(
        _default_target(target),
        account_id or "(none)",
        "",
        comment=f"default={account_id}",
    )


def credentials(target: str = LEGACY_TARGET) -> Account:
    """Return the active default Account, staying compatible with legacy credentials."""
    has_default, selected = _read_default_state(target)
    if has_default:
        if not selected:
            raise MailError(NO_DEFAULT)
        if selected == LEGACY_ID:
            entry = _read_raw(target)
            if entry is None:
                raise MailError(MISSING_DEFAULT)
            return _entry_to_account(entry, AUTO_PROFILE)
        if _ID_RE.fullmatch(selected):
            entry = _read_raw(_acct_prefix(target) + selected)
            if entry is None:
                raise MailError(MISSING_DEFAULT)
            return _entry_to_account(entry, _parse_profile(entry.get("Comment"), strict=True))
        raise MailError(CORRUPT_ERROR)

    v2 = _enum_v2(target)
    if v2:
        raise MailError(NO_DEFAULT)
    legacy = _read_raw(target)
    if legacy is not None:
        return _entry_to_account(legacy, AUTO_PROFILE)
    raise MailError(NOT_CONFIGURED)


def list_accounts(target: str = LEGACY_TARGET) -> list[AccountSummary]:
    """List saved accounts without exposing any passwords."""
    has_default, selected = _read_default_state(target)
    legacy = _read_raw(target)
    v2 = _enum_v2(target)
    items: list[AccountSummary] = []

    if legacy is not None:
        email = legacy.get("UserName", "")
        if isinstance(email, str) and email.strip():
            is_default = (selected == LEGACY_ID) if has_default else (not v2)
            items.append(AccountSummary(LEGACY_ID, email.strip(), AUTO_PROFILE, is_default, legacy=True))

    prefix = _acct_prefix(target)
    for entry in v2:
        email = entry.get("UserName", "")
        if not isinstance(email, str) or not email.strip():
            continue
        aid = entry["TargetName"][len(prefix) :]
        profile = _parse_profile(entry.get("Comment"), strict=False)
        items.append(
            AccountSummary(aid, email.strip(), profile, has_default and selected == aid, legacy=False)
        )

    items.sort(key=lambda item: (not item.is_default, item.email.lower(), item.legacy))
    return items


def get_account(account_id: str, target: str = LEGACY_TARGET) -> Account:
    """Read a specific saved Account by ID (used when testing a selected entry)."""
    if account_id == LEGACY_ID:
        entry = _read_raw(target)
        if entry is None:
            raise MailError("未找到该已保存账号。")
        return _entry_to_account(entry, AUTO_PROFILE)
    if isinstance(account_id, str) and _ID_RE.fullmatch(account_id):
        entry = _read_raw(_acct_prefix(target) + account_id)
        if entry is None:
            raise MailError("未找到该已保存账号。")
        return _entry_to_account(entry, _parse_profile(entry.get("Comment"), strict=True))
    raise MailError("账号标识无效。")


def save_account(
    email: str,
    code: str,
    profile: str = AUTO_PROFILE,
    *,
    target: str = LEGACY_TARGET,
    make_default: bool = True,
) -> str:
    """Save or update an account in Windows Credential Manager while preserving legacy accounts."""
    if not isinstance(email, str) or not email.strip():
        raise MailError("请填写完整的邮箱地址。")
    if not isinstance(code, str) or not _CODE_RE.fullmatch(code.strip()):
        raise MailError("请使用有效的客户端授权码，不要包含空格。")
    email = email.strip()
    code = code.strip()
    profile = normalize_profile(profile)
    resolve_profile(email, profile)

    has_default, _ = _read_default_state(target)
    legacy = _read_raw(target)
    v2 = _enum_v2(target)
    legacy_email = legacy.get("UserName", "").strip().lower() if legacy else ""

    if legacy is not None and legacy_email == email.lower():
        if profile == AUTO_PROFILE:
            _write_raw(target, email, code)
            if make_default and (has_default or v2):
                _write_default(target, LEGACY_ID)
            return LEGACY_ID
        aid = _account_id(email)
        _write_raw(_acct_prefix(target) + aid, email, code, comment=f"profile={profile}")
        if make_default:
            _write_default(target, aid)
        _delete_raw(target)
        return aid

    if legacy is None and not v2 and not has_default and profile == AUTO_PROFILE and make_default:
        _write_raw(target, email, code)
        return LEGACY_ID

    aid = _account_id(email)
    _write_raw(_acct_prefix(target) + aid, email, code, comment=f"profile={profile}")
    if make_default:
        _write_default(target, aid)
    elif not has_default and legacy is not None:
        _write_default(target, LEGACY_ID)
    return aid


def set_default(account_id: str, target: str = LEGACY_TARGET) -> AccountSummary:
    """Explicitly switch the default account."""
    accounts = list_accounts(target)
    chosen = next((item for item in accounts if item.account_id == account_id), None)
    if chosen is None:
        raise MailError("未找到要设为默认的账号。")
    _write_default(target, account_id)
    return AccountSummary(
        chosen.account_id, chosen.email, chosen.profile, is_default=True, legacy=chosen.legacy
    )


def delete_account(account_id: str, target: str = LEGACY_TARGET) -> bool:
    """Delete one saved account. Never silently switches default when removing the default."""
    accounts = list_accounts(target)
    chosen = next((item for item in accounts if item.account_id == account_id), None)
    if chosen is None:
        raise MailError("未找到要删除的账号。")

    remaining = [item for item in accounts if item.account_id != account_id]
    cred_target = target if account_id == LEGACY_ID else _acct_prefix(target) + account_id

    if remaining:
        if chosen.is_default:
            _write_default(target, "")
        _delete_raw(cred_target)
    else:
        _delete_raw(cred_target)
        _delete_raw(_default_target(target))
    return chosen.is_default
