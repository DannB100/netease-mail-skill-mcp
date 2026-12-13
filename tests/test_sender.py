"""SMTP tests use a stub transport and a temporary confirmation directory."""

import asyncio
import os
import smtplib
import ssl
import sys
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import mail_sender as sender
import mail_server
import netease as mail


class SenderTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=tmp))
        self.login = self.enterContext(
            patch.object(mail, "credentials", return_value=("student@stu.shmtu.edu.cn", "test-only"))
        )
        self.connect = self.enterContext(patch.object(smtplib, "SMTP_SSL"))
        self.smtp = self.connect.return_value
        self.smtp.mail.return_value = self.smtp.rcpt.return_value = self.smtp.data.return_value = (
            250,
            b"OK",
        )
        self.fields = {
            "to": ["first@example.com"],
            "cc": ["cc@example.org"],
            "bcc": ["hidden@example.org"],
            "subject": "内容测试",
            "body": "你好，世界！\n第二行",
        }

    def preview(self):
        result = mail_server.preview_mail(**self.fields)
        self.assertTrue(result["ok"], result)
        self.connect.assert_not_called()
        return result["confirmation"]

    def test_auth_without_delivery(self):
        self.assertTrue(mail_server.check_smtp()["ok"])
        self.assertEqual(self.connect.call_args.args, ("smtphz.qiye.163.com", 994))
        context = self.connect.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.smtp.login.assert_called_once_with(*self.login.return_value)
        self.smtp.mail.assert_not_called()

    def test_chinese_and_envelope_once(self):
        token = self.preview()
        response = mail_server.send_mail(**self.fields, confirmation=token)
        self.assertTrue(response["accepted"])
        self.assertEqual(response["recipient_count"], 3)
        self.smtp.rcpt.assert_any_call("hidden@example.org")
        msg = BytesParser(policy=policy.default).parsebytes(self.smtp.data.call_args.args[0])
        self.assertEqual(msg["Message-ID"], response["message_id"])
        self.assertEqual(msg["Subject"], self.fields["subject"])
        self.assertEqual(msg.get_content().splitlines(), self.fields["body"].splitlines())
        self.assertNotIn("Bcc", msg)
        self.assertNotIn("hidden@example.org", str(msg))
        self.assertFalse(mail_server.send_mail(**self.fields, confirmation=token)["ok"])
        self.smtp.data.assert_called_once()

    def test_changed_preview_or_sender(self):
        token = self.preview()
        for change in (
            {"to": ["other@example.com"]},
            {"cc": []},
            {"bcc": []},
            {"subject": "changed"},
            {"body": "changed"},
        ):
            self.assertFalse(mail_server.send_mail(**(self.fields | change), confirmation=token)["ok"])
        self.login.return_value = ("other@stu.shmtu.edu.cn", "test-only")
        self.assertFalse(mail_server.send_mail(**self.fields, confirmation=token)["ok"])
        self.connect.assert_not_called()

    def test_expiry(self):
        token = self.preview()
        with patch.object(sender.time, "time", return_value=sender.time.time() + 620):
            self.assertFalse(mail_server.send_mail(**self.fields, confirmation=token)["ok"])
        self.connect.assert_not_called()

    def test_bad_inputs(self):
        for change in (
            {"subject": "ok\r\nBcc: abuse@example.org"},
            {"to": ["first@example.com,other@example.org"]},
            {"to": ["\nuser@example.org"]},
            {"to": []},
            {"cc": self.fields["to"]},
            {"body": " "},
            {"bcc": "not-a-list"},
            {"to": ["x@localhost"]},
        ):
            self.assertFalse(mail_server.preview_mail(**(self.fields | change))["ok"])
        self.login.return_value = ("student@163.com", "test-only")
        self.assertFalse(mail_server.check_smtp()["ok"])
        self.connect.assert_not_called()

    def test_rejected_recipient_aborts_all(self):
        self.smtp.rcpt.side_effect = [(250, b"ok"), (550, b"no")]
        result = mail_server.send_mail(**self.fields, confirmation=self.preview())
        self.assertFalse(result["ok"])
        self.smtp.data.assert_not_called()

    def test_auth_redaction(self):
        self.smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"test-only")
        response = mail_server.check_smtp()
        self.assertFalse(response["ok"])
        self.assertNotIn("test-only", str(response))

    def test_no_retry_on_disconnect(self):
        token = self.preview()
        self.smtp.data.side_effect = smtplib.SMTPServerDisconnected("test-only")
        response = mail_server.send_mail(**self.fields, confirmation=token)
        self.assertIn("结果未知", response["error"])
        self.assertNotIn("test-only", str(response))
        self.assertFalse(mail_server.send_mail(**self.fields, confirmation=token)["ok"])
        self.smtp.data.assert_called_once()

    def test_quit_failure_after_success(self):
        self.smtp.quit.side_effect = smtplib.SMTPServerDisconnected()
        self.assertTrue(mail_server.send_mail(**self.fields, confirmation=self.preview())["accepted"])

    def test_opt_in_mcp(self):
        async def exercise():
            params = StdioServerParameters(
                command=sys.executable, args=[str(SCRIPTS / "mail_server.py"), "--enable-send"]
            )
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                tools = {t.name: t for t in (await session.list_tools()).tools}
                self.assertTrue(tools["check_smtp"].annotations.readOnlyHint)
                self.assertFalse(tools["send_mail"].annotations.readOnlyHint)
                self.assertEqual(tools["preview_mail"].annotations.openWorldHint, False)
                self.assertIn("confirmation", tools["send_mail"].inputSchema["required"])

        asyncio.run(exercise())
