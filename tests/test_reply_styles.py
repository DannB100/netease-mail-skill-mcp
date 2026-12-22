"""Offline unittest suite for draft_reply styles using fake_imap and mocked transports."""

import os
import smtplib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, sample

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import netease as mail

STYLES = ("formal", "concise", "polite")


def threaded(uid, msg):
    msg.header = (
        f"Message-ID: <m{uid}@example.org>\r\n".encode()
        + b"References: <root@example.org>\r\n <prior@example.org>\r\n"
        + b"Reply-To: untrusted@example.org\r\nCc: another@example.org\r\n"
        + msg.header
    )
    return msg


class ReplyStyleTests(unittest.TestCase):
    def setUp(self):
        self.appdata = Path(self.enterContext(tempfile.TemporaryDirectory())) / "appdata"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.appdata)))
        self.login = self.enterContext(
            patch.object(mail, "credentials", return_value=("student@stu.shmtu.edu.cn", "test-only"))
        )
        self.enterContext(patch.object(mail.win32cred, "CredRead", side_effect=AssertionError("禁止读取真实凭据")))
        self.enterContext(
            patch.object(mail.win32cred, "CredEnumerate", side_effect=AssertionError("禁止读取真实凭据"))
        )
        self.smtp = self.enterContext(patch.object(smtplib, "SMTP_SSL"))
        self.append = self.enterContext(patch.object(mail.imaplib.IMAP4, "append"))
        self.approve = self.enterContext(
            patch.object(mail.mail_sender, "approve", side_effect=AssertionError("草稿不应触发发信确认"))
        )
        self.box = {
            3: threaded(3, sample("实验报告提交", "请于 2026-09-10 18:00 前提交实验报告。")),
            4: threaded(4, sample("课程通知", "明天上课地点调整，请知悉。")),
            5: threaded(5, sample("登录验证码", "您的登录验证码为 654321，5 分钟内有效。")),
        }
        self.peers = []
        self.imap = self.enterContext(
            patch.object(mail.imaplib, "IMAP4_SSL", side_effect=lambda *a, **kw: self._connect())
        )
        self.refs = {int(m["ref"].split("-")[1]): m["ref"] for m in mail.search()["messages"]}

    def _connect(self):
        client = Server(self.box)
        self.peers.append(client)
        return client

    def assert_no_save_or_send(self):
        self.append.assert_not_called()
        self.smtp.assert_not_called()
        self.approve.assert_not_called()
        self.assertFalse(list(self.appdata.rglob("*.ticket")))
        for peer in self.peers:
            self.assertFalse(peer.failures)
            self.assertFalse(any(cmd.startswith(b"APPEND") for cmd in peer.commands))

    def test_styles_default_distinct_deadline_and_invariant_fields(self):
        ref = self.refs[3]
        expected_meta = {
            "sender": "student@stu.shmtu.edu.cn",
            "to": ["test@example.org"],
            "subject": "Re: 实验报告提交",
            "reply_ref": ref,
            "reply_folder": "INBOX",
        }
        default_res = mail.run(mail.draft_reply, ref=ref)
        self.assertTrue(default_res["ok"], default_res)
        self.assertEqual(default_res["style"], "polite")

        results = {style: mail.run(mail.draft_reply, ref=ref, style=style) for style in STYLES}
        self.assertEqual(default_res["draft"], results["polite"]["draft"])

        bodies = set()
        for style, res in results.items():
            self.assertTrue(res["ok"], (style, res))
            self.assertEqual(res["style"], style)
            self.assertFalse(res["saved"] or res["sent"])
            self.assertTrue(res["threaded"] and res["reply_to_ignored"])
            self.assertEqual([d["mention"] for d in res["deadlines"]], ["2026-09-10 18:00"])
            draft = res["draft"]
            self.assertEqual(set(draft), {*expected_meta, "body"})
            self.assertEqual({k: draft[k] for k in expected_meta}, expected_meta)
            self.assertIn("2026-09-10 18:00", draft["body"])
            bodies.add(draft["body"])
        self.assertEqual(len(bodies), 3)

        notice_res = [mail.run(mail.draft_reply, ref=self.refs[4], style=s) for s in STYLES]
        for style, res in zip(STYLES, notice_res):
            self.assertTrue(res["ok"], (style, res))
            self.assertTrue(res["draft"]["body"].strip())
        self.assertEqual(len({res["draft"]["body"] for res in notice_res}), 3)
        self.assert_no_save_or_send()

    def test_html_quoted_requests_do_not_change_new_draft(self):
        self.box[3] = threaded(3, sample(
            "Re[2]: 会议邀请", "", "<blockquote>请于周五前回复会议邀请。</blockquote>"
            "<div>Please don’t reply to this email.</div>"
        ))
        result = mail.draft_reply(self.refs[3])
        self.assertFalse(result["todos"] or result["deadlines"])
        self.assertIn("无需回复", str(result["review_notes"]))
        self.assertNotIn("周五", result["draft"]["body"])
        self.assertNotIn("邀请", result["draft"]["body"])
        self.assert_no_save_or_send()

    def test_unknown_style_rejected_without_network(self):
        ref = self.refs[3]
        self.imap.reset_mock()
        for bad in ("casual", "urgent", "", 123):
            res = mail.run(mail.draft_reply, ref=ref, style=bad)
            self.assertFalse(res["ok"], (bad, res))
            self.assertNotIn("draft", res)
        self.imap.assert_not_called()
        self.assert_no_save_or_send()

    def test_verification_code_blocked_for_all_styles(self):
        ref = self.refs[5]
        for kwargs in ({}, *({"style": style} for style in STYLES)):
            res = mail.run(mail.draft_reply, ref=ref, **kwargs)
            self.assertFalse(res["ok"], (kwargs, res))
            self.assertNotIn("draft", res)
            self.assertNotIn("654321", str(res))
        self.assert_no_save_or_send()


if __name__ == "__main__":
    unittest.main()
