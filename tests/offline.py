"""Run a real CLI or stdio entry point against the in-memory mailbox."""

import base64
import os
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, literal, sample, sample_box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import netease as mail


def main():
    box = sample_box()
    demo = mail.mail_accounts
    accounts = {
        "a" * 16: demo.Account("demo@163.com", "test-only"),
        "b" * 16: demo.Account("demo@126.com", "test-only"),
    }
    summaries = [
        demo.AccountSummary(key, item.email, item.profile, item.email == "demo@163.com")
        for key, item in accounts.items()
    ]
    box[7] = sample("周报", "请于下周五 17 点前提交周报。无需回复本邮件。")
    notice = box[9]
    notice.header = b"Message-ID: <inbox-9@example.org>\r\n" + notice.header
    box[7].header = b"Message-ID: <inbox-7@example.org>\r\nIn-Reply-To: <demo-9@example.org>\r\n" + box[7].header
    box[1].header = b"Message-ID: <inbox-1@example.org>\r\n" + box[1].header
    content = base64.b64encode("模拟附件：请于周五前提交项目报告。".encode())
    notice.structure = (
        notice.structure.replace(b"12582912", str(len(content)).encode())
        .replace(literal("合同.pdf".encode()), literal("提交说明.txt".encode()))
        .replace(b'"application" "pdf"', b'"application" "octet-stream"')
    )
    notice.sections[b"2"] = content
    sent = sample_box()
    for uid, message in sent.items():
        message.header = (
            f"Message-ID: <demo-{uid}@example.org>\r\nTo: test@example.org\r\n".encode()
            + message.header.replace(b"test@example.org", b"demo@163.com")
        )
    sent[9].received = date(2026, 9, 1)
    sent[9].header = b"In-Reply-To: <inbox-1@example.org>\r\n" + sent[9].header
    box[1].received = date(2026, 8, 31)

    def connect(host, *args, **kwargs):
        if host == "imap.126.com":
            return Server({9: sample("课程安排", "周五下午上课。请回信确认是否参加。", received=date(2026, 9, 3))})
        return Server(box, sent_box=sent)

    with (
        patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="1"),
        patch.object(mail, "date", wraps=date) as clock,
        patch.object(mail, "credentials", return_value=("demo@163.com", "test-only")),
        patch.object(demo, "list_accounts", return_value=summaries),
        patch.object(demo, "get_account", side_effect=lambda key, target: accounts[key]),
        patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect),
    ):
        clock.today.return_value = date(2026, 9, 2)
        if sys.argv[1:] == ["organizer"]:
            import attachment_manager

            attachment_manager.main()
        elif sys.argv[1:] == ["mcp"]:
            import mail_server

            mail_server.enable_incoming()
            mail_server.enable_multi_account()
            mail_server.server.run(transport="stdio")
        else:
            return mail.main()


if __name__ == "__main__":
    sys.exit(main())
