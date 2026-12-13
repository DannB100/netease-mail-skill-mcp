"""Exercise IMAP, MIME, and SMTP for each route without touching saved accounts."""

import os
import smtplib
import subprocess
import sys
import tempfile
import time
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fake_imap import Server, sample

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import mail_accounts
import mail_approval
import mail_providers as providers
import mail_sender
import mail_server
import netease as mail


class RouteTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=tmp, NETEASE_MAIL_READ_ONLY="0"))
        self.outbox = Path(tmp) / "outbox"
        self.outbox.mkdir()
        (self.outbox / "报表.csv").write_bytes(b"a,b")
        self.enterContext(patch.object(mail_server, "ATTACHMENT_DIR", self.outbox))
        self.credentials = self.enterContext(patch.object(mail, "credentials"))
        self.credentials.return_value = ("example@163.com", "test-only")
        self.approved = self.enterContext(patch.object(mail_sender, "approve", return_value=True))
        self.smtp = self.enterContext(patch.object(smtplib, "SMTP_SSL"))
        smtp = self.smtp.return_value
        smtp.mail.return_value = smtp.rcpt.return_value = smtp.data.return_value = (250, b"OK")
        original = sample()
        original.header = b"Message-ID: <test@example.org>\r\n" + original.header
        self.imap = self.enterContext(
            patch.object(mail.imaplib, "IMAP4_SSL", side_effect=lambda *a, **kw: Server({1: original}))
        )
        self.draft = {
            "to": ["first@example.org"],
            "subject": "Re: 合同确认",
            "body": "请查收",
            "attachments": ["报表.csv"],
        }

    def test_all_routes_read_reply_and_send_with_attachment(self):
        endpoints = {
            "163.com": "163.com",
            "126.com": "126.com",
            "yeah.net": "yeah.net",
            "vip.163.com": "vip.163.com",
            "vip.126.com": "vip.126.com",
            "188.com": "188.com",
            "vip.188.com": "188.com",
        }
        routes = [(d, "auto", "imap." + host, "smtp." + host, 465) for d, host in endpoints.items()]
        routes.extend(
            [
                ("stu.shmtu.edu.cn", "auto", "imaphz.qiye.163.com", "smtphz.qiye.163.com", 994),
                ("example.org", "qiye", "imap.qiye.163.com", "smtp.qiye.163.com", 994),
                ("example.org", "qiye-hz", "imaphz.qiye.163.com", "smtphz.qiye.163.com", 994),
                ("example.org", "qiye-hw", "hwimap.qiye.163.com", "hwsmtp.qiye.163.com", 994),
                ("example.org", "ym", "imap.ym.163.com", "smtp.ym.163.com", 994),
            ]
        )
        for domain, profile, imap, smtp, port in routes:
            with self.subTest(domain=domain, profile=profile):
                addr = "demo@" + domain
                self.credentials.return_value = mail_accounts.Account(addr, "test-only", profile)
                ref = mail.search()["messages"][0]["ref"]
                self.assertEqual(self.imap.call_args.args, (imap, 993))
                self.assertTrue(self.imap.call_args.kwargs["ssl_context"].check_hostname)
                self.assertIn("项目交付", mail.read(ref)["body"])
                draft = {**self.draft, "reply_ref": ref}
                preview = mail_server.preview_mail(**draft)
                self.assertTrue(preview["ok"], preview)
                self.assertEqual(preview["preview"]["smtp"], f"{smtp}:{port}")
                sent = mail_server.send_mail(**draft, confirmation=preview["confirmation"])
                self.assertTrue(sent["ok"], sent)
                self.assertEqual(self.smtp.call_args.args, (smtp, port))
                self.assertTrue(self.smtp.call_args.kwargs["context"].check_hostname)
                msg = BytesParser(policy=policy.default).parsebytes(
                    self.smtp.return_value.data.call_args.args[0]
                )
                self.assertEqual(msg["From"], addr)
                self.assertTrue(msg["Message-ID"].endswith("@" + domain + ">"))
                self.assertEqual(msg["In-Reply-To"], "<test@example.org>")
                self.assertEqual(next(msg.iter_attachments()).get_payload(decode=True), b"a,b")
                self.assertEqual(self.approved.call_args.args[0], preview["preview"])
        self.assertEqual(self.smtp.return_value.data.call_count, len(routes))

    def test_server_choice_is_not_input(self):
        for address, profile in [
            ("demo@unknown.org", "auto"),
            ("demo@163.com", "qiye"),
            ("demo@163.com.bad", "auto"),
            ("demo@unknown.org", "smtp.unknown.org"),
            ("demo@bad..org", "ym"),
        ]:
            with self.assertRaises(mail.MailError):
                providers.resolve(address, profile)
        self.smtp.assert_not_called()
        self.imap.assert_not_called()

    def test_profile_change_invalidates_preview_and_reply_ref(self):
        self.credentials.return_value = mail_accounts.Account("demo@example.org", "test-only", "qiye")
        ref = mail.search()["messages"][0]["ref"]
        previous = mail_server.preview_mail(**self.draft)
        self.credentials.return_value = mail_accounts.Account("demo@example.org", "test-only", "ym")
        self.assertFalse(mail_server.read_mail(ref)["ok"])
        self.assertFalse(
            mail_server.send_mail(**self.draft, confirmation=previous["confirmation"])["ok"]
        )
        self.approved.assert_not_called()
        self.smtp.assert_not_called()

    def test_cancel_or_close_consumes_confirmation(self):
        preview = mail_server.preview_mail(**self.draft)
        self.approved.return_value = False
        for _ in range(2):
            self.assertFalse(
                mail_server.send_mail(**self.draft, confirmation=preview["confirmation"])["ok"]
            )
        self.approved.assert_called_once()
        self.smtp.assert_not_called()

    def test_readonly_blocks_before_credentials(self):
        with patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="1"):
            self.assertFalse(mail_server.check_smtp()["ok"])
            self.assertFalse(mail_server.preview_mail(**self.draft)["ok"])
            self.assertFalse(mail_server.send_mail(**self.draft, confirmation="x")["ok"])
            with self.assertRaises(mail.MailError):
                mail_server.enable_sending()
        self.credentials.assert_not_called()
        self.smtp.assert_not_called()

    def test_dialog_metadata_and_fail_closed(self):
        msg = mail_server.preview_mail(**self.draft, bcc=["hidden@example.org"])["preview"]
        summary = str(mail_approval.details(msg))
        for value in ("hidden@example.org", "报表.csv", msg["attachments"][0]["sha256"]):
            self.assertIn(value, summary)
        with patch.object(subprocess, "run") as run:
            for code, output, ok in (
                (0, b"", False),
                (1, b"APPROVED", False),
                (0, b"APPROVED\r\n", True),
            ):
                run.return_value = SimpleNamespace(returncode=code, stdout=output)
                self.assertEqual(mail_approval.approve(msg, time.time() + 30), ok)
            self.assertNotIn("first@example.org", str(run.call_args.args))
            self.assertNotIn(b"test-only", run.call_args.kwargs["input"])
            run.side_effect = subprocess.TimeoutExpired("dialog", 1)
            self.assertFalse(mail_approval.approve(msg, time.time() + 30))

    def test_cancel_dialog_with_synthetic_preview(self):
        import tkinter as tk

        msg = mail_server.preview_mail(**self.draft, bcc=["hidden@example.org"])["preview"]

        def inspect(root):
            root.withdraw()
            root.update_idletasks()

            def walk(widget):
                yield widget
                for child in widget.winfo_children():
                    yield from walk(child)

            contents = next(w for w in walk(root) if isinstance(w, tk.Text)).get("1.0", "end")
            self.assertIn("hidden@example.org", contents)
            self.assertIn("报表.csv", contents)
            self.assertIn(msg["body"], contents)
            cancel = next(
                w for w in walk(root) if w.winfo_class() == "TButton" and w.cget("text") == "取消"
            )
            cancel.invoke()

        with patch.object(tk.Tk, "mainloop", inspect):
            self.assertFalse(mail_approval.dialog(msg, time.time() + 120))
        self.smtp.assert_not_called()
