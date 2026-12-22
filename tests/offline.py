"""Run a real CLI or stdio entry point against the in-memory mailbox."""

import base64
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, literal, sample, sample_box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import netease as mail


def main():
    long_demo = sys.argv[1:2] == ["--long-demo"]
    if long_demo:
        del sys.argv[1]
    sandbox_modes = (["organizer-sandbox"], ["organizer-check"], ["mcp-organizer-sandbox"])
    if sys.argv[1:] in sandbox_modes and mail.mail_sender.read_only():
        # Explicitly read-only invocations, even against fake data, must never enable writes.
        print("当前为全局只读模式，请使用 organizer 演练清单；未创建下载目录。", file=sys.stderr)
        return 2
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
    def demo_file(message, name, data):
        encoded = base64.b64encode(data)
        mime = {".txt": b"plain", ".md": b"markdown", ".csv": b"csv"}[Path(name).suffix]
        message.structure = (
            message.structure.replace(b"12582912", str(len(encoded)).encode())
            .replace(literal("合同.pdf".encode()), literal(name.encode()))
            .replace(b'"application" "pdf"', b'"text" "' + mime + b'"')
            .replace(b' NIL ("attachment"', b' 1 NIL ("attachment"')
        )
        message.sections[b"2"] = encoded
        message.size = len(message.header) + sum(map(len, message.sections.values()))
        return message

    # The generic fake inbox advertises a large PDF with no payload so tests
    # catch accidental downloads. Every selectable demo item needs real bytes.
    demo_file(notice, "提交说明.txt", "模拟附件：请于周五前提交项目报告。".encode())
    demo_file(box[7], "周报模板.md", "# 本周进展\n\n- 已完成\n- 下周计划".encode())
    demo_file(box[1], "提交说明.txt", "模拟附件：请核对合同交付日期。".encode())
    course = "周五下午上课。请回信确认是否参加。"
    if long_demo:
        # Reproducible late request in a synthetic course notice. No personal mail needed.
        course = (
            "本周的摄影课改到室外。集合地点改为图书馆南门。\n"
            + "".join(f"练习 {i}。观察不同角度的光线，记录画面中高光和阴影的变化，比较两次构图的差别。\n"
                      for i in range(1, 81))
            + "请在周四 18:00 前回复确认是否参加。"
        )
    second = demo_file(sample("课程安排", course, received=date(2026, 9, 3)),
                       "课程安排.csv", "日期,地点\n周五,模拟教室".encode())
    second.header = b"Message-ID: <course-9@example.org>\r\n" + second.header
    sent = sample_box()
    for uid, message in sent.items():
        demo_file(message, "已发说明.txt", f"模拟附件：第 {uid} 份说明。".encode())
        message.header = (
            f"Message-ID: <demo-{uid}@example.org>\r\nTo: test@example.org\r\n".encode()
            + message.header.replace(b"test@example.org", b"demo@163.com")
        )
    sent[9].received = date(2026, 9, 1)
    sent[9].header = b"In-Reply-To: <inbox-1@example.org>\r\n" + sent[9].header
    box[1].received = date(2026, 8, 31)

    def connect(host, *args, **kwargs):
        if host == "imap.126.com":
            return Server({9: second})
        return Server(box, sent_box=sent)

    with (
        patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="1"),
        patch.object(mail, "date", wraps=date) as clock,
        patch.object(mail, "credentials", return_value=("demo@163.com", "test-only")),
        patch.object(demo, "list_accounts", return_value=summaries),
        patch.object(demo, "get_account", side_effect=lambda key, target: accounts[key]),
        patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect),
        patch.object(mail.mail_sender.smtplib, "SMTP_SSL", side_effect=AssertionError("no SMTP in offline mode")),
        patch.object(mail.mail_sender.smtplib, "SMTP", side_effect=AssertionError("no SMTP in offline mode")),
    ):
        clock.today.return_value = date(2026, 9, 2)
        if sys.argv[1:] == ["organizer"]:
            import attachment_manager

            attachment_manager.main(offline=True)
        elif sys.argv[1:] in (["organizer-sandbox"], ["organizer-check"]):
            import attachment_manager as organizer

            # Permit disk writes only in this explicitly synthetic mode; no live account or transport.
            with tempfile.TemporaryDirectory(prefix="网易邮箱 离线演练 ") as tmp, patch.dict(
                os.environ, NETEASE_MAIL_READ_ONLY="0"
            ):
                if sys.argv[1] == "organizer-sandbox":
                    organizer.main(demo_directory=tmp)
                else:
                    import json

                    page = organizer.scan("", "", False, "", account="demo@126.com", name="课程", kind="csv",
                                          since="2026-09-03", before="2026-09-04", max_kib="1")
                    result = mail.download_attachments([r["selection"] for r in page["rows"]], tmp,
                                                       account=page["account"])
                    rows = [{"original": r["name"], "saved_name": Path(r["saved_as"]).name,
                             "content_ok": Path(r["saved_as"]).read_text("utf-8") == "日期,地点\n周五,模拟教室"}
                            for r in result["results"] if r["ok"]]
                    sys.stdout.reconfigure(encoding="utf-8")
                    print(json.dumps({"simulation": True, "account": page["account"], "saved": result["saved"],
                                      "failed": result["failed"], "files": rows}, ensure_ascii=False))
                    return 0 if result["saved"] == 1 and rows[0]["content_ok"] else 1
        elif sys.argv[1:] == ["mcp-organizer-sandbox"]:
            import mail_server

            # Stdio integration fixture: only in-memory mail and a disposable download directory.
            with tempfile.TemporaryDirectory(prefix="网易 MCP 模拟 ") as tmp, patch.dict(
                os.environ, NETEASE_MAIL_READ_ONLY="0"
            ):
                mail_server.enable_multi_account()
                mail_server.enable_incoming(tmp)
                mail_server.enable_account_attachments(downloads=True)
                mail_server.server.run(transport="stdio")
        elif sys.argv[1:] == ["mcp"]:
            import mail_server

            mail_server.enable_incoming()
            mail_server.enable_multi_account()
            mail_server.enable_account_attachments()
            mail_server.server.run(transport="stdio")
        else:
            return mail.main()


if __name__ == "__main__":
    sys.exit(main())
