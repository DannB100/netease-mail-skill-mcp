"""Select text sections from IMAP BODYSTRUCTURE and decode untrusted mail locally."""

import base64
import binascii
import codecs
import quopri
import re
from dataclasses import dataclass
from email import policy
from email.errors import HeaderParseError
from email.header import decode_header
from email.parser import BytesHeaderParser
from email.utils import collapse_rfc2231_value, decode_params, unquote
from html.parser import HTMLParser


def decode_bytes(data: bytes, charset: str = "", partial=False) -> str:
    """Handle mislabeled Chinese mail without treating arbitrary codecs as text."""
    charset = charset.lower().strip()
    if charset in ("gb2312", "gbk", "x-gbk", "gb_2312-80", "cp936"):
        charset = "gb18030"
    if data.startswith(b"\xef\xbb\xbf"):
        charset = "utf-8-sig"
    elif charset in ("iso-8859-1", "latin1", "latin-1", "windows-1252") and not data.isascii():
        # Some mailers label UTF-8 Chinese as a Western single-byte fallback.
        # Prefer it only if decoding succeeds AND actually yields CJK text.
        try:
            candidate = codecs.getincrementaldecoder("utf-8")().decode(data, final=not partial)
            if re.search(r"[\u3400-\u9fff]", candidate):
                return candidate
        except UnicodeDecodeError:
            pass
    for encoding in (charset, "utf-8", "gb18030"):
        if encoding and re.fullmatch(r"[a-z0-9._-]{1,48}", encoding):
            try:
                if partial and encoding in ("utf-8", "utf8", "utf-8-sig", "gb18030", "big5"):
                    # Ignore an incomplete trailing character, not the rest of a
                    # valid UTF-8/GBK message. This keeps continuation offsets stable.
                    return codecs.getincrementaldecoder(encoding)().decode(data, final=False)
                return data.decode(encoding)
            except (LookupError, UnicodeError, ValueError):
                pass
    return data.decode("utf-8", "replace")


def clean_line(value, length=1024):
    return " ".join(str(value).replace("\x00", "").split())[:length]


def decode_words(value):
    if "=?" not in value:
        return value
    try:
        # decode_header uses raw-unicode-escape for segments next to RFC 2047
        # words. Preserve literal Unicode in mixed, non-standard headers.
        parts = decode_header(value.encode("utf-8").decode("latin-1"))
        if len(parts) == 1 and isinstance(parts[0][0], str):
            return value
        return "".join(
            decode_bytes(chunk, charset or "") if isinstance(chunk, bytes) else chunk
            for chunk, charset in parts
        )
    except (HeaderParseError, ValueError, UnicodeError, LookupError, binascii.Error):
        return value


def headers(raw):
    # Real messages sometimes contain unencoded GBK or malformed address syntax.
    # Extract each field independently so one bad header cannot drop a page.
    msg = BytesHeaderParser(policy=policy.compat32).parsebytes(raw)
    fields = {}
    for key, value in msg.raw_items():
        key = key.lower()
        if key in ("from", "subject", "date", "to", "cc", "reply-to") and key not in fields:
            decoded = decode_bytes(value.encode("ascii", "surrogateescape"))
            fields[key] = clean_line(decode_words(decoded))
    return {"from": "", "subject": "", "date": "", **fields}


def parameter(params, key):
    """Return a single MIME parameter, including split RFC 2231 filenames."""
    if not isinstance(params, tuple):
        return ""
    pairs = [
        (name.lower().decode("ascii", "ignore"), decode_bytes(value))
        for name, value in zip(params[::2], params[1::2])
        if isinstance(name, bytes) and isinstance(value, bytes)
    ]
    direct = next((value for name, value in pairs if name == key), "")
    extended = [(name, value) for name, value in pairs if name.startswith(key + "*")]
    if extended:
        try:
            for name, value in decode_params([("", ""), *extended])[1:]:
                if name == key:
                    return unquote(collapse_rfc2231_value(value)).strip()
        except (LookupError, TypeError, ValueError):
            return direct or extended[0][1]
    return direct


@dataclass(frozen=True)
class Section:
    number: str
    html: bool
    encoding: bytes
    charset: str
    size: int


def body_plan(structure, attachments=None, *, name_limit=50):
    """Return preferred body sections and names. Never descend into attached messages."""
    names = []

    def walk(node, number, eligible=True):
        if not isinstance(node, tuple) or not node or number.count(".") > 30:
            raise ValueError("invalid MIME tree")
        multipart = isinstance(node[0], list)
        kind, subtype = (b"MULTIPART" if multipart else node[0].upper()), node[1].upper()
        params = node[2] if len(node) > 2 else None
        # RFC 3501 §7.4.2: the disposition follows subtype-specific fields and MD5.
        if multipart:
            index = 3
        elif kind == b"TEXT":
            index = 9
        elif kind == b"MESSAGE" and subtype == b"RFC822":
            index = 11
        else:
            index = 8
        disp = node[index] if len(node) > index else None
        attached = bool(disp and disp[0].upper() == b"ATTACHMENT")
        name = parameter(disp[1] if disp and len(disp) > 1 else None, "filename")
        name = name or parameter(params, "name")
        if name and len(names) < name_limit:
            decoded = decode_words(name)
            names.append(clean_line(decoded, 256))
            if attachments is not None:
                # Preserve the public name order. Only leaf parts may be fetched.
                leaf = not multipart and kind != b"MESSAGE" and len(node) >= 7
                attachments.append(
                    {
                        "index": len(names),
                        "name": names[-1],
                        "invalid_name": len(decoded) > 256 or bool(re.search(r"[\x00-\x1f\x7f-\x9f]", decoded)),
                        "content_type": (kind + b"/" + subtype).decode("ascii", "replace").lower(),
                        "encoded_bytes": node[6] if leaf and isinstance(node[6], int) else None,
                        "number": (number or "1") if leaf else None,
                        "encoding": node[5] if leaf else None,
                        "charset": parameter(params, "charset") if leaf else "",
                    }
                )
        if attached or name:
            return []
        if multipart:
            root = 0
            if subtype == b"RELATED":
                start = parameter(params, "start").strip("<>")
                if start:
                    for i, child in enumerate(node[0]):
                        if (
                            len(child) > 3
                            and isinstance(child[3], bytes)
                            and decode_bytes(child[3]).strip("<>") == start
                        ):
                            root = i
                            break
            choices = []
            for i, child in enumerate(node[0]):
                allowed = eligible and (subtype not in (b"RELATED", b"SIGNED") or i == root)
                section = f"{number}.{i + 1}" if number else str(i + 1)
                candidates = walk(child, section, allowed)
                if not choices or subtype == b"ALTERNATIVE":
                    choices.extend(candidates)
            return sorted(choices, key=lambda item: item.html)
        if not eligible or kind != b"TEXT" or subtype not in (b"PLAIN", b"HTML"):
            return []
        if not isinstance(node[6], int) or node[6] < 0:
            raise ValueError("invalid text size")
        return [
            Section(
                number or "1", subtype == b"HTML", node[5].upper(), parameter(params, "charset"), node[6]
            )
        ]

    candidates = walk(structure, "")
    # Some newsletters have a blank text/plain alternative. Keep HTML as a fallback.
    plain = next((part for part in candidates if not part.html and part.size), None)
    html = next((part for part in candidates if part.html and part.size), None)
    return [part for part in (plain, html) if part] or candidates[:1], names


class VisibleText(HTMLParser):
    """Collect text only. Never render markup, follow links or request external assets."""

    BLOCKS = frozenset(
        [
            "br",
            "p",
            "div",
            "li",
            "tr",
            "td",
            "th",
            "hr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "blockquote",
            "pre",
            "section",
            "article",
        ]
    )
    VOID = frozenset(
        [
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        ]
    )
    HIDDEN = frozenset(["script", "style", "head", "template", "iframe", "noscript", "svg"])

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = []
        self.quote_tag = None
        self.quote_depth = 0
        self.blocks = [(False, self.parts)]

    def _switch_block(self, quoted):
        self.parts = []
        self.blocks.append((quoted, self.parts))

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.append(tag)
            return
        attrs = dict(attrs)
        style = re.sub(r"\s+", "", (attrs.get("style") or "").lower())
        if (
            tag in self.HIDDEN
            or "hidden" in attrs
            or (attrs.get("aria-hidden") or "").lower() == "true"
            or "display:none" in style
            or "visibility:hidden" in style
        ):
            if tag not in self.VOID:
                self.hidden.append(tag)
            return
        classes = (attrs.get("class") or "").lower().split()
        if tag == self.quote_tag:
            self.quote_depth += 1
        elif not self.quote_tag and (
            tag == "blockquote"
            or (tag in ("div", "section") and {"gmail_quote", "yahoo_quoted"} & set(classes))
        ):
            self.quote_tag = tag
            self.quote_depth = 1
            self._switch_block(True)
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
            return
        if tag == self.quote_tag:
            self.quote_depth -= 1
            if not self.quote_depth:
                self.quote_tag = None
                self._switch_block(False)
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def body_text(section, raw, *, quoted_lines=None):
    partial = len(raw) < section.size
    if section.encoding == b"BASE64":
        encoded = b"".join(raw.split())
        if len(encoded) % 4 == 1:
            encoded = encoded[:-1]
        raw = base64.b64decode(encoded + b"===")
    elif section.encoding == b"QUOTED-PRINTABLE":
        raw = quopri.decodestring(raw)
    elif section.encoding not in (b"7BIT", b"8BIT", b"BINARY"):
        raise ValueError("unsupported transfer encoding")
    text = decode_bytes(raw, section.charset, partial)
    if section.html:
        parser = VisibleText()
        parser.feed(text)
        # On a capped fetch the final tag or comment may still be open.
        # HTMLParser.close() can flush that unfinished markup as visible text.
        if not partial:
            parser.close()
        blocks = parser.blocks
    else:
        blocks = [(False, [text])]
    # Keep all visible text for read/search. Only summaries need the line
    # numbers of HTML quotations, which would otherwise lose their context.
    lines = []
    for quoted, parts in blocks:
        start = len(lines)
        lines.extend(line.strip() for line in "".join(parts).replace("\x00", "").splitlines() if line.strip())
        if quoted and quoted_lines is not None:
            quoted_lines.update(range(start, len(lines)))
    return "\n".join(lines)
