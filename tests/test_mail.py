"""Run with .venv/Scripts/python.exe -m unittest discover -s tests"""

import asyncio
import imaplib
import json
import runpy
import socket
import sys
import threading
import unittest
import uuid
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import mail_server
import netease as mail


def make_message(subject):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = "张三 <test@example.org>"
    msg["Date"] = "Wed, 02 Sep 2026 09:00:00 +0800"
    msg.set_content("项目交付\n明天确认")
    msg.add_alternative("<p>备用版本</p>", subtype="html")
    msg.add_attachment(b"private attachment", maintype="application", subtype="pdf", filename="合同.pdf")
    return msg.as_bytes(policy=policy.SMTP)


class Server(imaplib.IMAP4):
    """Exercise the real imaplib parser against a private, in-memory peer."""

    def open(self, host, port, timeout):
        self.sock, peer = socket.socketpair()
        self.sock.settimeout(3)
        self.file = self.sock.makefile("rb")
        self.commands = []
        threading.Thread(target=self.serve, args=(peer,), daemon=True).start()

    def serve(self, peer):
        with peer, peer.makefile("rb") as stream:
            peer.sendall(b"* OK local fake\r\n")
            for line in stream:
                tag, cmd = line.rstrip().split(b" ", 1)
                self.commands.append(cmd)
                if cmd == b"CAPABILITY":
                    peer.sendall(b"* CAPABILITY IMAP4rev1 ID\r\n")
                elif cmd.startswith(b"LOGIN "):
                    pass
                elif cmd.startswith(b"ID "):
                    peer.sendall(b"* ID NIL\r\n")
                elif cmd == b"EXAMINE INBOX":
                    peer.sendall(b"* 3 EXISTS\r\n* OK [UIDVALIDITY 123] valid\r\n")
                elif cmd.startswith(b"UID SEARCH "):
                    peer.sendall(b"* SEARCH 1 7 9\r\n")
                elif cmd.startswith(b"UID FETCH ") and b"BODY.PEEK[" in cmd:
                    for uid in reversed(cmd.split()[2].split(b",")):
                        raw = make_message("周报" if uid == b"7" else "合同确认")
                        size = str(len(raw)).encode()
                        if b"HEADER.FIELDS" in cmd:
                            raw = raw.partition(b"\r\n\r\n")[0] + b"\r\n\r\n"
                        data = b"* 1 FETCH (FLAGS () RFC822.SIZE " + size + b" BODY[] {"
                        peer.sendall(
                            data + str(len(raw)).encode() + b"}\r\n" + raw + b" UID " + uid + b")\r\n"
                        )
                elif cmd == b"LOGOUT":
                    peer.sendall(b"* BYE done\r\n")
                    return
                else:
                    peer.sendall(tag + b" BAD forbidden command\r\n")
                    continue
                peer.sendall(tag + b" OK done\r\n")


class Tests(unittest.TestCase):
    def setUp(self):
        self.servers = []

        def connect(host, port, ssl_context, timeout):
            self.assertEqual((host, port), ("imap.163.com", 993))
            self.assertTrue(ssl_context.check_hostname)
            self.assertEqual(ssl_context.verify_mode, mail.ssl.CERT_REQUIRED)
            client = Server()
            self.servers.append(client)
            return client

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.enterContext(patch.object(mail, "credentials", return_value=("demo@163.com", "dummy-code")))

    def test_search_and_read(self):
        self.assertEqual(mail_server.check_inbox()["inbox_count"], 3)
        params = {
            "unread": True,
            "since": "2026-09-01",
            "before": "2026-09-03",
            "sender": "张三",
            "subject": "合同",
            "limit": 1,
        }
        page = mail_server.search_mail(**params)
        self.assertTrue(page["ok"], page)
        row = page["messages"][0]
        self.assertEqual(row["subject"], "合同确认")
        self.assertTrue(row["ref"].endswith("-9"))
        self.assertTrue(row["unread"])
        self.assertNotIn("body", row)
        second = mail_server.search_mail(**params, cursor=page["next_cursor"])
        self.assertTrue(second["messages"][0]["ref"].endswith("-1"))
        self.assertIsNone(second["next_cursor"])
        self.assertIn(
            b"UID SEARCH UNSEEN SINCE 01-Sep-2026 BEFORE 03-Sep-2026", self.servers[1].commands
        )
        first = mail_server.read_mail(row["ref"], max_chars=4)
        self.assertEqual(first["body"], "项目交付")
        self.assertEqual(first["attachment_names"], ["合同.pdf"])
        self.assertFalse(first["partial_message"])
        rest = mail_server.read_mail(row["ref"], offset=first["next_offset"])
        self.assertEqual(rest["body"], "\n明天确认")
        self.assertIsNone(rest["next_offset"])
        for client in self.servers:
            self.assertTrue(client.commands[2].startswith(b"ID "))
            self.assertEqual(client.commands[3], b"EXAMINE INBOX")
            self.assertEqual(client.commands[-1], b"LOGOUT")
            for cmd in client.commands:
                if b"FETCH" in cmd:
                    self.assertIn(b"BODY.PEEK[", cmd)

    def test_inputs(self):
        for value in ("x@163.com.evil", "x@163.com\r\n", "x@evil.com", "a@b@163.com"):
            with self.assertRaises(mail.MailError):
                mail.host_for(value)
        for args in ({"limit": 0}, {"since": "2026-02-29"}, {"before": "2026-01-01\r\nSTORE"}):
            self.assertFalse(mail_server.search_mail(**args)["ok"])
        self.assertFalse(self.servers)
        ref = mail.search(limit=1)["messages"][0]["ref"]
        for bad in (ref + "\r\nSTORE 1", "bad", "deadbeefdeadbeef-5"):
            self.assertFalse(mail_server.read_mail(bad)["ok"])
            self.assertFalse(any(b"FETCH" in cmd for cmd in self.servers[-1].commands))

    def test_html_and_gbk(self):
        raw = b"Content-Type: text/html; charset=gbk\r\n\r\n" + (
            "<head>hidden</head><style>foo</style><p>中文 &amp; 测试</p><script>bad</script>"
            '<img src="https://example.org/track">'
        ).encode("gbk")
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(mail.body_text(msg), "中文 & 测试")

    def test_redaction(self):
        with patch.object(Server, "login", side_effect=imaplib.IMAP4.error("dummy-code")):
            res = mail_server.check_inbox()
            self.assertFalse(res["ok"])
            self.assertNotIn("dummy-code", str(res))

    def test_scan_boundary(self):
        with patch.object(
            Server, "uid", return_value=("OK", [b" ".join(str(x).encode() for x in range(1, 203))])
        ):
            result = mail.search(subject="不存在")
            self.assertEqual(result["scanned"], 200)
            self.assertTrue(result["next_cursor"].endswith("-3"))
            self.assertEqual(mail.search(cursor=result["next_cursor"])["scanned"], 2)


class LocalTests(unittest.TestCase):
    def test_setup_roundtrip(self):
        setup = runpy.run_path(str(SCRIPTS / "setup_mail.pyw"))
        target = "netease-mail/test-" + uuid.uuid4().hex
        with (
            patch.object(mail, "TARGET", target),
            patch.object(mail, "check", return_value={"inbox_count": 7}),
        ):
            reply = setup["verify"]("example@163.com", "dummy-local-test")
            try:
                self.assertIn("7", reply)
                self.assertEqual(mail.credentials(), ("example@163.com", "dummy-local-test"))
            finally:
                mail.win32cred.CredDelete(target, mail.win32cred.CRED_TYPE_GENERIC)
            with self.assertRaises(mail.MailError):
                mail.credentials()

    def test_stdio_mcp(self):
        async def exercise():
            params = StdioServerParameters(
                command=sys.executable, args=[str(SCRIPTS / "mail_server.py")]
            )
            async with (
                stdio_client(params) as (reader, writer),
                ClientSession(reader, writer) as session,
            ):
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual(
                    {t.name for t in tools}, {"check_inbox", "read_mail", "search_mail"}
                )
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                result = await session.call_tool("search_mail", {"limit": 0})
                self.assertFalse(result.isError)
                self.assertFalse(json.loads(result.content[0].text)["ok"])

        asyncio.run(exercise())
