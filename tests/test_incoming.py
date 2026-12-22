"""Offline coverage for bounded body search and single-part attachment retrieval."""

import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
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
import attachment_manager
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

    def test_inventory_metadata_only_and_missing(self):
        self.box[2] = attached("../unsafe.txt", b"data")
        self.box[3] = sample()
        self.box[3].structure = b"NIL"
        page = attachment_manager.scan("", "", False, "")
        self.assertEqual((page["count"], page["missing"]), (3, 1))
        invalid, valid = page["rows"]
        self.assertNotIn("selection", invalid)
        self.assertIn("error", invalid)
        self.assertEqual(valid["name"], "期末通知.txt")
        self.assertEqual(valid["subject"], "合同确认")
        self.assertEqual(valid["subdirectory"], f"mail-{self.ref}")
        self.assertTrue(all(not p.requests for p in self.peers))
        self.assertFalse(list(self.directory.iterdir()))

    def test_batch_preflight(self):
        self.box[2] = attached("通知.txt", b"data")
        refs = [m["ref"] for m in mail.search()["messages"]]
        choices = [a["selection"] for a in mail.list_attachments(refs)["attachments"]]
        with patch.object(mail, "credentials", side_effect=AssertionError) as credentials:
            for bad in ([], [self.ref, self.ref], ["x"] * 11, ["../x"]):
                self.assertFalse(mail_server.list_attachments(bad)["ok"])
                self.assertFalse(mail_server.download_attachments(bad)["ok"])
            self.assertFalse(mail_server.download_attachments(choices * 2)["ok"])
            with patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="1"):
                self.assertFalse(mail_server.download_attachments(choices)["ok"])
            credentials.assert_not_called()
        with patch.object(mail_incoming, "MAX_BATCH_WIRE", 8):
            self.assertIn("25 MiB", mail_server.download_attachments(choices)["error"])
        self.assertFalse(mail_server.download_attachments(choices, folder="已发送")["ok"])
        with patch.object(mail, "credentials", return_value=("other@126.com", "mock-only")):
            self.assertFalse(mail_server.download_attachments(choices)["ok"])
        self.box[1] = attached("改名.txt", "答辩地点：图书馆".encode())
        self.assertIn("变化", mail_server.download_attachments(choices)["error"])
        self.assertTrue(all(not p.requests for p in self.peers))
        self.assertFalse(list(self.directory.iterdir()))

    def test_batch_partial_retry_and_same_name(self):
        self.box[2] = attached("期末通知.txt", b"data")
        rows = attachment_manager.scan("", "", False, "")["rows"]
        choices = [r["selection"] for r in rows]
        original = self.box[1].sections[b"2"]
        self.box[1].sections[b"2"] += b"x"
        result = mail_server.download_attachments(choices)
        self.assertFalse(result["ok"])
        self.assertEqual((result["saved"], result["failed"]), (1, 1))
        success, failed = result["results"]
        self.assertIn("大小变化", failed["error"])
        self.assertEqual(self.peers[-1].requests, [(2, b"2"), (1, b"2")])
        self.box[1].sections[b"2"] = original
        retry = mail_server.download_attachments([failed["selection"]])
        self.assertTrue(retry["ok"], retry)
        self.assertEqual(self.peers[-1].requests, [(1, b"2")])
        for row in (success, retry["results"][0]):
            path = Path(row["saved_as"])
            # Windows runners can use an 8.3 alias for the temporary directory.
            self.assertTrue(path.parent.samefile(self.directory / f"mail-{row['ref']}"))
            self.assertNotEqual(path.name, row["name"])
            self.assertIn(b"ZoneId=3", Path(str(path) + ":Zone.Identifier").read_bytes())
        self.assertEqual(len(list(self.directory.rglob("*.txt"))), 2)
        self.assertFalse(list(self.directory.rglob("*.part")))

    def test_batch_same_mail_and_blocked_directory(self):
        message = self.box[1]
        before, after = message.structure.split(b' "mixed"', 1)
        extra = before[before.index(b'("application"'):]
        message.structure = before + extra + b' "mixed"' + after
        message.sections[b"3"] = message.sections[b"2"]
        rows = mail.list_attachments([self.ref])["attachments"]
        self.assertEqual([row["index"] for row in rows], [1, 2])
        choices = [row["selection"] for row in rows]
        blocked = self.directory / rows[0]["subdirectory"]
        blocked.write_bytes(b"existing")
        self.assertEqual(mail_server.download_attachments(choices)["failed"], 2)
        self.assertEqual(blocked.read_bytes(), b"existing")
        blocked.unlink()
        self.assertEqual(mail_server.download_attachments(choices)["saved"], 2)
        self.assertEqual(len(list(blocked.glob("*.txt"))), 2)

    def test_organizer_preview_and_results(self):
        # Match the standalone launcher's process lifetime. Otherwise unrelated
        # workers in later tests can collect Tk objects on a non-owner thread.
        subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "unittest",
             "test_incoming.IncomingTests.exercise_organizer"],
            cwd=Path(__file__).resolve().parent,
            check=True,
            timeout=30,
        )

    def exercise_organizer(self):
        root = attachment_manager.tk.Tk()
        root.withdraw()
        ui = attachment_manager.Organizer(root)
        self.addCleanup(root.destroy)
        self.addCleanup(ui.pool.shutdown)

        def finish():
            deadline = time.monotonic() + 10
            while ui.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.02)
            self.assertFalse(ui.busy)

        self.assertEqual(len(self.peers), 1)  # Only the search in setUp.
        ui.load()
        finish()
        key = next(iter(ui.rows))
        ui.toggle(key)
        self.assertEqual(len(ui.chosen()), 1)
        with (
            patch.object(attachment_manager.filedialog, "askdirectory", return_value=str(self.directory)),
            patch.object(ui, "report") as dialog,
        ):
            ui.choose()
            self.assertIn(f"mail-{self.ref}", dialog.call_args.args[1])
            self.assertFalse(list(self.directory.iterdir()))
            self.assertTrue(all(not p.requests for p in self.peers))
            dialog.call_args.args[2]()
            finish()
            self.assertEqual(len(ui.chosen()), 0)
            self.assertTrue(Path(ui.rows[key]["saved_as"]).is_file())
            ui.toggle(key)
            self.assertEqual(len(ui.chosen()), 0)

    def test_generated_readonly_stdio_config(self):
        cmd = [sys.executable, "-X", "utf8", str(SCRIPTS / "mail_server.py"), "--print-config"]
        config = json.loads(subprocess.check_output([*cmd, "mcpServers", "--enable-attachments"]))
        entry = config["mcpServers"]["netease-mail"]
        self.assertEqual(entry["env"], {"NETEASE_MAIL_READ_ONLY": "1"})
        self.assertEqual(mail_server.client_config("servers")["servers"]["netease-mail"]["type"], "stdio")
        invalid = subprocess.run([*cmd, "servers", "--enable-send"], capture_output=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(invalid.stdout, b"")

        async def exercise():
            async with stdio_client(StdioServerParameters(**entry)) as streams, ClientSession(*streams) as session:
                await session.initialize()
                names = {t.name for t in (await session.list_tools()).tools}
                self.assertIn("list_attachments", names)
                self.assertIn("search_attachments", names)
                denied = await session.call_tool("search_attachments", {"account": "demo@126.com"})
                error = json.loads(denied.content[0].text)
                self.assertFalse(error["ok"])
                self.assertIn("--enable-multi-account", error["error"])
                self.assertFalse({"download_attachments", "save_draft", "send_mail", "search_accounts"} & names)

        asyncio.run(exercise())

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
                self.assertTrue(tools["list_attachments"].annotations.readOnlyHint)
                batch = tools["download_attachments"]
                self.assertFalse(batch.annotations.readOnlyHint)
                self.assertFalse(batch.annotations.idempotentHint)
                self.assertEqual(set(batch.inputSchema["properties"]), {"selections", "folder"})
                self.assertFalse(tools["download_attachment"].annotations.readOnlyHint)
                self.assertNotIn("directory", tools["download_attachment"].inputSchema["properties"])
                self.assertNotIn("send_mail", tools)
                result = await session.call_tool("read_attachment", {"ref": "bad", "index": 1})
                self.assertFalse(json.loads(result.content[0].text)["ok"])

        asyncio.run(exercise())
