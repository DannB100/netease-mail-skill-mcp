"""Offline unittest suite for multi-account read-only search and account reads."""

import imaplib
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fake_imap import Server, sample

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import mail_accounts
import netease as mail

SECRET_163 = "FAKE-AUTH-CODE-163-ONLY"
SECRET_126 = "FAKE-AUTH-CODE-126-ONLY"
SECRET_YEAH = "FAKE-AUTH-CODE-YEAH-ONLY"


class AuthFailServer(Server):
    """Fake IMAP server whose LOGIN error embeds the secret to verify redaction."""

    def login(self, user, password):
        raise imaplib.IMAP4.error(f"NO LOGIN failed for {user} secret={password}")


class MultiAccountSearchTests(unittest.TestCase):
    def setUp(self):
        self.secrets = (SECRET_163, SECRET_126, SECRET_YEAH)
        self.accounts_by_email = {
            "demo@163.com": mail_accounts.Account("demo@163.com", SECRET_163, "auto"),
            "demo@126.com": mail_accounts.Account("demo@126.com", SECRET_126, "auto"),
            "demo@yeah.net": mail_accounts.Account("demo@yeah.net", SECRET_YEAH, "auto"),
        }
        self.summaries = [
            mail_accounts.AccountSummary(
                mail_accounts._account_id("demo@163.com"), "demo@163.com", "auto", is_default=True
            ),
            mail_accounts.AccountSummary(
                mail_accounts._account_id("demo@126.com"), "demo@126.com", "auto", is_default=False
            ),
            mail_accounts.AccountSummary(
                mail_accounts._account_id("demo@yeah.net"), "demo@yeah.net", "auto", is_default=False
            ),
        ]
        self.accounts_by_id = {
            item.account_id: self.accounts_by_email[item.email] for item in self.summaries
        }
        # All mailboxes share UIDVALIDITY=321 and overlapping UIDs (7, 9) to test ref scoping.
        self.boxes = {
            "imap.163.com": {
                1: sample("163 早期通知", "demo@163.com 最早的邮件内容。"),
                7: sample("163 共享编号邮件", "这是 demo@163.com 的 UID 7 专属正文。"),
                9: sample("163 最新周报", "这是 demo@163.com 的 UID 9 最新周报。"),
            },
            "imap.126.com": {
                1: sample("126 早期通知", "demo@126.com 最早的邮件内容。"),
                7: sample("126 共享编号邮件", "这是 demo@126.com 的 UID 7 专属正文。"),
                9: sample("126 最新合同", "这是 demo@126.com 的 UID 9 最新合同。"),
            },
            "imap.yeah.net": {
                7: sample("yeah 共享编号邮件", "这是 demo@yeah.net 的 UID 7 专属正文。"),
            },
        }
        self.host_errors = {}
        self.servers = []

        def connect(host, port, ssl_context, timeout):
            self.assertEqual(port, 993)
            self.assertIn(host, self.boxes)
            failure = self.host_errors.get(host)
            if failure == "auth":
                client = AuthFailServer(self.boxes[host], epoch=321)
                self.servers.append((host, client))
                return client
            if isinstance(failure, Exception):
                raise failure
            client = Server(self.boxes[host], epoch=321)
            self.servers.append((host, client))
            return client

        def fake_list_accounts(target=mail.TARGET):
            return list(self.summaries)

        def fake_get_account(account_id, target=mail.TARGET):
            if account_id not in self.accounts_by_id:
                raise mail.MailError("未找到该已保存账号。")
            return self.accounts_by_id[account_id]

        def fake_credentials(target=mail.TARGET):
            return self.accounts_by_email["demo@163.com"]

        def block_wincred(*args, **kwargs):
            raise AssertionError("offline tests must not touch Windows Credential Manager")

        self.enterContext(patch.object(mail.imaplib, "IMAP4_SSL", side_effect=connect))
        self.enterContext(patch.object(mail_accounts, "list_accounts", side_effect=fake_list_accounts))
        self.enterContext(patch.object(mail_accounts, "get_account", side_effect=fake_get_account))
        self.enterContext(patch.object(mail_accounts, "credentials", side_effect=fake_credentials))
        self.enterContext(patch.object(mail, "credentials", side_effect=fake_credentials))
        for attr in ("_read_raw", "_enum_v2", "_write_raw", "_delete_raw"):
            self.enterContext(patch.object(mail_accounts, attr, side_effect=block_wincred))

    def tearDown(self):
        for _, client in self.servers:
            self.assertEqual(client.failures, [])

    def assert_no_secrets(self, *values):
        rendered = repr(values)
        for secret in self.secrets:
            self.assertNotIn(secret, rendered)

    def assert_readonly(self):
        write_verbs = (
            b"STORE",
            b"APPEND",
            b"EXPUNGE",
            b"COPY",
            b"MOVE",
            b"CREATE",
            b"DELETE",
            b"RENAME",
        )
        for _, client in self.servers:
            self.assertEqual(client.failures, [])
            if not isinstance(client, AuthFailServer):
                self.assertIn(b"EXAMINE INBOX", client.commands)
            self.assertFalse(any(cmd.startswith(b"SELECT ") for cmd in client.commands))
            for cmd in client.commands:
                parts = cmd.split(b" ", 2)
                verb = parts[1] if parts[0] == b"UID" and len(parts) > 1 else parts[0]
                self.assertNotIn(verb, write_verbs, cmd)
                if verb == b"FETCH":
                    self.assertTrue(
                        b"BODY.PEEK[" in cmd or cmd.endswith(b"(UID BODYSTRUCTURE)"),
                        cmd,
                    )
                    self.assertNotIn(b"BODY.PEEK[]", cmd)
            # Never download attachment section 2.
            self.assertFalse(any(section == b"2" for _, section in client.requests))

    def test_search_accounts_same_uid_distinct_refs_and_read(self):
        result = mail.run(
            mail.search_accounts,
            accounts=["demo@163.com", "demo@126.com"],
            limit=2,
        )
        self.assertTrue(result["ok"], result)
        self.assertIsInstance(result["partial"], bool)
        self.assert_no_secrets(result)

        status_by_account = {item["account"]: item for item in result["accounts"]}
        self.assertEqual(set(status_by_account), {"demo@163.com", "demo@126.com"})
        for account_name, status in status_by_account.items():
            self.assertTrue(status["ok"], account_name)
            self.assertIn("next_cursor", status)
            self.assertTrue(status["next_cursor"])

        rows_163 = [m for m in result["messages"] if m["account"] == "demo@163.com"]
        rows_126 = [m for m in result["messages"] if m["account"] == "demo@126.com"]
        self.assertEqual(len(rows_163), 2)
        self.assertEqual(len(rows_126), 2)
        self.assertEqual(len(result["messages"]), 4)

        # Same UID (7) and same UIDVALIDITY (321) across two accounts must produce distinct refs.
        row_163_uid7 = next(m for m in rows_163 if m["subject"] == "163 共享编号邮件")
        row_126_uid7 = next(m for m in rows_126 if m["subject"] == "126 共享编号邮件")
        self.assertTrue(row_163_uid7["ref"].endswith("-7"))
        self.assertTrue(row_126_uid7["ref"].endswith("-7"))
        self.assertNotEqual(row_163_uid7["ref"], row_126_uid7["ref"])

        # Each account connected to its own host and authenticated as itself.
        logins = {
            host: [cmd for cmd in client.commands if cmd.startswith(b"LOGIN ")]
            for host, client in self.servers
        }
        self.assertTrue(any(b"demo@163.com" in cmd for cmd in logins["imap.163.com"]))
        self.assertTrue(any(b"demo@126.com" in cmd for cmd in logins["imap.126.com"]))

        # Reading each ref under its owning account returns the matching account's message.
        read_163 = mail.run(mail.read_account, account="demo@163.com", ref=row_163_uid7["ref"])
        read_126 = mail.run(mail.read_account, account="demo@126.com", ref=row_126_uid7["ref"])
        self.assertTrue(read_163["ok"], read_163)
        self.assertTrue(read_126["ok"], read_126)
        self.assertEqual(read_163["ref"], row_163_uid7["ref"])
        self.assertEqual(read_126["ref"], row_126_uid7["ref"])
        self.assertIn("demo@163.com 的 UID 7 专属正文", read_163["body"])
        self.assertIn("demo@126.com 的 UID 7 专属正文", read_126["body"])
        self.assert_no_secrets(read_163, read_126)
        self.assert_readonly()

    def test_all_accounts_search_and_per_account_limit(self):
        complete = mail.run(mail.search_accounts, all_accounts=True, limit=5)
        self.assertTrue(complete["ok"], complete)
        self.assertFalse(complete["partial"])
        self.assert_no_secrets(complete)

        status_by_account = {item["account"]: item for item in complete["accounts"]}
        self.assertEqual(set(status_by_account), {"demo@163.com", "demo@126.com", "demo@yeah.net"})
        for status in status_by_account.values():
            self.assertTrue(status["ok"], status)
            self.assertIsNone(status["next_cursor"])

        self.assertEqual(len(complete["messages"]), 7)
        uid7_refs = {m["ref"] for m in complete["messages"] if m["ref"].endswith("-7")}
        self.assertEqual(len(uid7_refs), 3)

        # With limit=2 per account, larger mailboxes paginate while smaller ones finish.
        paged = mail.run(mail.search_accounts, all_accounts=True, limit=2)
        self.assertTrue(paged["ok"], paged)
        paged_status = {item["account"]: item for item in paged["accounts"]}
        self.assertTrue(paged_status["demo@163.com"]["next_cursor"])
        self.assertTrue(paged_status["demo@126.com"]["next_cursor"])
        self.assertIsNone(paged_status["demo@yeah.net"]["next_cursor"])
        counts = {
            acct: sum(1 for m in paged["messages"] if m["account"] == acct)
            for acct in ("demo@163.com", "demo@126.com", "demo@yeah.net")
        }
        self.assertEqual(counts, {"demo@163.com": 2, "demo@126.com": 2, "demo@yeah.net": 1})
        self.assert_no_secrets(paged)
        self.assert_readonly()

    def test_cross_account_read_and_invalid_read_rejected(self):
        found = mail.run(
            mail.search_accounts,
            accounts=["demo@163.com", "demo@126.com"],
            limit=2,
        )
        self.assertTrue(found["ok"], found)
        ref_163 = next(
            m["ref"] for m in found["messages"] if m["account"] == "demo@163.com" and m["ref"].endswith("-7")
        )
        ref_126 = next(
            m["ref"] for m in found["messages"] if m["account"] == "demo@126.com" and m["ref"].endswith("-7")
        )

        # Using one account's ref against another account must fail without exposing either body.
        wrong_126 = mail.run(mail.read_account, account="demo@126.com", ref=ref_163)
        wrong_163 = mail.run(mail.read_account, account="demo@163.com", ref=ref_126)
        for bad in (wrong_126, wrong_163):
            self.assertFalse(bad["ok"], bad)
            self.assertTrue(bad.get("error"))
            self.assertNotIn("UID 7 专属正文", repr(bad))

        # Unknown account and malformed ref fail before connecting to IMAP.
        before = len(self.servers)
        unknown = mail.run(mail.read_account, account="unknown@163.com", ref=ref_163)
        malformed = mail.run(mail.read_account, account="demo@163.com", ref="not-a-valid-ref")
        self.assertFalse(unknown["ok"], unknown)
        self.assertTrue(unknown.get("error"))
        self.assertFalse(malformed["ok"], malformed)
        self.assertTrue(malformed.get("error"))
        self.assertEqual(len(self.servers), before)

        self.assert_no_secrets(wrong_126, wrong_163, unknown, malformed)
        self.assert_readonly()

    def test_single_account_failure_isolated_without_leaking_secrets(self):
        # Auth failure on demo@126.com must not break demo@163.com or echo the auth code.
        self.host_errors["imap.126.com"] = "auth"
        auth_partial = mail.run(
            mail.search_accounts,
            accounts=["demo@163.com", "demo@126.com"],
            limit=2,
        )
        self.assertTrue(auth_partial["ok"], auth_partial)
        self.assertTrue(auth_partial["partial"])
        self.assertEqual(len(auth_partial["messages"]), 2)
        self.assertTrue(all(m["account"] == "demo@163.com" for m in auth_partial["messages"]))

        statuses = {item["account"]: item for item in auth_partial["accounts"]}
        self.assertTrue(statuses["demo@163.com"]["ok"])
        self.assertTrue(statuses["demo@163.com"]["next_cursor"])
        self.assertFalse(statuses["demo@126.com"]["ok"])
        self.assertTrue(statuses["demo@126.com"].get("error"))
        self.assert_no_secrets(auth_partial)

        # Auth failure during read_account must also hide the raw auth code.
        ref_163 = auth_partial["messages"][0]["ref"]
        failed_read = mail.run(mail.read_account, account="demo@126.com", ref=ref_163)
        self.assertFalse(failed_read["ok"], failed_read)
        self.assertTrue(failed_read.get("error"))
        self.assert_no_secrets(failed_read)

        # Network timeout on one account under all_accounts=True still returns healthy peers.
        self.host_errors["imap.126.com"] = TimeoutError(f"timed out using {SECRET_126}")
        net_partial = mail.run(mail.search_accounts, all_accounts=True, limit=5)
        self.assertTrue(net_partial["ok"], net_partial)
        self.assertTrue(net_partial["partial"])
        net_statuses = {item["account"]: item for item in net_partial["accounts"]}
        self.assertTrue(net_statuses["demo@163.com"]["ok"])
        self.assertTrue(net_statuses["demo@yeah.net"]["ok"])
        self.assertFalse(net_statuses["demo@126.com"]["ok"])
        self.assertTrue(net_statuses["demo@126.com"].get("error"))
        self.assertEqual(
            {m["account"] for m in net_partial["messages"]},
            {"demo@163.com", "demo@yeah.net"},
        )
        self.assertEqual(len(net_partial["messages"]), 4)
        self.assert_no_secrets(net_partial)
        self.assert_readonly()

    def test_missing_scope_and_duplicate_accounts_rejected(self):
        invalid_calls = (
            {},
            {"all_accounts": "false"},
            {"all_accounts": True, "accounts": ["demo@163.com"]},
            {"all_accounts": True, "cursor": "wrong"},
            {"all_accounts": True, "limit": 11},
            {"accounts": ["demo@163.com", "missing@163.com"]},
            {"all_accounts": False},
            {"accounts": []},
            {"accounts": None},
            {"accounts": ["demo@163.com", "demo@163.com"]},
            {"accounts": ["demo@163.com", "DEMO@163.com"]},
            {"accounts": ["demo@163.com", " demo@163.com "]},
        )
        for kwargs in invalid_calls:
            with self.subTest(kwargs=kwargs):
                result = mail.run(mail.search_accounts, **kwargs)
                self.assertFalse(result["ok"], result)
                self.assertTrue(result.get("error"))
                self.assert_no_secrets(result)
        self.assertEqual(self.servers, [])

        # all_accounts=True with no saved accounts fails cleanly without connecting.
        self.summaries = []
        self.accounts_by_id = {}
        empty = mail.run(mail.search_accounts, all_accounts=True, limit=2)
        self.assertFalse(empty["ok"], empty)
        self.assertTrue(empty.get("error"))
        self.assertEqual(self.servers, [])
        self.assert_no_secrets(empty)

    def test_digest_merges_by_priority_then_time_and_redacts_before_merge(self):
        self.boxes["imap.163.com"] = {
            9: sample("周报", "请在周五前提交。", received=date(2026, 9, 1)),
            8: sample("旧通知", "已读", flags=b"\\Seen"),
        }
        self.boxes["imap.126.com"] = {
            9: sample("登录验证码 123456", "654321", received=date(2026, 9, 3)),
            8: sample("标星", "提醒", flags=b"\\Flagged", received=date(2026, 9, 2)),
        }
        params = dict(accounts=["demo@163.com", "demo@126.com"], unread=True)
        with patch("smtplib.SMTP_SSL") as smtp, patch.object(mail, "credentials") as default:
            by_time = mail.run(mail.digest_accounts, **params)
            page = mail.run(mail.digest_accounts, priority_first=True, **params)
            smtp.assert_not_called()
            default.assert_not_called()
        self.assertTrue(page["ok"], page)
        self.assertFalse(page["partial"])
        self.assertEqual(page["count"], 3)
        self.assertEqual(page["priority_counts"], {"high": 2, "review": 1, "normal": 0, "low": 0})
        self.assertEqual(sum(page["category_counts"].values()), 3)
        self.assertTrue(by_time["messages"][0]["redacted"])
        starred, task, code = page["messages"]
        self.assertEqual(starred["subject"], "标星")
        self.assertEqual(task["account"], "demo@163.com")
        self.assertEqual(task["deadlines"][0]["mention"], "周五")
        self.assertEqual(code["account"], "demo@126.com")
        self.assertTrue(code["redacted"])
        self.assertNotEqual(code["ref"], task["ref"])
        for token in ("123456", "654321"):
            self.assertNotIn(token, str((page, by_time)))
        self.assert_no_secrets(page, by_time)
        self.assert_readonly()

    def test_digest_partial_failures_and_account_specific_cursors(self):
        self.host_errors["imap.126.com"] = "auth"
        self.boxes["imap.yeah.net"][7].structure = b"NIL"
        page = mail.run(mail.digest_accounts, all_accounts=True, limit=1)
        self.assertTrue(page["ok"], page)
        self.assertTrue(page["partial"])
        self.assertEqual((page["count"], page["failed"]), (2, 1))
        self.assertEqual(page["category_counts"]["unreadable"], 1)
        first, failed, broken = page["accounts"]
        self.assertFalse(failed["ok"])
        self.assertEqual(broken["failed"], 1)
        cursor = first["next_cursor"]
        self.assertTrue(cursor)
        for name in (first["account"], broken["account"]):
            tail = mail.run(mail.digest_accounts, accounts=[name], cursor=cursor, limit=1)
            self.assertEqual(tail["ok"], name == first["account"])
            if tail["ok"]:
                self.assertTrue(tail["messages"][0]["ref"].endswith("-7"))
        self.assert_no_secrets(page)
        self.assert_readonly()

    def test_digest_incomplete_and_empty_mailboxes(self):
        self.boxes["imap.163.com"] = {1: sample("长信", "内容" * 1700)}
        self.boxes["imap.126.com"] = {}
        page = mail.run(mail.digest_accounts, accounts=["demo@126.com", "demo@163.com"], max_segments=1)
        self.assertTrue(page["partial"])
        self.assertEqual(page["accounts"][0]["count"], 0)
        self.assertEqual(page["messages"][0]["priority_reason"], "partial")
        self.host_errors.update({host: TimeoutError() for host in self.boxes})
        failed = mail.run(mail.digest_accounts, all_accounts=True)
        self.assertFalse(failed["ok"])
        self.assertTrue(failed["partial"])
        self.assertEqual(failed["messages"], [])

    def test_segmented_digest_and_draft_keep_second_account_pinned(self):
        message = sample("选课", "内容" * 1750 + "。请在周四前回复。")
        message.header = b"Message-ID: <late@example.org>\r\nReply-To: other@example.org\r\n" + message.header
        self.boxes["imap.126.com"][9] = message
        with (
            patch.object(mail, "credentials", side_effect=AssertionError("no default")) as default,
            patch.object(mail.imaplib.IMAP4, "append") as append,
            patch("smtplib.SMTP_SSL") as smtp,
        ):
            accounts = ["demo@163.com", "demo@126.com"]
            result = mail.digest_accounts(accounts=accounts, limit=1, priority_first=True)
            self.assertFalse(result["partial"])
            self.assertEqual(result["count"], 2)
            selected, other = result["messages"]
            self.assertEqual(selected["account"], accounts[1])
            self.assertEqual(len(selected["segments"]), 2)
            self.assertEqual(selected["reply_signal"]["status"], "requested")
            self.assertFalse(other["segments"])
            self.assertEqual(selected["priority"], "high")
            self.assertEqual(result["priority_counts"]["high"], 1)
            self.assertEqual(result["accounts"][1]["priority_counts"]["high"], 1)
            ref = selected["ref"]
            with patch.dict("os.environ", NETEASE_MAIL_READ_ONLY="1"):
                for style in ("concise", "polite", "formal"):
                    reply = mail.draft_reply(ref, account=" DEMO@126.com ", style=style)
                    fields = reply["draft"]
                    self.assertEqual(reply["account"], accounts[1])
                    self.assertEqual(fields["sender"], accounts[1])
                    self.assertEqual(fields["to"], ["test@example.org"])
                    self.assertEqual(fields["subject"], "Re: 选课")
                    self.assertEqual((fields["reply_ref"], fields["reply_folder"]), (ref, "INBOX"))
                    self.assertTrue(reply["threaded"] and reply["reply_to_ignored"])
                    self.assertIn("周四", fields["body"])
                    self.assertFalse(reply["sent"] or reply["saved"] or reply["partial_message"])
                    self.assert_no_secrets(reply)
            wrong = mail.run(mail.draft_reply, ref=other["ref"], account=selected["account"])
            self.assertFalse(wrong["ok"])
            self.assertEqual(self.servers[-1][1].requests, [])
            self.assertNotIn("draft", wrong)
            default.assert_not_called()
            smtp.assert_not_called()
            append.assert_not_called()
        # The existing write path must not silently use the default mailbox.
        with patch.dict("os.environ", NETEASE_MAIL_READ_ONLY="0"):
            before = len(self.servers)
            self.assertIn("默认账号", mail.run(mail.save_draft, **fields)["error"])
            self.assertEqual(len(self.servers), before)
        self.assert_readonly()

    def test_draft_rejects_changed_unknown_or_ambiguous_account_without_connecting(self):
        ref = "f" * 16 + "-9"
        with patch.object(mail, "credentials") as default:
            for bad in ("", "   ", "not-saved@163.com", True, ["demo@163.com"]):
                self.assertFalse(mail.run(mail.draft_reply, ref=ref, account=bad)["ok"])
            addr = "demo@126.com"
            for args in (dict(ref="oops"), dict(ref=ref, style="bad"), dict(ref=ref, folder="\r\n")):
                self.assertFalse(mail.run(mail.draft_reply, account=addr, **args)["ok"])
            self.summaries.append(self.summaries[1])
            self.assertFalse(mail.run(mail.draft_reply, account=addr, ref=ref)["ok"])
            self.summaries.pop()
            self.accounts_by_id[self.summaries[1].account_id] = self.accounts_by_email["demo@163.com"]
            mismatch = mail.run(mail.draft_reply, account=addr, ref=ref)
            self.assertIn("配置已变化", mismatch["error"])
            default.assert_not_called()
            self.assert_no_secrets(mismatch)
        self.assertFalse(self.servers)

    def test_draft_rejects_wrong_folder_and_changed_epoch_and_no_fallback_on_login_error(self):
        account = "demo@126.com"
        hit, = mail.search_accounts(accounts=[account], limit=1)["messages"]
        ref = hit["ref"]
        wrong = mail.run(mail.draft_reply, account=account, ref=ref, folder="已发送")
        self.assertFalse(wrong["ok"])
        self.assertFalse(self.servers[-1][1].requests)
        changed = Server(self.boxes["imap.126.com"], epoch=322)
        with patch.object(mail.imaplib, "IMAP4_SSL", return_value=changed):
            self.assertFalse(mail.run(mail.draft_reply, account=account, ref=ref)["ok"])
        self.assertFalse(changed.requests or changed.failures)
        self.host_errors["imap.126.com"] = "auth"
        before = len(self.servers)
        denied = mail.run(mail.draft_reply, account=account, ref=ref)
        self.assertFalse(denied["ok"])
        self.assertEqual(len(self.servers), before + 1)
        self.assert_no_secrets(denied)

    def test_invalid_segment_budget_rejected_before_credentials(self):
        with patch.object(mail_accounts, "list_accounts") as lookup:
            for invalid in (None, True, False, 1.5, "8", -1, 0, 11):
                args = dict(accounts=["demo@163.com"], max_segments=invalid)
                self.assertFalse(mail.run(mail.digest_accounts, **args)["ok"])
            lookup.assert_not_called()
        self.assertFalse(self.servers)

    def test_digest_never_expands_ambiguous_scope(self):
        for kwargs in ({}, {"accounts": []}, {"all_accounts": 1}, {"all_accounts": True, "limit": 11},
                       {"all_accounts": True, "cursor": "x"}, {"all_accounts": True, "unread": "false"},
                       {"accounts": ["demo@163.com"], "all_accounts": True}):
            self.assertFalse(mail.run(mail.digest_accounts, **kwargs)["ok"], kwargs)
        self.assertEqual(self.servers, [])

    def test_updated_credentials_never_redirect_or_fall_back(self):
        account = self.summaries[1]
        self.accounts_by_id[account.account_id] = self.accounts_by_email["demo@163.com"]
        result = mail.run(mail.search_accounts, accounts=[account.email])
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])
        self.assertTrue(result["partial"])
        self.assertEqual(result["messages"], [])
        self.assertEqual(self.servers, [])
        self.assert_no_secrets(result)

    def test_all_accounts_never_silently_truncates_or_guesses(self):
        self.summaries.append(self.summaries[0])
        ambiguous = mail.run(mail.search_accounts, all_accounts=True)
        self.assertFalse(ambiguous["ok"])
        self.summaries.pop()
        self.summaries.extend(
            mail_accounts.AccountSummary(str(i), f"extra{i}@163.com", "auto", False)
            for i in range(3)
        )
        self.assertFalse(mail.run(mail.search_accounts, all_accounts=True)["ok"])
        self.assertEqual(self.servers, [])


if __name__ == "__main__":
    unittest.main()
