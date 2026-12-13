"""MIME edge cases exercise only local data."""

import base64
import quopri
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
from mail_content import Section, body_plan, body_text, decode_words, headers, parameter


class ContentTests(unittest.TestCase):
    def test_encoded_and_mixed_words(self):
        self.assertEqual(decode_words("=?utf-8?Q?ok?= 张三"), "ok 张三")
        header = b"Subject: =?utf-8?B?5Lit5paH?=\r\n\t=?UTF-8?B?5rWL6K+V?=\r\n\r\n"
        self.assertEqual(headers(header)["subject"], "中文测试")

    def test_names_split_across_parameters(self):
        params = (b"filename*1*", b"%AD%E6%96%87.txt", b"FILENAME*0*", b"utf-8''%E4%B8")
        self.assertEqual(parameter(params, "filename"), "中文.txt")
        self.assertEqual(decode_words("=?utf-8?B?5Lit5paH?=.pdf"), "中文.pdf")

    def test_preserve_text_up_to_partial_multibyte_character(self):
        for encoding in ("utf-8", "gbk"):
            for transfer in (b"BASE64", b"8BIT", b"QUOTED-PRINTABLE"):
                raw = "中文测".encode(encoding)
                encode = {
                    b"BASE64": base64.b64encode,
                    b"8BIT": bytes,
                    b"QUOTED-PRINTABLE": quopri.encodestring,
                }[transfer]
                part = Section("1", False, transfer, encoding, len(encode(raw)) + 10)
                self.assertEqual(body_text(part, encode(raw[:-1])), "中文")

    def test_related_uses_declared_root_and_skips_message_attachment(self):
        first = (b"text", b"plain", None, b"<noise>", None, b"7BIT", 4, 1)
        second = (b"text", b"html", None, b"<root>", None, b"8BIT", 100, 2)
        related = ([first, second], b"related", (b"start", b"<root>"))
        attached = (
            b"message",
            b"rfc822",
            None,
            None,
            None,
            b"7BIT",
            500,
            None,
            first,
            12,
            None,
            (b"attachment", (b"filename", b"attached.eml")),
        )
        sections, names = body_plan(([attached, related], b"mixed"))
        self.assertEqual([s.number for s in sections], ["2.2"])
        self.assertEqual(names, ["attached.eml"])

    def test_hidden_html_and_remote_assets(self):
        raw = (
            b"<head><title>hidden</title></head><style>hidden</style>"
            b'<div style="Display: none"><div>hidden</div></div>'
            b'<span aria-hidden="true">hidden</span><div>answer</div>'
            b'<script>alert("hidden")</script><img src="https://example.org/a">'
            b"<p>one &amp; two</p><div hidden>hidden</div>"
        )
        html = Section("1", True, b"8BIT", "utf-8", len(raw))
        self.assertEqual(body_text(html, raw), "answer\none & two")

    def test_unrecognized_encoding_and_malformed_tree(self):
        with self.assertRaises(ValueError):
            body_text(Section("1", False, b"BAD", "", 3), b"bad")
        with self.assertRaises(ValueError):
            body_plan(None)
