"""Bounded, header-only timelines built from local IMAP fixtures."""

import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, sample

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import mail_server
import netease as mail


def letter(key, day, parent="", extra=""):
    msg = sample("相同标题", "private body", received=date(2026, 9, day))
    fields = f"Message-ID: <{key}@example.org>\r\n"
    if parent:
        fields += f"In-Reply-To: <{parent}@example.org>\r\n"
    msg.header = (fields + extra).encode() + msg.header
    return msg


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.box = {1: letter("start", 1), 2: letter("child", 3, "reply"), 3: letter("other", 4)}
        self.sent = {1: letter("reply", 2, "start")}
        self.epoch = 10
        self.clients = []

        def connect(*args, **kwargs):
            client = Server(self.box, epoch=self.epoch, sent_box=self.sent)
            self.clients.append(client)
            return client

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.login = self.enterContext(patch.object(mail, "credentials", return_value=("demo@163.com", "dummy")))
        self.smtp = self.enterContext(patch("smtplib.SMTP_SSL"))

    def tearDown(self):
        self.smtp.assert_not_called()
        for client in self.clients:
            self.assertFalse(client.failures)
            self.assertFalse(client.requests)
            for command in client.commands:
                self.assertFalse(command.startswith((b"SELECT ", b"UID STORE ", b"APPEND ")))
                if b"FETCH" in command:
                    self.assertIn(b"BODY.PEEK[HEADER.FIELDS", command)
                    self.assertNotIn(b"BCC", command)

    def ref(self, uid=1, folder="INBOX"):
        with mail.inbox(folder=folder) as (_, prefix, _):
            return f"{prefix}-{uid}"

    def test_middle_anchor_branch_and_same_subject(self):
        self.box[4] = letter("sibling", 5, extra="References: <start@example.org>\r\n <reply@example.org>\r\n")
        ref = self.ref(folder="已发送")
        result = mail_server.mail_thread(ref, folder="已发送")
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["partial"])
        self.assertEqual(len(self.clients), 2)
        root, middle, child, sibling = result["messages"]
        self.assertTrue(middle["anchor"])
        self.assertNotEqual(root["ref"], middle["ref"])
        self.assertEqual(middle["parent_ref"], root["ref"])
        self.assertEqual(child["parent_ref"], ref)
        self.assertEqual(sibling["parent_ref"], ref)
        self.assertEqual(sibling["link"], "references")
        self.assertNotIn("private body", str(result))
        self.assertNotIn("<reply@example.org>", str(result))
        self.assertEqual(mail.thread(self.ref(3))["count"], 1)

    def test_old_anchor_still_fetched_and_limit_reported(self):
        ref = self.ref()
        result = mail.thread(ref, limit=1)
        self.assertTrue(result["partial"])
        self.assertTrue(result["folders"][0]["older_unchecked"])
        self.assertEqual(result["folders"][0]["scanned"], 2)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["messages"][0]["ref"], ref)

    def test_no_guess_when_ids_are_ambiguous_or_missing(self):
        self.sent[2] = letter("reply", 4)
        result = mail.thread(self.ref())
        self.assertEqual(result["duplicate_messages"], 2)
        self.assertTrue(result["partial"])
        self.assertEqual(result["count"], 1)
        self.assertFalse(mail_server.mail_thread(self.ref(folder="已发送"), "已发送")["ok"])
        self.box[1] = sample()
        self.assertFalse(mail_server.mail_thread(self.ref())["ok"])

    def test_missing_shared_parent_and_bad_reference_headers(self):
        self.box[1] = letter("first", 1, "absent")
        self.box[2] = letter("second", 2, "absent")
        self.box[3] = letter("bad", 3, "first", "In-Reply-To: <second@example.org>\r\n")
        result = mail.thread(self.ref())
        self.assertEqual(result["count"], 1)
        self.assertTrue(result["partial"])
        self.assertEqual(result["unresolved"], 1)

    def test_cycle_is_finite_and_marked(self):
        self.box[1] = letter("start", 1, "reply")
        result = mail.thread(self.ref())
        self.assertEqual(result["count"], 3)
        self.assertTrue(result["cycle"])
        self.assertTrue(result["partial"])

    def test_bad_child_does_not_silently_hide_a_gap(self):
        self.box[2] = letter("malformed", 3, "reply", "References: invalid\r\n")
        result = mail.thread(self.ref())
        self.assertEqual(result["count"], 2)
        self.assertTrue(result["partial"])
        self.assertEqual(result["folders"][0]["ambiguous_links"], 1)

    def test_invalid_scope_fails_before_fetch(self):
        for bad in (0, 201, True):
            self.assertFalse(mail_server.mail_thread("a" * 16 + "-1", limit=bad)["ok"])
        self.assertFalse(mail_server.mail_thread("invalid")["ok"])
        self.login.assert_not_called()
        ref = self.ref()
        self.assertFalse(mail_server.mail_thread(ref, "已发送")["ok"])
        self.assertFalse(mail_server.mail_thread(ref, "草稿箱")["ok"])
        self.epoch += 1
        self.assertFalse(mail_server.mail_thread(ref)["ok"])
        self.assertFalse(any(b"FETCH" in cmd for client in self.clients for cmd in client.commands))

    def test_missing_sent_keeps_inbox_and_reports_gap(self):
        self.box[2] = letter("reply", 2, "start")
        with patch.object(mail, "_folders", return_value=[]):
            result = mail.thread(self.ref())
        self.assertTrue(result["partial"])
        self.assertFalse(result["folders"][1]["ok"])
        self.assertEqual(result["count"], 2)
