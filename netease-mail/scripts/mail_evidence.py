"""Conservative header-only evidence classification for outbound Message-ID tracking."""

import re
from email import policy
from email.parser import BytesHeaderParser

MAX_HEADER_BYTES = 65536
ROLES = frozenset({"sent", "inbox", "junk"})
MESSAGE_ID = re.compile(r"<[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,180}@[a-zA-Z0-9.-]{1,180}>")
_ID_LIST = re.compile(rf"[ \t]*(?:{MESSAGE_ID.pattern}[ \t]*)+")
_FOLD = re.compile(r"\r?\n[ \t]+")
_PARAM_TOKEN = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")


def _unfold_ascii(value: str) -> str | None:
    if not isinstance(value, str) or not value.isascii():
        return None
    unfolded = _FOLD.sub(" ", value)
    if "\r" in unfolded or "\n" in unfolded or "\x00" in unfolded:
        return None
    return unfolded


def _single_header(msg, name: str) -> tuple[bool, str | None]:
    """Return (ok, value). Fails if a header appears more than once or is malformed."""
    values = msg.get_all(name, [])
    if not values:
        return True, None
    if len(values) != 1:
        return False, None
    unfolded = _unfold_ascii(values[0])
    if unfolded is None:
        return False, None
    return True, unfolded


def _parse_id_list(value: str | None) -> list[str] | None:
    """Strictly extract whitespace/bracket-delimited Message-IDs; reject junk or truncation."""
    if value is None:
        return []
    stripped = value.strip(" \t")
    if not stripped:
        return []
    if not _ID_LIST.fullmatch(stripped):
        return None
    return MESSAGE_ID.findall(stripped)


def _is_delivery_status_report(raw_content_type: str | None) -> tuple[bool, bool]:
    """Return (ok, is_dsn) strictly for Content-Type: multipart/report; report-type=delivery-status."""
    if raw_content_type is None:
        return True, False
    # Parse via stdlib MIME header parser on the single unfolded Content-Type value.
    probe = BytesHeaderParser(policy=policy.compat32).parsebytes(
        f"Content-Type: {raw_content_type}\r\n\r\n".encode("ascii")
    )
    if probe.get_payload() or probe.defects:
        return False, False
    params = probe.get_params(header="content-type", failobj=None, unquote=True)
    if not params:
        return False, False
    media_type = params[0][0].strip().lower()
    if media_type != "multipart/report":
        return True, False

    report_types: list[str] = []
    for key, val in params[1:]:
        if not isinstance(key, str) or not _PARAM_TOKEN.fullmatch(key.strip()):
            return False, False
        if key.strip().lower() == "report-type":
            if not isinstance(val, str):
                return False, False
            report_types.append(val.strip().lower())
    if len(report_types) > 1:
        return False, False
    return True, report_types == ["delivery-status"]


def parse_headers(raw: bytes):
    """Reject malformed, truncated or non-header input before interpreting IDs."""
    if not isinstance(raw, bytes) or not raw or len(raw) >= MAX_HEADER_BYTES:
        return None
    if b"\x00" in raw or not raw.endswith(b"\n") or b"\r" in raw.replace(b"\r\n", b""):
        return None
    msg = BytesHeaderParser(policy=policy.compat32).parsebytes(raw)
    return None if msg.get_payload() or msg.defects else msg


def original_id(msg):
    ok, value = _single_header(msg, "Message-ID")
    candidate = value.strip(" \t") if ok and value else ""
    return candidate if MESSAGE_ID.fullmatch(candidate) else None


def reply_links(msg):
    """Return direct parents and thread references separately, or None for ambiguous headers."""
    ok_mid, _ = _single_header(msg, "Message-ID")
    ok_irt, irt = _single_header(msg, "In-Reply-To")
    ok_ref, refs = _single_header(msg, "References")
    if not (ok_mid and ok_irt and ok_ref):
        return None
    direct, thread = _parse_id_list(irt), _parse_id_list(refs)
    if direct is None or thread is None:
        return None
    return direct, thread


def classify(raw: bytes, message_id: str, role: str) -> str | None:
    """Classify header-only evidence for an original bracketed Message-ID.

    Returns:
      - "sent_copy" when role == "sent" and the unique Message-ID exactly matches message_id.
      - "possible_dsn" when role in {"inbox", "junk"}, In-Reply-To or References exactly
        contains message_id, and Content-Type is multipart/report; report-type=delivery-status.
      - "related" when role in {"inbox", "junk"} and In-Reply-To or References exactly
        contains message_id (without a delivery-status report Content-Type).
      - None for non-matches, ambiguous/duplicate headers, truncation, or invalid input.
    """
    if (
        not isinstance(raw, bytes)
        or not isinstance(message_id, str)
        or not isinstance(role, str)
        or role not in ROLES
        or not MESSAGE_ID.fullmatch(message_id)
    ):
        return None
    msg = parse_headers(raw)
    if msg is None:
        return None
    if role == "sent":
        return "sent_copy" if original_id(msg) == message_id else None
    links = reply_links(msg)
    if links is None:
        return None
    irt_ids, ref_ids = links
    if message_id not in irt_ids and message_id not in ref_ids:
        return None

    ct_values = msg.get_all("Content-Type", [])
    if len(ct_values) > 1:
        return None
    if not ct_values:
        return "related"
    ct_val = _unfold_ascii(ct_values[0])
    if ct_val is None:
        return "related"
    ok_dsn, is_dsn = _is_delivery_status_report(ct_val)
    if not ok_dsn:
        return None
    return "possible_dsn" if is_dsn else "related"
