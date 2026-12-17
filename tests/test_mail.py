"""Run with .venv/Scripts/python.exe -m unittest discover -s tests"""

import asyncio
import imaplib
import json
import runpy
import subprocess
import sys
import unittest
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fake_imap import SENT, Server, sample, sample_box
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
OFFLINE = Path(__file__).with_name("offline.py").resolve()
sys.path.insert(0, str(SCRIPTS))
import mail_server
import netease as mail
from mail_content import Section, body_text, headers


class Tests(unittest.TestCase):
    def setUp(self):
        self.servers = []
        self.box = sample_box()
        self.epoch = 123
        self.host = "imap.163.com"

        def connect(host, port, ssl_context, timeout):
            self.assertEqual((host, port), (self.host, 993))
            self.assertTrue(ssl_context.check_hostname)
            self.assertEqual(ssl_context.verify_mode, mail.ssl.CERT_REQUIRED)
            client = Server(self.box, self.epoch)
            self.servers.append(client)
            return client

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.enterContext(patch.object(mail, "credentials", return_value=("demo@163.com", "dummy-code")))

    def tearDown(self):
        for client in self.servers:
            self.assertEqual(client.failures, [])

    def test_delivery_check_no_smtp_no_body_single_login(self):
        for bad in ("", "a@example.org", "<a@example.org>\r\n", "<id@a> <id@b>"):
            self.assertFalse(mail_server.delivery_check(bad)["ok"])
        for limit in (True, -1, 101):
            self.assertFalse(mail_server.delivery_check("<test@example.org>", limit)["ok"])
        self.assertEqual(self.servers, [])
        self.box[9].header = b"Message-ID: <test@example.org>\r\n" + self.box[9].header
        self.box[
            7
        ].header = b"In-Reply-To: <test@example.org>\r\nContent-Type: multipart/report; report-type=delivery-status\r\n\r\n"
        self.box[1].header = b"References: <test@example.org.uk>\r\n\r\n"
        with patch.object(mail.mail_sender.smtplib, "SMTP_SSL") as smtp:
            result = mail_server.delivery_check("<test@example.org>")
            smtp.assert_not_called()
        self.assertEqual(len(self.servers), 1)
        self.assertTrue(result["ok"], result)
        sent, inbox, junk = result["folders"]
        self.assertEqual([m["kind"] for m in sent["matches"]], ["sent_copy"])
        self.assertEqual([m["kind"] for m in inbox["matches"]], ["possible_dsn"])
        self.assertNotEqual(
            sent["matches"][0]["ref"].split("-")[0], inbox["matches"][0]["ref"].split("-")[0]
        )
        self.assertFalse(junk["ok"])
        self.assertEqual(self.servers[0].requests, [])
        for cmd in self.servers[0].commands:
            if b"FETCH" in cmd:
                self.assertIn(b"BODY.PEEK[HEADER.FIELDS", cmd)
                self.assertNotIn(b"SUBJECT", cmd)
            self.assertFalse(cmd.startswith((b"SELECT ", b"UID STORE", b"APPEND ")))

    def test_school_mailbox_read_only(self):
        personal = mail.search(limit=1)["messages"][0]["ref"]
        self.host = "imaphz.qiye.163.com"
        self.assertEqual(mail.host_for("demo@STU.SHMTU.EDU.CN"), self.host)
        with patch.object(mail, "credentials", return_value=("demo@stu.shmtu.edu.cn", "mock-only")):
            self.assertEqual(mail_server.check_inbox()["inbox_count"], 3)
            self.assertTrue(self.servers[-1].commands[1].startswith(b"LOGIN demo@stu.shmtu.edu.cn "))
            self.assertFalse(mail_server.read_mail(personal)["ok"])
            rows = mail_server.search_mail(unread=True, subject="合同")["messages"]
            self.assertEqual(len(rows), 2)
            result = mail_server.read_many([row["ref"] for row in rows])
            self.assertEqual(result["failed"], 0)
            self.assertEqual(result["messages"][0]["body"], "项目交付\n明天确认")
        for client in self.servers[1:]:
            self.assertIn(b"EXAMINE INBOX", client.commands)
            self.assertFalse(any(cmd.startswith(b"SELECT ") for cmd in client.commands))

    def test_school_login_error_does_not_store_or_echo_code(self):
        self.host = "imaphz.qiye.163.com"
        setup = runpy.run_path(str(SCRIPTS / "setup_mail.pyw"))
        with (
            patch.object(Server, "login", side_effect=imaplib.IMAP4.error("mock-only")),
            patch.object(mail.win32cred, "CredWrite") as write,
        ):
            error = setup["verify"]("demo@stu.shmtu.edu.cn", "mock-only")
            self.assertIn("客户端设置", error)
            self.assertNotIn("mock-only", error)
            write.assert_not_called()
            self.assertEqual(len(self.servers), 1)

    def test_only_exact_school_domain_is_accepted(self):
        for domain in (
            "shmtu.edu.cn",
            "stu.shmtu.edu.cn.example.org",
            "extra.stu.shmtu.edu.cn",
            "imaphz.qiye.163.com",
            "stu.shmtu.edu.cn:993",
        ):
            result = mail.run(mail.check, account=("demo@" + domain, "mock-only"))
            self.assertFalse(result["ok"])
        self.assertFalse(self.servers)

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
        self.assertEqual(row["received_at"], "2026-09-02T12:00:00+08:00")
        self.assertIn("01 Sep 2026", row["date"])
        self.assertTrue(row["flagged"])
        self.assertTrue(row["ref"].endswith("-9"))
        self.assertTrue(row["unread"])
        self.assertNotIn("body", row)
        second = mail_server.search_mail(**params, cursor=page["next_cursor"])
        self.assertTrue(second["messages"][0]["ref"].endswith("-1"))
        self.assertIsNone(second["next_cursor"])
        self.assertIn(
            b"UID SEARCH UNSEEN SINCE 01-Sep-2026 BEFORE 03-Sep-2026 1:3", self.servers[1].commands
        )
        first = mail_server.read_mail(row["ref"], max_chars=4)
        self.assertEqual(first["body"], "项目交付")
        self.assertEqual(first["attachment_names"], ["合同.pdf"])
        self.assertFalse(first["partial_message"])
        rest = mail_server.read_mail(row["ref"], offset=first["next_offset"])
        self.assertEqual(rest["body"], "\n明天确认")
        self.assertIsNone(rest["next_offset"])
        for client in self.servers:
            # Some imaplib versions refresh CAPABILITY after authentication.
            commands = [cmd for cmd in client.commands if cmd != b"CAPABILITY"]
            self.assertTrue(commands[0].startswith(b"LOGIN "))
            self.assertTrue(commands[1].startswith(b"ID "))
            self.assertEqual(commands[2], b"EXAMINE INBOX")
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
            start = len(self.servers)
            self.assertFalse(mail_server.read_mail(bad)["ok"])
            for client in self.servers[start:]:
                self.assertFalse(any(b"FETCH" in cmd for cmd in client.commands))

    def test_rejects_invalid_requests_before_login(self):
        for folder in ("", "\0", "INBOX\r\nSTORE 1", "a" * 513):
            self.assertFalse(mail_server.search_mail(folder=folder)["ok"])
        self.assertEqual(mail.mailbox_name('a"b\\c'), '"a\\"b\\\\c"')
        stub = "0123456789abcdef-1"
        for refs in ([], ["x"], [stub, stub], [stub] * 11, ["0123456789abcdef-4294967296"]):
            self.assertFalse(mail_server.read_many(refs)["ok"])
        self.assertFalse(mail_server.read_many([stub], 3001)["ok"])
        self.assertFalse(mail_server.read_mail(stub, -1)["ok"])
        self.assertEqual(self.servers, [])

    def test_folder_names_and_scope(self):
        listed = mail_server.list_folders()
        self.assertEqual(
            listed["folders"], [{"name": "INBOX", "roles": []}, {"name": "已发送", "roles": ["sent"]}]
        )
        sent = mail.search(folder="已发送", limit=1)
        self.assertIn(b'EXAMINE "' + SENT + b'"', self.servers[-1].commands)
        ref = sent["messages"][0]["ref"]
        self.assertFalse(mail_server.read_mail(ref)["ok"])
        self.assertFalse(mail_server.search_mail(cursor=sent["next_cursor"])["ok"])
        self.assertTrue(mail_server.read_mail(ref, folder="已发送")["ok"])
        self.epoch += 1
        self.assertFalse(mail_server.read_mail(ref, folder="已发送")["ok"])
        self.assertFalse(any(b"FETCH" in cmd for cmd in self.servers[-1].commands))

    def test_actual_unread_flagged_and_date_filters(self):
        self.box[1].flags = b"\\Seen \\Flagged"
        self.box[7].received = date(2026, 9, 3)
        result = mail.search(unread=True, since="2026-09-02", before="2026-09-03")
        self.assertEqual(len(result["messages"]), 1)
        self.assertTrue(result["messages"][0]["ref"].endswith("-9"))
        self.assertEqual([row["unread"] for row in mail.search(flagged=True)["messages"]], [True, False])
        self.assertEqual(mail.search(before="2026-09-02")["messages"], [])
        self.box.clear()
        self.assertEqual(mail.search()["scanned"], 0)
        self.assertFalse(any(b"UID" in cmd for cmd in self.servers[-1].commands))

    def test_recipient_search_only_fetches_requested_fields(self):
        self.assertNotIn("to", mail.search()["messages"][0])
        result = mail.search(recipient="李四", subject="合同")
        self.assertEqual(len(result["messages"]), 2)
        self.assertIn("li@example.org", result["messages"][0]["cc"])
        self.assertEqual(mail.search(recipient="missing")["messages"], [])
        sent = mail_server.search_mail(folder="已发送", recipient="ALEX@EXAMPLE.ORG")
        ref = sent["messages"][0]["ref"]
        self.assertIn("alex@example.org", mail.read(ref, folder="已发送")["to"])

    def test_bad_encoded_word_does_not_hide_messages(self):
        self.box[9].header = b"Subject: =?utf-8?B?XXXXX?=\r\nFrom: display@example.org\r\n\r\n"
        found = mail.search(sender="display@")
        self.assertEqual(found["missing"], 0)
        self.assertEqual(found["messages"][0]["subject"], "=?utf-8?B?XXXXX?=")

    def test_denied_fetch_is_not_retried_per_message(self):
        refs = [m["ref"] for m in mail.search()["messages"]]
        with patch.object(Server, "uid", return_value=("NO", [b"private contents"])) as fetch:
            result = mail_server.read_many(refs)
            self.assertFalse(result["ok"])
            self.assertNotIn("private contents", str(result))
            self.assertEqual(fetch.call_count, 1)

    def test_server_bounded_search_and_concurrent_changes(self):
        # Highly sparse UIDs must not translate to millions of empty UID windows.
        self.box = dict.fromkeys(range(1, 2_000_001, 10), sample())
        first = mail.search(limit=3)
        self.assertEqual(self.servers[-1].search_counts, [200])
        self.assertEqual(first["scanned"], 3)
        self.box[2_001_001] = sample("新到达")
        del self.box[1_999_981], self.box[1_999_961]
        second = mail.search(limit=3, cursor=first["next_cursor"])
        self.assertEqual(
            [int(m["ref"].split("-")[1]) for m in second["messages"]], [1_999_951, 1_999_941, 1_999_931]
        )
        self.assertLessEqual(sum(self.servers[-1].search_counts), 200)

    def test_sparse_flagged_page_can_continue(self):
        self.box = dict.fromkeys(range(1, 66001), sample())
        self.box[4] = sample(flags=b"\\Flagged")
        first = mail.search(flagged=True)
        self.assertEqual(first["messages"], [])
        self.assertEqual(self.servers[-1].search_counts, [0] * 8)
        self.assertTrue(first["next_cursor"])
        result = mail.search(flagged=True, cursor=first["next_cursor"])
        self.assertTrue(result["messages"][0]["ref"].endswith("-4"))
        self.assertIsNone(result["next_cursor"])

    def test_batch_grouped_reads(self):
        self.box = dict.fromkeys(range(1, 11), sample())
        refs = [m["ref"] for m in mail.search()["messages"]][::-1]
        before = len(self.servers)
        result = mail_server.read_many(refs, max_chars=4)
        self.assertEqual(len(self.servers), before + 1)
        self.assertEqual(result["failed"], 0)
        self.assertEqual([row["ref"] for row in result["messages"]], refs)
        self.assertTrue(
            all(m["body"] == "项目交付" and m["next_offset"] == 4 for m in result["messages"])
        )
        peer = self.servers[-1]
        self.assertEqual(len([cmd for cmd in peer.commands if b"FETCH" in cmd]), 2)
        self.assertEqual(peer.requests, [(uid, b"1.1") for uid in range(10, 0, -1)])
        self.assertLess(peer.text_bytes, 1024)
        self.assertTrue(all(not m["partial_message"] for m in result["messages"]))

    def test_batch_item_failures(self):
        refs = [m["ref"] for m in mail.search()["messages"]]
        del self.box[9]
        self.box[7].structure = b"NIL"
        result = mail_server.read_many(refs)
        self.assertEqual(result["failed"], 2)
        self.assertEqual([m["ok"] for m in result["messages"]], [False, False, True])
        self.assertEqual(result["messages"][-1]["body"], "项目交付\n明天确认")
        self.assertFalse(mail_server.read_mail(refs[0])["ok"])

    def test_single_html_alternative_fallback(self):
        self.box[9] = sample(body="  ", html="<div hidden>隐藏</div><p>请回复</p>")
        ref = mail.search(limit=1)["messages"][0]["ref"]
        self.assertEqual(mail.read(ref)["body"], "请回复")
        self.assertEqual(self.servers[-1].requests, [(9, b"1.1"), (9, b"1.2")])

    def test_attachment_first_and_only(self):
        pdf = b'("APPLICATION" "PDF" ("NAME" "report.pdf") NIL NIL "BASE64" 12582912 NIL ("ATTACHMENT" NIL))'
        self.box[9].structure = b"(" + pdf + b'("TEXT" "PLAIN" NIL NIL NIL "7BIT" 5 1) "mixed")'
        self.box[9].sections = {b"2": b"hello"}
        self.box[
            7
        ].structure = (
            b'("TEXT" "PLAIN" NIL NIL NIL "8BIT" 30 1 NIL ("ATTACHMENT" ("FILENAME" "memo.txt")))'
        )
        self.box[7].sections = {}
        refs = [m["ref"] for m in mail.search(limit=2)["messages"]]
        first, second = mail.read_many(refs)["messages"]
        self.assertEqual(first["attachment_names"], ["report.pdf"])
        self.assertEqual(first["body"], "hello")
        self.assertEqual(second["body_status"], "no_text")
        self.assertEqual(second["attachment_names"], ["memo.txt"])
        self.assertEqual(self.servers[-1].requests, [(9, b"2")])

    def test_real_size_limits_and_single_continuation(self):
        length = 600_000
        self.box[9].structure = b'("text" "plain" NIL NIL NIL "7BIT" 600000 1)'
        self.box[9].sections = {b"1": b"a" * length}
        refs = [row["ref"] for row in mail.search(limit=2)["messages"]]
        first = mail.read_many(refs)["messages"][0]
        self.assertTrue(first["partial_message"])
        self.assertEqual(first["next_offset"], 2000)
        single = mail.read(refs[0], offset=length - 3)
        self.assertEqual(single["body"], "aaa")
        self.assertFalse(single["partial_message"])
        self.assertIsNone(single["next_offset"])

    def test_html_and_gbk(self):
        raw = (
            "<head>hidden</head><style>foo</style><p>中文 &amp; 测试</p><script>bad</script>"
            '<img src="https://example.org/track">'
        ).encode("gbk")
        part = Section("1", True, b"8BIT", "gbk", len(raw))
        self.assertEqual(body_text(part, raw), "中文 & 测试")
        self.assertEqual(headers("Subject: 项目计划\r\n".encode("gbk"))["subject"], "项目计划")

    def test_redaction(self):
        with patch.object(Server, "login", side_effect=imaplib.IMAP4.error("dummy-code")):
            res = mail_server.check_inbox()
            self.assertFalse(res["ok"])
            self.assertNotIn("dummy-code", str(res))

    def test_scan_boundary(self):
        self.box = dict.fromkeys(range(1, 203), sample())
        result = mail.search(subject="不存在")
        self.assertEqual(result["scanned"], 200)
        self.assertTrue(result["next_cursor"])
        self.assertEqual(mail.search(subject="不存在", cursor=result["next_cursor"])["scanned"], 2)
        self.assertFalse(mail_server.search_mail(subject="改变条件", cursor=result["next_cursor"])["ok"])


class LocalTests(unittest.TestCase):
    def test_cli_through_offline_mailbox(self):
        def cli(*args, expected=0):
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(OFFLINE), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            self.assertNotIn("test-only", proc.stdout + proc.stderr)
            return json.loads(proc.stdout)

        self.assertEqual(cli("folders")["folders"][1]["name"], "已发送")
        digest = cli("digest", "--all-accounts", "--priority-first", "--unread", "--limit", "2")
        self.assertEqual(digest["count"], 3)
        self.assertEqual(digest["messages"][-1]["account"], "demo@126.com")
        single = cli("digest", "--account", "demo@126.com")
        self.assertEqual(single["count"], 1)
        self.assertEqual(single["messages"][0]["subject"], "课程安排")
        combined = cli("search", "--all-accounts", "--limit", "1")
        newest, older = combined["messages"]
        self.assertEqual(newest["account"], "demo@126.com")
        self.assertIn("周五", cli("read", newest["ref"], "--account", newest["account"])["body"])
        cursor = combined["accounts"][0]["next_cursor"]
        args = ["search", "--cursor", cursor, "--limit", "1", "--account"]
        next_hit = cli(*args, older["account"])["messages"][0]
        self.assertEqual(next_hit["subject"], "周报")
        self.assertFalse(cli(*args, newest["account"], expected=1)["ok"])
        page = cli("search", "--folder", "已发送", "--subject", "合同", "--unread")
        refs = [m["ref"] for m in page["messages"]]
        self.assertEqual(len(refs), 2)
        read = cli("read-many", *refs, "--folder", "已发送", "--max-chars", "4")
        self.assertEqual(read["messages"][1]["body"], "项目交付")
        tail = cli("read", refs[1], "--folder", "已发送", "--offset", "4")
        self.assertEqual(tail["body"], "\n明天确认")
        self.assertFalse(cli("read", refs[0], expected=1)["ok"])
        ref = cli("search", "--body", "项目交付", "--limit", "1")["messages"][0]["ref"]
        choice = cli("list-attachments", ref)["attachments"][0]["selection"]
        denied = cli("download-attachments", choice, "--directory", str(SCRIPTS), expected=1)
        self.assertIn("只读", denied["error"])
        draft = cli("draft-reply", ref)
        weekly = cli("search", "--subject", "周报")["messages"][0]["ref"]
        timeline = cli("thread", weekly)
        self.assertEqual([m["role"] for m in timeline["messages"]], ["inbox", "sent", "inbox"])
        self.assertTrue(timeline["messages"][-1]["anchor"])
        middle = timeline["messages"][1]
        self.assertEqual(cli("thread", middle["ref"], "--folder", middle["folder"])["count"], 3)
        self.assertFalse(cli("thread", middle["ref"], expected=1)["ok"])
        self.assertIn("下周五 17 点", cli("draft-reply", weekly)["draft"]["body"])
        brief = cli("draft-reply", weekly, "--style", "concise")
        self.assertEqual(brief["style"], "concise")
        self.assertIn("无需回复", str(brief["review_notes"]))
        self.assertNotIn("无需回复", brief["draft"]["body"])
        self.assertFalse(draft["saved"] or draft["sent"])
        self.assertTrue(draft["threaded"])
        report = cli("delivery-check", "<demo-9@example.org>")
        pending = cli("pending-replies", "--days", "7", "--recipient", "test@example.org")
        self.assertEqual(pending["counts"], {"related": 1, "review": 0, "candidate": 2})
        self.assertEqual(report["delivery"], "unverified")
        self.assertEqual(report["folders"][0]["matches"][0]["kind"], "sent_copy")
        self.assertEqual(report["folders"][1]["matches"][0]["kind"], "related")
        self.assertTrue(report["partial"])
        self.assertEqual(draft["draft"]["to"], ["test@example.org"])
        self.assertIn("项目报告", cli("read-attachment", ref, "1")["text"])
        self.assertIn("只读", cli("check-smtp", expected=1)["error"])

    def test_mcp_through_offline_mailbox(self):
        async def exercise():
            params = StdioServerParameters(command=sys.executable, args=[str(OFFLINE), "mcp"])
            async with (
                stdio_client(params) as (reader, writer),
                ClientSession(reader, writer) as session,
            ):
                await session.initialize()

                async def call(tool, **kwargs):
                    reply = await session.call_tool(tool, kwargs)
                    self.assertFalse(reply.isError)
                    self.assertNotIn("test-only", str(reply))
                    result = json.loads(reply.content[0].text)
                    self.assertTrue(result["ok"], result)
                    return result

                self.assertEqual((await call("check_inbox"))["inbox_count"], 3)
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                for name in ("search_accounts", "read_account", "digest_accounts"):
                    self.assertTrue(tools[name].annotations.readOnlyHint)
                merged = await call("digest_accounts", all_accounts=True, priority_first=True, limit=2)
                self.assertEqual(merged["priority_counts"]["high"], 2)
                self.assertEqual(merged["messages"][-1]["account"], "demo@126.com")
                self.assertNotIn("accounts", tools["inbox_digest"].inputSchema["properties"])
                self.assertTrue((await session.call_tool("digest_accounts", {"all_accounts": "yes"})).isError)
                cross = await call("search_accounts", accounts=["demo@163.com", "demo@126.com"], body="上课")
                self.assertEqual(cross["count"], 1)
                hit = cross["messages"][0]
                self.assertEqual(hit["account"], "demo@126.com")
                message = await call("read_account", account=hit["account"], ref=hit["ref"])
                self.assertIn("周五", message["body"])
                bad = await session.call_tool("search_accounts", {"all_accounts": "false"})
                self.assertTrue(bad.isError)
                self.assertEqual((await call("list_folders"))["folders"][1]["roles"], ["sent"])
                page = await call("search_mail", unread=True, sender="张三", subject="合同")
                refs = [m["ref"] for m in page["messages"]]
                self.assertEqual(len(refs), 2)
                result = await call("read_many", refs=refs, max_chars=4)
                self.assertEqual(result["failed"], 0)
                first = result["messages"][0]
                self.assertEqual(first["body"], "项目交付")
                rest = await call("read_mail", ref=first["ref"], offset=first["next_offset"])
                self.assertEqual(rest["body"], "\n明天确认")
                hits = await call("search_mail", body="明天确认", limit=1)
                trace = await call("delivery_check", message_id="<demo-9@example.org>", limit=1)
                pending = await call("pending_replies", days=7)
                self.assertTrue(tools["mail_thread"].annotations.readOnlyHint)
                sent = pending["messages"][0]
                thread = await call("mail_thread", ref=sent["ref"], folder=pending["folders"][0]["folder"])
                self.assertEqual(thread["count"], 3)
                self.assertFalse(thread["partial"])
                self.assertEqual(thread["messages"][-1]["parent_ref"], sent["ref"])
                self.assertTrue((await session.call_tool("mail_thread", {"ref": sent["ref"], "limit": True})).isError)
                self.assertEqual(pending["counts"]["candidate"], 2)
                self.assertTrue((await session.call_tool("pending_replies", {"days": True})).isError)
                self.assertTrue(trace["folders"][0]["older_unchecked"])
                self.assertEqual(trace["folders"][1]["matches"], [])
                draft = await call("draft_reply", ref=hits["messages"][0]["ref"])
                self.assertEqual(draft["style"], "polite")
                formal = await call("draft_reply", ref=hits["messages"][0]["ref"], style="formal")
                self.assertEqual(formal["style"], "formal")
                self.assertNotEqual(formal["draft"]["body"], draft["draft"]["body"])
                invalid = await session.call_tool("draft_reply", {"ref": draft["draft"]["reply_ref"], "style": "bad"})
                self.assertTrue(invalid.isError)
                self.assertFalse(draft["saved"] or draft["sent"])
                self.assertIn("明天确认", hits["messages"][0]["snippet"])
                self.assertNotIn("download_attachments", tools)
                listing = await call("list_attachments", refs=[hits["messages"][0]["ref"]])
                self.assertEqual(listing["attachments"][0]["name"], "提交说明.txt")
                text = await call("read_attachment", ref=hits["messages"][0]["ref"], index=1)
                self.assertIn("模拟附件", text["text"])

        asyncio.run(asyncio.wait_for(exercise(), timeout=30))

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

    def test_saved_connection_test_never_writes_or_leaks(self):
        setup = runpy.run_path(str(SCRIPTS / "setup_mail.pyw"))
        with (
            patch.object(mail.win32cred, "CredWrite") as write,
            patch.object(mail, "check", return_value={"inbox_count": 42}) as check,
        ):
            self.assertIn("42", setup["test_saved"]())
            check.assert_called_once_with()
            check.side_effect = RuntimeError("private-value")
            self.assertNotIn("private-value", setup["test_saved"]())
            self.assertNotIn("private-value", setup["verify"]("demo@163.com", "private-value"))
            write.assert_not_called()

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
                    {t.name for t in tools},
                    {
                        "check_inbox",
                        "read_mail",
                        "search_mail",
                        "list_folders",
                        "read_many",
                        "inbox_digest",
                        "draft_reply",
                        "delivery_check",
                        "pending_replies",
                        "mail_thread",
                    },
                )
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                result = await session.call_tool("search_mail", {"limit": 0})
                self.assertFalse(result.isError)
                self.assertFalse(json.loads(result.content[0].text)["ok"])

        asyncio.run(exercise())
