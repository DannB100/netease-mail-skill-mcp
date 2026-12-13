"""Run a real CLI or stdio entry point against the in-memory mailbox."""

import sys
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"))
import netease as mail


def main():
    with (
        patch.object(mail, "credentials", return_value=("demo@163.com", "test-only")),
        patch.object(mail.imaplib, "IMAP4_SSL", side_effect=lambda *args, **kwargs: Server()),
    ):
        if sys.argv[1:] == ["mcp"]:
            import mail_server

            mail_server.server.run(transport="stdio")
        else:
            return mail.main()


if __name__ == "__main__":
    sys.exit(main())
