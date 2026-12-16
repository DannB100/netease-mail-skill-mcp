"""Run a real CLI or stdio entry point against the in-memory mailbox."""

import base64
import os
import sys
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, literal, sample, sample_box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import netease as mail


def main():
    box = sample_box()
    box[7] = sample("周报", "请于下周五 17 点前提交周报。无需回复本邮件。")
    notice = box[9]
    notice.header = b"Message-ID: <demo-9@example.org>\r\n" + notice.header
    box[7].header = b"In-Reply-To: <demo-9@example.org>\r\n" + box[7].header
    content = base64.b64encode("模拟附件：请于周五前提交项目报告。".encode())
    notice.structure = (
        notice.structure.replace(b"12582912", str(len(content)).encode())
        .replace(literal("合同.pdf".encode()), literal("提交说明.txt".encode()))
        .replace(b'"application" "pdf"', b'"application" "octet-stream"')
    )
    notice.sections[b"2"] = content
    with (
        patch.dict(os.environ, NETEASE_MAIL_READ_ONLY="1"),
        patch.object(mail, "credentials", return_value=("demo@163.com", "test-only")),
        patch.object(mail.imaplib, "IMAP4_SSL", side_effect=lambda *args, **kwargs: Server(box)),
    ):
        if sys.argv[1:] == ["mcp"]:
            import mail_server

            mail_server.enable_incoming()
            mail_server.server.run(transport="stdio")
        else:
            return mail.main()


if __name__ == "__main__":
    sys.exit(main())
