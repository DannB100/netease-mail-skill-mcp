"""v1.3 acceptance: isolated accounts, organizer UI, real stdio and local-only downloads."""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from fake_imap import Server
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_incoming import SCRIPTS, attached

import attachment_manager as ui_mod
import mail_content
import netease as mail

HERE = Path(__file__).resolve().parent
PRIMARY = "demo@163.com"
SECONDARY = "demo@126.com"


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="0"))
        acct = mail.mail_accounts
        accounts = {"a"*16: acct.Account(PRIMARY, "synthetic-only"),
                    "b"*16: acct.Account(SECONDARY, "synthetic-only")}
        summaries = [acct.AccountSummary(k, v.email, v.profile, v.email == PRIMARY) for k, v in accounts.items()]
        self.summaries = self.enterContext(patch.object(acct, "list_accounts", return_value=summaries))
        self.enterContext(patch.object(acct, "get_account", side_effect=lambda k, _: accounts[k]))
        self.defaults = self.enterContext(patch.object(mail, "credentials", return_value=accounts["a"*16]))
        self.enterContext(patch.object(acct, "set_default", side_effect=AssertionError("must not change default")))
        self.boxes = {"imap.163.com": {1: attached("主账号.txt", b"other")},
                      "imap.126.com": {1: attached("课程.CSV", "课程,周三".encode())}}
        self.peers = []

        def connect(host, *args, **kwargs):
            self.assertIn(host, self.boxes)
            client = Server(self.boxes[host])
            self.peers.append((host, client))
            return client

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.dest = Path(self.enterContext(tempfile.TemporaryDirectory())) / "中文 安全收件"
        self.dest.mkdir()

    def tearDown(self):
        for _, client in self.peers:
            self.assertFalse(client.failures)
            self.assertFalse(any(cmd.startswith((b"STORE ", b"UID STORE ", b"APPEND ", b"SELECT ")) for cmd in client.commands))

    def scan(self, **kwargs):
        return ui_mod.scan("", "", False, kwargs.pop("cursor", ""), account=SECONDARY, **kwargs)

    def test_attachment_search_one_login_per_page_and_no_body_fetch(self):
        page = mail.search_attachments(
            account=SECONDARY, name="课程", kind=".CSV", unread=True,
            sender="张三", subject="合同", since="2026-09-02", before="2026-09-03", max_kib=1,
        )
        self.assertEqual((page["account"], page["folder"], page["count"]), (SECONDARY, "INBOX", 1))
        self.assertEqual((page["scanned"], page["message_count"], page["partial"]), (1, 1, False))
        self.assertEqual(len(self.peers), 1)
        self.assertEqual(self.peers[0][1].requests, [])
        row, = page["attachments"]
        self.assertEqual(row["name"], "课程.CSV")
        self.assertEqual(row["sender"], "张三 <test@example.org>")
        self.assertNotIn("body", row)
        self.assertNotIn("text", row)
        ui = self.scan(kind="csv")
        self.assertEqual(len(self.peers), 2)
        self.assertEqual(ui["rows"], page["attachments"])
        self.assertFalse(list(self.dest.iterdir()))
        self.defaults.assert_not_called()
        result = mail.download_attachments([row["selection"]], self.dest, account=SECONDARY)
        self.assertEqual(Path(result["results"][0]["saved_as"]).read_text("utf8"), "课程,周三")

    def test_sparse_search_cursor_scope_and_missing_parts(self):
        box = self.boxes["imap.126.com"]
        box[2] = attached("ignore.txt", b"data")
        criteria = dict(account=SECONDARY, kind="csv", limit=1)
        first = mail.search_attachments(**criteria)
        cursor = first["next_cursor"]
        self.assertTrue(cursor)
        self.assertEqual(first["count"], 0)
        self.assertFalse(first["partial"])
        for change in (
            {"kind": "txt"}, {"name": "课程"}, {"min_kib": 1}, {"max_kib": 5},
            {"folder": "已发送"}, {"account": PRIMARY}, {"subject": "合同"}, {"unread": True},
        ):
            result = mail.run(mail.search_attachments, cursor=cursor, **{**criteria, **change})
            self.assertFalse(result["ok"], change)
            self.assertFalse(any(cmd.startswith(b"UID FETCH") for cmd in self.peers[-1][1].commands))
        second = mail.search_attachments(**criteria, cursor=cursor)
        self.assertEqual(second["attachments"][0]["name"], "课程.CSV")
        self.assertIsNone(second["next_cursor"])
        self.assertFalse(mail.run(mail.search_attachments, **criteria,
                                  cursor=second["attachments"][0]["ref"])["ok"])
        box[2].structure = b"NIL"
        incomplete = mail.search_attachments(account=SECONDARY)
        self.assertTrue(incomplete["partial"])
        self.assertEqual((incomplete["failed"], incomplete["count"]), (1, 1))
        self.assertTrue(all(not client.requests for _, client in self.peers))

    def test_invalid_filters_never_read_accounts_and_default_stays_private(self):
        for options in (
            {"kind": "."}, {"kind": "pdf,txt"}, {"name": "  "}, {"unread": 1},
            {"min_kib": True}, {"max_kib": -1}, {"limit": 11}, {"limit": False}, {"cursor": []},
        ):
            result = mail.run(mail.search_attachments, **options)
            self.assertFalse(result["ok"], options)
        self.defaults.assert_not_called()
        self.summaries.assert_not_called()
        self.assertFalse(self.peers)
        page = mail.search_attachments(name="无匹配附件")
        self.assertNotIn("account", page)
        self.assertNotIn(PRIMARY, str(page))
        self.assertNotIn("主账号.txt", str(page))
        no_headers = mail.search_attachments(subject="没有此主题")
        self.assertEqual(no_headers["message_count"], 0)
        self.assertFalse(any(b"BODYSTRUCTURE" in cmd for cmd in self.peers[-1][1].commands))

    def test_truncated_and_misleading_names_never_offer_extra_selections(self):
        box = self.boxes["imap.126.com"]
        msg = box[1]
        before, after = msg.structure.split(b' "mixed"', 1)
        extra = before[before.index(b'("application"'):]
        msg.structure = before + extra * 50 + b' "mixed"' + after
        page = mail.search_attachments(account=SECONDARY)
        self.assertEqual(page["count"], 50)
        self.assertEqual(page["truncated_refs"], [page["attachments"][0]["ref"]])
        self.assertTrue(page["partial"])
        for name in ("a" * 252 + ".txt.exe", "file\r\nname.txt"):
            box[1] = attached(name, b"data")
            row, = self.scan()["rows"]
            self.assertIn("error", row)
            self.assertNotIn("selection", row)
            self.assertFalse(mail.run(mail.read_attachment, ref=row["ref"], index=1, account=SECONDARY)["ok"])
        self.assertTrue(all(not client.requests for _, client in self.peers))

    def test_filters_dates_size_units_and_sparse_pages_do_not_fetch_contents(self):
        box = self.boxes["imap.126.com"]
        box[1] = attached("课程.CSV", b"x"*768)  # exactly 1 KiB encoded
        for uid in range(2, 13):
            box[uid] = attached("notes.txt", b"ignore")
        box[2].received = date(2026, 9, 3)
        options = dict(name="课程", kind=".csv", since="2026-09-02", before="2026-09-03", min_kib="1", max_kib="1")
        page = self.scan(**options)
        self.assertEqual(page["rows"], [])
        self.assertTrue(page["next"])
        match = self.scan(cursor=page["next"], **options)
        self.assertEqual([(r["name"], r["encoded_bytes"]) for r in match["rows"]], [("课程.CSV", 1024)])
        self.assertEqual(match["account"], SECONDARY)
        self.assertEqual(self.scan(name="notes", kind="APPLICATION/PDF", since="2026-09-03", before="2026-09-04")["count"], 1)
        self.assertFalse(self.scan(kind="txt", min_kib="1")["rows"])
        self.assertTrue(all(h == "imap.126.com" and not c.requests for h, c in self.peers))
        self.defaults.assert_not_called()

    def test_filter_errors_precede_credentials_and_network(self):
        for inputs in ({"since":"2026-02-30"}, {"since":"2026-01-02","before":"2026-01-01"},
                       {"min_kib":"3","max_kib":"2"}, {"min_kib":"-1"}, {"max_kib":"0.1"}, {"name":"x"*257}):
            result = mail.run(self.scan, **inputs)
            self.assertFalse(result["ok"], inputs)
            self.assertNotEqual(result["error"], "处理失败，可能是邮件格式或服务器响应异常。", inputs)
        self.assertFalse(self.peers)
        self.summaries.assert_not_called()

    def test_missing_mailbox_identity_stops_before_returning_refs(self):
        client = Mock()
        account = mail.mail_accounts.Account(PRIMARY, "synthetic-only")
        for epoch, count, error in ((None, b"1", "文件夹标识"), (b"0", b"1", "文件夹标识"),
                                    (b"17", None, "文件夹计数"), (b"17", b"-1", "文件夹计数")):
            with self.subTest(epoch=epoch, count=count):
                client.select.return_value = ("OK", [count])
                client.response.return_value = ("UIDVALIDITY", [epoch])
                with self.assertRaisesRegex(mail.MailError, error):
                    mail._selected(client, PRIMARY, account, "INBOX")
                client.select.assert_called_with("INBOX", readonly=True)

    def test_source_pinning_and_foreign_references(self):
        r = self.scan()["rows"][0]
        before = len(self.peers)
        result = mail.run(mail.download_attachments, selections=[r["selection"]], directory=self.dest,
                          _expected=SECONDARY)
        self.assertFalse(result["ok"])
        self.assertIn("账号已变化", result["error"])
        self.assertEqual(len(self.peers), before)
        for opts in ({"account":PRIMARY}, {"account":"missing@example.org"}):
            result = mail.run(mail.download_attachments, selections=[r["selection"]], directory=self.dest, **opts)
            self.assertFalse(result["ok"])
        self.assertFalse(list(self.dest.iterdir()))
        self.assertTrue(all(not c.requests for _,c in self.peers))
        self.assertNotIn("synthetic-only", json.dumps(result))
        self.assertFalse(mail.run(mail.read_attachment, ref=r["ref"], index=True, account=SECONDARY)["ok"])
        self.assertEqual(mail.read_attachment(r["ref"], 1, account=SECONDARY.upper())["account"], SECONDARY)

    def test_network_interruption_and_missing_mail_leave_no_files(self):
        self.boxes["imap.126.com"][2] = attached("活动.txt", b"demo")
        items = [r["selection"] for r in self.scan()["rows"]]
        original = mail.mail_incoming._read_part
        events = []

        def read(client, uid, ref, entry, **kw):
            if uid == 1:
                raise TimeoutError()
            return original(client, uid, ref, entry, **kw)

        with patch.object(mail.mail_incoming, "_read_part", side_effect=read):
            result = mail.run(mail.download_attachments, selections=items, directory=self.dest, account=SECONDARY,
                              _progress=lambda *e: events.append(e))
        self.assertFalse(result["ok"])
        self.assertEqual(events, [("核对并接收", 1, 2)])
        self.assertFalse(list(self.dest.iterdir()))
        self.boxes["imap.126.com"].pop(1)
        result = mail.run(mail.download_attachments, selections=items, directory=self.dest, account=SECONDARY)
        self.assertFalse(result["ok"])
        self.assertIn("刷新", result["error"])
        self.assertFalse(list(self.dest.iterdir()))

    def test_real_size_boundaries_are_checked_before_or_after_decoding(self):
        # Ordinary synthetic text at the production limits, without changing policy constants.
        box = self.boxes["imap.126.com"]
        raw = b"a" * (10 * 1024**2)
        box[1] = attached("教学记录.txt", raw)
        row = self.scan()["rows"][0]
        saved = mail.download_attachments([row["selection"]], self.dest, account=SECONDARY)
        self.assertEqual(saved["saved"], 1)
        path = Path(saved["results"][0]["saved_as"])
        self.assertEqual(path.stat().st_size, len(raw))
        self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), hashlib.sha256(raw).digest())
        box[2] = attached("超出一字节.txt", raw + b"x")
        rows = self.scan()["rows"]
        report = mail.run(mail.download_attachments, selections=[r["selection"] for r in rows],
                          directory=self.dest, account=SECONDARY)
        self.assertIn("25 MiB", report["error"])
        self.assertFalse(self.peers[-1][1].requests)
        oversized = next(r for r in rows if r["name"] == "超出一字节.txt")
        report = mail.download_attachments([oversized["selection"]], self.dest, account=SECONDARY)
        self.assertEqual(report["failed"], 1)
        self.assertIn("10 MiB", report["results"][0]["error"])
        # A declared wire size over 15 MiB is visible as a blocked row, without fetching content.
        msg = box[2]
        msg.structure = msg.structure.replace(str(oversized["encoded_bytes"]).encode(),
                                              str(15 * 1024**2 + 1).encode())
        blocked = next(r for r in self.scan()["rows"] if r["name"] == oversized["name"])
        self.assertIn("15 MiB", blocked["error"])
        self.assertNotIn("selection", blocked)
        self.assertFalse(self.peers[-1][1].requests)
        self.assertEqual(len(list(self.dest.rglob("*.txt"))), 1)
        self.assertFalse(list(self.dest.rglob("*.part")))

    def test_chinese_charset_fallback_respects_legitimate_western_mail(self):
        self.assertEqual(mail_content.decode_bytes("上海".encode(), "iso-8859-1"), "上海")
        self.assertEqual(mail_content.decode_bytes("上海".encode()[:-1], "windows-1252", partial=True), "上")
        self.assertEqual(mail_content.decode_bytes("café".encode("latin1"), "iso-8859-1"), "café")

    def test_native_organizer_user_flow(self):
        subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest",
                        "test_organizer_v13.OrganizerTests.exercise_native_organizer"],
                       cwd=HERE, check=True, timeout=30)

    def exercise_native_organizer(self):
        self.boxes["imap.126.com"][2] = attached("课程.CSV", "另一份活动".encode())
        bad = self.boxes["imap.126.com"][1]
        original = bad.sections[b"2"]
        bad.sections[b"2"] = b""
        root = ui_mod.tk.Tk()
        root.withdraw()
        root.tk.call("tk", "scaling", 2)
        self.addCleanup(root.destroy)
        ui = ui_mod.Organizer(root, demo_directory=self.dest)
        self.addCleanup(ui.pool.shutdown)
        self.summaries.assert_not_called()
        ui.account_choices()
        self.assertIn(SECONDARY, ui.account_box["values"])
        ui.account.set(SECONDARY)
        ui.account_changed()
        ui.kind.set("csv")
        ui.name.set("课程")
        self.assertTrue(ui.tree.cget("xscrollcommand") and ui.tree.cget("yscrollcommand"))
        self.assertGreaterEqual(int(ui_mod.ttk.Style(root).lookup("Mail.Treeview", "rowheight")),
                                ui_mod.font.nametofont("TkDefaultFont").metrics("linespace"))
        body = ui.table.master
        fixed_height = body.winfo_reqheight() - ui.table.winfo_reqheight()
        self.assertGreater(root.minsize()[1], min(fixed_height, root.winfo_screenheight() - 81))
        ui.detail.set("超长保存路径" * 200)
        root.update_idletasks()
        self.assertEqual(body.winfo_reqheight() - ui.table.winfo_reqheight(), fixed_height)
        self.assertEqual(str(ui.detail_field["state"]), "readonly")
        def finish():
            deadline = time.monotonic()+10
            while ui.busy and time.monotonic()<deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(ui.busy)

        ui.load()
        finish()
        self.assertEqual(len(ui.rows), 2)
        with patch.object(mail.mail_incoming, "MAX_BATCH_WIRE", max(r["encoded_bytes"] for r in ui.rows.values())):
            ui.select_page(True)
            self.assertEqual(len(ui.chosen()), 1)
        ui.select_page(False)
        self.assertFalse(ui.chosen())
        ui.select_page(True)
        self.assertEqual(len(ui.chosen()), 2)
        with patch.object(ui, "report") as report:
            ui.choose()
            self.assertIn(SECONDARY, report.call_args.args[1])
            self.assertFalse(list(self.dest.iterdir()))
            report.call_args.args[2]()
            finish()
            self.assertEqual(len(ui.chosen()), 1)
            self.assertIn("失败 1", ui.status.get())
            bad.sections[b"2"] = original
            ui.retry_failed()
            self.assertIn("已选 1 个", report.call_args.args[1])
            report.call_args.args[2]()
            finish()
            self.assertEqual(self.peers[-1][1].requests, [(1,b"2")])
            self.assertFalse(ui.chosen())
        saved = [Path(r["saved_as"]) for r in ui.rows.values()]
        self.assertEqual({p.read_text("utf8") for p in saved}, {"课程,周三","另一份活动"})
        for key,r in ui.rows.items():
            self.assertEqual(ui.tree.set(key, "path"), r["saved_as"])
            self.assertIn(b"ZoneId=3", Path(r["saved_as"]+":Zone.Identifier").read_bytes())
        ui.load()
        finish()
        ui.select_page(True)
        self.assertFalse(ui.chosen())
        # A sparse first page, a new page, and a round trip with fresh metadata.
        for uid in range(3, 13):
            self.boxes["imap.126.com"][uid] = attached("other.txt", b"demo")
        ui.load()
        finish()
        self.assertFalse(ui.rows)
        self.assertTrue(ui.back.instate(["disabled"]))
        self.assertTrue(ui.more.instate(["!disabled"]))
        ui.load(True)
        finish()
        self.assertEqual(len(ui.rows), 2)
        self.assertTrue(ui.back.instate(["!disabled"]))
        self.assertTrue(ui.more.instate(["disabled"]))
        ui.select_page(True)
        self.assertFalse(ui.chosen())
        ui.kind.set("txt")
        previous_connections = len(self.peers)
        ui.load(previous=True)
        self.assertEqual(len(self.peers), previous_connections)
        ui.kind.set("csv")
        ui.load(previous=True)
        finish()
        self.assertFalse(ui.rows)
        self.assertEqual(ui.pages, [""])
        ui.since.set("2026-02-30")
        ui.load()
        finish()
        self.assertFalse(ui.rows)
        self.assertIsNone(ui.source)
        self.assertFalse(ui.pages)
        ui.detail.set("sensitive previous name")
        ui.account.set(PRIMARY)
        ui.account_changed()
        self.assertNotIn("sensitive", ui.detail.get())
        self.defaults.assert_not_called()


class EntryPointTests(unittest.TestCase):
    def test_stdio_readonly_and_account_download_workflow(self):
        async def check(mode):
            params = StdioServerParameters(command=sys.executable, args=["-X","utf8",str(HERE/"offline.py"),mode])
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                async def call(name, **opts):
                    out = await session.call_tool(name, opts)
                    self.assertFalse(out.isError, out)
                    return json.loads(out.content[0].text)
                tools = {t.name:t for t in (await session.list_tools()).tools}
                self.assertFalse({"send_mail","save_draft","preview_mail"} & tools.keys())
                self.assertTrue(tools["list_account_attachments"].annotations.readOnlyHint)
                self.assertTrue(tools["read_account_attachment"].annotations.readOnlyHint)
                self.assertTrue(tools["search_attachments"].annotations.readOnlyHint)
                direct = await call("search_attachments", account=SECONDARY, kind="text/csv", max_kib=1)
                self.assertEqual(direct["count"], 1)
                self.assertEqual(direct["account"], SECONDARY)
                self.assertNotIn("模拟教室", str(direct))
                q = await call("search_accounts", accounts=[SECONDARY], subject="课程")
                msg = q["messages"][0]
                row = (await call("list_account_attachments", account=msg["account"], refs=[msg["ref"]]))["attachments"][0]
                self.assertEqual(row["selection"], direct["attachments"][0]["selection"])
                r = await call("read_account_attachment", account=SECONDARY, ref=msg["ref"], index=row["index"])
                self.assertIn("模拟教室",r["text"])
                invalid = await session.call_tool("read_account_attachment", {"account":SECONDARY,"ref":msg["ref"],"index":True})
                self.assertTrue(invalid.isError or not json.loads(invalid.content[0].text)["ok"])
                if mode=="mcp":
                    self.assertNotIn("download_account_attachments",tools)
                    self.assertNotIn("download_attachments",tools)
                else:
                    headers = await call("search_mail")
                    refs = [m["ref"] for m in headers["messages"]]
                    listing = await call("list_attachments", refs=refs)
                    self.assertEqual(len(listing["attachments"]), 3)
                    choices = [part["selection"] for part in listing["attachments"]]
                    batch = await call("download_attachments", selections=choices)
                    self.assertEqual((batch["saved"], batch["failed"]), (3, 0))
                    paths = [Path(item["saved_as"]) for item in batch["results"]]
                    self.assertEqual(len({path.parent for path in paths}), 3)
                    self.assertEqual(len({path.read_bytes() for path in paths}), 3)
                    tool = tools["download_account_attachments"]
                    self.assertFalse(tool.annotations.readOnlyHint)
                    self.assertEqual(set(tool.inputSchema["properties"]), {"account","selections","folder"})
                    wrong = await call(tool.name,account=PRIMARY,selections=[row["selection"]])
                    self.assertFalse(wrong["ok"])
                    saved = await call(tool.name,account=SECONDARY,selections=[row["selection"]])
                    self.assertEqual((saved["saved"],saved["failed"]),(1,0))
                    result = saved["results"][0]
                    dest = Path(result["saved_as"])
                    self.assertEqual(result["name"], "课程安排.csv")
                    self.assertNotEqual(dest.name,result["name"])
                    self.assertEqual(dest.read_text("utf8"), "日期,地点\n周五,模拟教室")
                    return dest
        asyncio.run(check("mcp"))
        temp_path = asyncio.run(check("mcp-organizer-sandbox"))
        self.assertFalse(temp_path.exists())

    def test_mcp_optional_download_requires_separate_permission(self):
        base = [sys.executable,"-X","utf8",str(SCRIPTS/"mail_server.py")]
        with tempfile.TemporaryDirectory() as root:
            flags = ["--enable-attachments","--enable-multi-account","--download-dir",root]
            for args, readonly in [(["--enable-account-downloads"],"0"), ([*flags,"--enable-account-downloads"],"1")]:
                proc = subprocess.run([*base,*args],env={**os.environ,"NETEASE_MAIL_READ_ONLY":readonly},capture_output=True,timeout=15)
                self.assertNotEqual(proc.returncode,0)
                self.assertIn("--enable-account-downloads",proc.stderr.decode("utf8"))
            async def check():
                params = StdioServerParameters(command=sys.executable,args=[*base[1:],*flags],env={"NETEASE_MAIL_READ_ONLY":"0"})
                async with stdio_client(params) as streams, ClientSession(*streams) as session:
                    await session.initialize()
                    names = {t.name for t in (await session.list_tools()).tools}
                    self.assertIn("list_account_attachments",names)
                    self.assertIn("download_attachments",names)
                    self.assertNotIn("download_account_attachments",names)
            asyncio.run(check())

    def test_disposable_rehearsal_honors_inherited_readonly(self):
        for mode in ("organizer-sandbox","organizer-check","mcp-organizer-sandbox"):
            cmd = [sys.executable,"-X","utf8",str(HERE/"offline.py"),mode]
            proc = subprocess.run(cmd, env={**os.environ,"NETEASE_MAIL_READ_ONLY":"1"},
                                  capture_output=True,timeout=15)
            self.assertEqual(proc.returncode,2)
            self.assertIn("全局只读",proc.stderr.decode("utf8"))
            self.assertFalse(proc.stdout)

    def test_real_cli_scoped_attachment_route(self):
        cmd = [sys.executable, "-X", "utf8", str(HERE/"offline.py")]
        def run(*args):
            return json.loads(subprocess.check_output([*cmd,*args],timeout=20))
        q = run("search","--account",SECONDARY,"--subject","课程")
        ref = q["messages"][0]["ref"]
        row = run("list-attachments",ref,"--account",SECONDARY)["attachments"][0]
        direct = run("search-attachments", "--account", SECONDARY, "--kind", "csv", "--name", "课程",
                     "--max-kib", "1", "--since", "2026-09-03", "--before", "2026-09-04")
        self.assertEqual(row["selection"], direct["attachments"][0]["selection"])
        self.assertEqual(row["name"], "课程安排.csv")
        self.assertIn("模拟教室",run("read-attachment",ref,"1","--account",SECONDARY)["text"])
