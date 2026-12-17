"""Offline tests for bounded read-only follow-up checks."""

import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, sample

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import mail_server
import netease as mail


def letter(extra, day=6, sender="alex@example.org"):
    msg = sample("相同的标题", "private body", received=date(2026, 9, day))
    msg.header = extra.encode() + msg.header.replace(b"test@example.org", sender.encode())
    return msg


def outgoing(key, day=5, to="Alex <alex@example.org>"):
    return letter(f"Message-ID: <{key}@e.org>\r\nTo: {to}\r\n", day, "demo@163.com")


class FollowupTests(unittest.TestCase):
    def setUp(self):
        self.sent = {1: outgoing("a")}
        self.inbox = {}
        self.clients = []

        def connect(*args, **kwargs):
            client = Server(self.inbox, sent_box=self.sent)
            self.clients.append(client)
            return client

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.login = self.enterContext(patch.object(mail, "credentials", return_value=("demo@163.com", "dummy")))
        self.smtp = self.enterContext(patch("smtplib.SMTP_SSL"))
        clock = self.enterContext(patch.object(mail, "date", wraps=date))
        clock.today.return_value = date(2026, 9, 7)

    def tearDown(self):
        self.smtp.assert_not_called()
        for client in self.clients:
            self.assertFalse(client.failures)
            self.assertEqual(client.requests, [])
            for cmd in client.commands:
                self.assertFalse(cmd.startswith((b"SELECT ", b"APPEND ", b"UID STORE ")))
                if b"FETCH" in cmd:
                    self.assertIn(b"BODY.PEEK[HEADER.FIELDS", cmd)
                    self.assertNotIn(b"BCC", cmd)

    def test_direct_match_does_not_clear_other_messages(self):
        self.sent[2] = outgoing("b")
        self.sent[3] = outgoing("c")
        self.inbox[8] = letter("In-Reply-To: <b@e.org>\r\nReferences: <a@e.org> <b@e.org>\r\n")
        self.inbox[9] = letter("In-Reply-To: <c@e.org.example>\r\n")
        result = mail_server.pending_replies()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["partial"])
        self.assertEqual(result["since"], "2026-09-01")
        self.assertEqual(result["counts"], {"candidate": 1, "related": 1, "review": 1})
        self.assertEqual([m["status"] for m in result["messages"]], ["candidate", "related", "review"])
        self.assertTrue(result["messages"][1]["inbox_ref"].endswith("-8"))
        self.assertNotIn("private body", str(result))
        self.assertEqual(len(self.clients), 1)

    def test_weak_evidence_does_not_count_as_reply(self):
        direct = "In-Reply-To: <a@e.org>\r\n"
        for msg in (
            letter(direct + "Auto-Submitted: auto-replied\r\n"),
            letter(direct + "List-Id: <list@example.org>\r\n"),
            letter(direct + "Message-ID: <a@e.org>\r\n"),
            letter(direct + "Content-Type: multipart/report; report-type=delivery-status\r\n"),
            letter(direct, sender="other@example.org"),
            letter(direct, day=2),
            letter("References: <a@e.org>\r\n"),
            letter("In-Reply-To: <a@e.org> <z@e.org>\r\n"),
        ):
            self.inbox[3] = msg
            self.assertEqual(mail.pending_replies()["messages"][0]["status"], "review")

    def test_recipient_filter_groups_and_time_boundary(self):
        self.sent[1] = outgoing("a", day=1, to="Alex <alex@example.org>, b@example.org")
        self.sent[2] = outgoing("old", day=1)
        self.sent[2].received = date(2026, 8, 31)
        self.inbox[5] = letter("In-Reply-To: <a@e.org>\r\n")
        self.assertEqual(mail.pending_replies()["counts"]["review"], 1)
        self.assertEqual(mail.pending_replies(recipient="ALEX")["counts"]["related"], 1)
        self.assertEqual(mail.pending_replies(recipient="b@example.org")["counts"]["review"], 1)
        self.assertEqual(mail.pending_replies(recipient="none")["messages"], [])
        self.assertEqual(mail.pending_replies(days=1)["messages"], [])

    def test_incomplete_headers_duplicates_and_missing_id(self):
        self.sent[2] = outgoing("a")
        self.sent[3] = letter("To: alex@example.org\r\n")
        self.inbox[1] = letter("In-Reply-To: <a@e.org>\r\n")
        self.inbox[2] = letter("References: broken\r\n")
        result = mail.pending_replies()
        self.assertTrue(result["partial"])
        self.assertEqual(result["folders"][1]["missing"], 1)
        self.assertEqual(result["counts"]["review"], 3)
        limited = mail.pending_replies(limit=1)
        self.assertTrue(limited["folders"][0]["older_unchecked"])
        self.assertTrue(limited["partial"])

    def test_invalid_input_and_unavailable_sent(self):
        for bad in ({"limit": True}, {"limit": 201}, {"days": 91}, {"days": 0}, {"recipient": " "}):
            self.assertFalse(mail_server.pending_replies(**bad)["ok"])
        self.login.assert_not_called()
        with patch.object(mail, "_folders", return_value=[]):
            self.assertFalse(mail_server.pending_replies()["ok"])
