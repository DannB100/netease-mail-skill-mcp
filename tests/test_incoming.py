"""Offline coverage for bounded body search and single-part attachment retrieval."""

import asyncio
import base64
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, literal, sample
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import mail_incoming
import mail_server
import netease as mail


def attached(name, raw):
    item = sample()
    encoded = base64.b64encode(raw)
    item.structure = item.structure.replace(b"12582912", str(len(encoded)).encode()).replace(
        literal("合同.pdf".encode()), literal(name.encode())
    )
    item.sections[b"2"] = encoded
    return item


def docx(xml):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    return buf.getvalue()


def pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=240, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 10 100 Td (Mail PDF sample) Tj ET")
    page[NameObject("/Contents")] = content
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class IncomingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="0"))
        self.box = {1: attached("期末通知.txt", "答辩地点：图书馆".encode())}
        self.peers = []

        def connect(*args, **kwargs):
            client = Server(self.box)
            self.peers.append(client)
            return client

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.enterContext(patch.object(mail, "credentials", return_value=("user@126.com", "mock-only")))
        self.ref = mail.search()["messages"][0]["ref"]
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "incoming"
        self.directory.mkdir()
        self.enterContext(patch.object(mail_server, "DOWNLOAD_DIR", self.directory))

    def tearDown(self):
        for client in self.peers:
            self.assertFalse(client.failures)

    def test_body_filters_and_pagination(self):
        self.box.update(
            {
                2: sample("课程", "A Straße\n  明天"),
                3: sample("其他", "STRASSE 明天"),
                4: sample("课程", "strasse 明天"),
            }
        )
        page = mail.search(body="STRASSE 明天", subject="课程", limit=1)
        self.assertEqual(page["messages"][0]["snippet"], "strasse 明天")
        self.assertNotIn("body", page["messages"][0])
        second = mail.search(body="strasse 明天", subject="课程", cursor=page["next_cursor"])
        self.assertEqual(second["messages"][0]["snippet"], "A Straße 明天")
        self.assertEqual(self.peers[-1].requests, [(2, b"1.1")])
        self.assertFalse(mail_server.search_mail(body="abc", cursor=page["next_cursor"])["ok"])
        self.assertFalse(mail_server.search_mail(body="  ")["ok"])
        self.assertFalse(mail_server.search_mail(body="a" * 257)["ok"])

    def test_body_sparse_continuation_and_html_fallback(self):
        self.box = {uid: sample(body="不会命中") for uid in range(2, 22)}
        self.box[1] = sample(body="", html="<style>hidden</style><p>论文提交</p>")
        page = mail.search(body="论文")
        self.assertEqual(page["body_scanned"], 20)
        self.assertEqual(page["messages"], [])
        self.assertTrue(page["next_cursor"])
        self.assertEqual(
            mail.search(body="论文", cursor=page["next_cursor"])["messages"][0]["snippet"], "论文提交"
        )
        self.assertTrue(all(part != b"2" for client in self.peers for _, part in client.requests))

    def test_body_reports_partial_and_missing(self):
        self.box[1] = sample(body="a" * 450000 + "final-only")
        self.box[2] = sample()
        self.box[2].structure = b"NIL"
        result = mail.search(body="final-only")
        self.assertEqual(result["messages"], [])
        self.assertEqual(result["partial_bodies"], 1)
        self.assertEqual(result["missing"], 1)

    def test_metadata_only_then_explicit_read(self):
        msg = mail.read(self.ref)
        self.assertEqual(msg["attachments"][0]["index"], 1)
        self.assertEqual(msg["attachments"][0]["name"], "期末通知.txt")
        self.assertNotIn((1, b"2"), self.peers[-1].requests)
        first = mail_server.read_attachment(self.ref, 1, max_chars=4)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["text"], "答辩地点")
        self.assertEqual(self.peers[-1].requests, [(1, b"2")])
        self.assertEqual(
            mail.read_attachment(self.ref, 1, offset=first["next_offset"])["text"], "：图书馆"
        )
        self.assertFalse(list(self.directory.iterdir()))

    def test_download_never_overwrites_or_uses_mail_paths(self):
        old = self.directory / "期末通知.txt"
        old.write_bytes(b"original")
        paths = []
        for _ in range(2):
            result = mail_server.download_attachment(self.ref, 1)
            self.assertTrue(result["ok"], result)
            saved = Path(result["saved_as"])
            self.assertEqual(saved.read_text(encoding="utf8"), "答辩地点：图书馆")
            self.assertTrue(saved.parent.samefile(self.directory))
            self.assertIn(b"ZoneId=3", Path(str(saved) + ":Zone.Identifier").read_bytes())
            paths.append(saved)
        self.assertNotEqual(*paths)
        self.assertEqual(old.read_bytes(), b"original")
        for name in ("../out.txt", "a.exe", "x\u202e.txt", "bad:file.txt"):
            self.box[1] = attached(name, b"data")
            self.assertFalse(mail_server.download_attachment(self.ref, 1)["ok"])
            self.assertEqual(self.peers[-1].requests, [])

    def test_read_only_and_failed_save(self):
        with patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="1"):
            self.assertFalse(mail_server.download_attachment(self.ref, 1)["ok"])
            self.assertTrue(mail_server.read_attachment(self.ref, 1)["ok"])
        with patch.object(mail_incoming.os, "rename", side_effect=FileExistsError):
            self.assertFalse(mail_server.download_attachment(self.ref, 1)["ok"])
        self.assertFalse(list(self.directory.iterdir()))
        with (
            patch.object(mail_server, "ATTACHMENT_DIR", self.directory),
            self.assertRaises(mail.MailError),
        ):
            mail_server.enable_incoming(self.directory)

    def test_nested_directories_in_both_orders(self):
        child = self.directory / "child"
        child.mkdir()
        for a, b in [(self.directory, child), (child, self.directory), (child, child.resolve())]:
            with self.assertRaises(mail.MailError):
                mail_server.separate_directory(a, b)
        sibling = self.directory.parent / "outbox"
        sibling.mkdir()
        self.assertTrue(mail_server.separate_directory(sibling, self.directory).samefile(sibling))

    def test_ref_index_and_integrity(self):
        for index in (0, 2, 51):
            self.assertFalse(mail_server.read_attachment(self.ref, index)["ok"])
        self.assertFalse(mail_server.read_attachment(self.ref, 1, folder="已发送")["ok"])
        self.box[1].sections[b"2"] = b"!"
        self.assertFalse(mail_server.download_attachment(self.ref, 1)["ok"])
        self.box[1] = attached("x.txt", b"bad")
        self.box[1].sections[b"2"] = b"$$$$"
        self.assertFalse(mail_server.download_attachment(self.ref, 1)["ok"])
        self.box[1] = attached("x.txt", b"bad")
        with patch.object(mail_incoming, "MAX_WIRE", 2):
            self.assertFalse(mail_server.read_attachment(self.ref, 1)["ok"])
            self.assertEqual(self.peers[-1].requests, [])
        self.assertFalse(list(self.directory.iterdir()))

    def test_document_workers(self):
        self.box[1] = attached(
            "作业.docx",
            docx(
                '<w:document xmlns:w="urn:test"><w:p><w:t>上海</w:t><w:t>海事</w:t></w:p></w:document>'
            ),
        )
        self.assertEqual(mail.read_attachment(self.ref, 1)["text"], "上海海事")
        self.box[1] = attached("preview.pdf", pdf())
        self.assertIn("Mail PDF sample", mail.read_attachment(self.ref, 1)["text"])
        self.box[1] = attached("bad.docx", docx("<!DOCTYPE doc><doc/>"))
        self.assertFalse(mail_server.read_attachment(self.ref, 1)["ok"])
        self.box[1] = attached("bad.pdf", b"%PDF-malformed")
        self.assertFalse(mail_server.read_attachment(self.ref, 1)["ok"])

    def test_mcp_opt_in(self):
        async def exercise():
            args = [
                str(SCRIPTS / "mail_server.py"),
                "--enable-attachments",
                "--download-dir",
                str(self.directory),
            ]
            params = StdioServerParameters(command=sys.executable, args=args)
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                tools = {t.name: t for t in (await session.list_tools()).tools}
                self.assertTrue(tools["read_attachment"].annotations.readOnlyHint)
                self.assertFalse(tools["download_attachment"].annotations.readOnlyHint)
                self.assertNotIn("directory", tools["download_attachment"].inputSchema["properties"])
                self.assertNotIn("send_mail", tools)
                result = await session.call_tool("read_attachment", {"ref": "bad", "index": 1})
                self.assertFalse(json.loads(result.content[0].text)["ok"])

        asyncio.run(exercise())
