"""Mock-only tests for multi-account Windows Credential Manager and setup_mail.pyw."""

import fnmatch
import runpy
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pywintypes

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import mail_accounts as accounts
import netease as mail
from mail_reader import MailError


class FakeWin32Cred:
    """In-memory mock of win32cred. Never touches real Windows Credential Manager."""

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self):
        self.store: dict[str, dict] = {}
        self.writes: list[str] = []
        self.fail_next_write = False

    def CredRead(self, target_name, cred_type):
        assert cred_type == self.CRED_TYPE_GENERIC
        if target_name not in self.store:
            raise pywintypes.error(1168, "CredRead", "Element not found")
        return dict(self.store[target_name])

    def CredWrite(self, payload, flags):
        assert flags == 0
        assert payload["Type"] == self.CRED_TYPE_GENERIC
        if self.fail_next_write:
            self.fail_next_write = False
            raise pywintypes.error(5, "CredWrite", "Access denied")
        blob = payload["CredentialBlob"]
        if isinstance(blob, str):
            blob = blob.encode("utf-16-le")
        entry = {
            "Type": payload["Type"],
            "TargetName": payload["TargetName"],
            "UserName": payload["UserName"],
            "CredentialBlob": blob,
            "Comment": payload.get("Comment"),
            "Persist": payload["Persist"],
        }
        self.store[payload["TargetName"]] = entry
        self.writes.append(payload["TargetName"])

    def CredDelete(self, target_name, cred_type):
        assert cred_type == self.CRED_TYPE_GENERIC
        if target_name not in self.store:
            raise pywintypes.error(1168, "CredDelete", "Element not found")
        del self.store[target_name]

    def CredEnumerate(self, filter_pattern, flags):
        assert flags == 0
        matched = [
            dict(entry)
            for name, entry in self.store.items()
            if fnmatch.fnmatchcase(name, filter_pattern)
        ]
        if not matched:
            raise pywintypes.error(1168, "CredEnumerate", "Element not found")
        return matched


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.cred = FakeWin32Cred()
        self.target = accounts.LEGACY_TARGET
        self.enterContext(patch.object(accounts, "win32cred", self.cred))
        self.enterContext(patch.object(mail, "win32cred", self.cred))
        self.enterContext(patch.object(mail, "TARGET", self.target))
        self.setup_mod = runpy.run_path(str(SCRIPTS / "setup_mail.pyw"))

    def seed_legacy(self, email="old@163.com", code="legacy-auth-code"):
        self.cred.CredWrite(
            {
                "Type": self.cred.CRED_TYPE_GENERIC,
                "TargetName": self.target,
                "UserName": email,
                "CredentialBlob": code,
                "Persist": self.cred.CRED_PERSIST_LOCAL_MACHINE,
            },
            0,
        )

    def test_legacy_compatibility_and_account_unpacking(self):
        with self.assertRaises(MailError):
            accounts.credentials(self.target)

        self.seed_legacy("old@163.com", "legacy-secret-123")
        acct = accounts.credentials(self.target)
        email, code = acct
        self.assertEqual((email, code), ("old@163.com", "legacy-secret-123"))
        self.assertEqual(acct, ("old@163.com", "legacy-secret-123"))
        self.assertEqual(acct.profile, "auto")
        self.assertNotIn("legacy-secret-123", repr(acct))
        self.assertNotIn("legacy-secret-123", str(acct))

        listed = accounts.list_accounts(self.target)
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0].legacy)
        self.assertTrue(listed[0].is_default)
        self.assertEqual(listed[0].email, "old@163.com")
        self.assertNotIn("legacy-secret-123", repr(listed))

    def test_add_multi_account_preserves_legacy_and_switches_default(self):
        self.seed_legacy("old@163.com", "old-code")
        seen_accounts = []

        def fake_check(account=None):
            seen_accounts.append(account)
            return {"inbox_count": 12}

        with patch.object(mail, "check", side_effect=fake_check):
            reply = self.setup_mod["verify"]("alice@corp.edu.cn", "corp-secret", "qiye-hz")

        self.assertIn("12", reply)
        self.assertNotIn("corp-secret", reply)
        self.assertEqual(len(seen_accounts), 1)
        self.assertEqual(seen_accounts[0], ("alice@corp.edu.cn", "corp-secret"))
        self.assertEqual(seen_accounts[0].profile, "qiye-hz")

        active = accounts.credentials(self.target)
        self.assertEqual(active, ("alice@corp.edu.cn", "corp-secret"))
        self.assertEqual(active.profile, "qiye-hz")

        # Legacy account remains preserved and selectable.
        listed = accounts.list_accounts(self.target)
        self.assertEqual(len(listed), 2)
        by_email = {item.email: item for item in listed}
        self.assertTrue(by_email["alice@corp.edu.cn"].is_default)
        self.assertFalse(by_email["old@163.com"].is_default)
        self.assertTrue(by_email["old@163.com"].legacy)

        # Switch default back to legacy account, then back to enterprise account.
        msg = self.setup_mod["switch_default"](accounts.LEGACY_ID)
        self.assertIn("old@163.com", msg)
        switched = accounts.credentials(self.target)
        self.assertEqual(switched, ("old@163.com", "old-code"))
        self.assertEqual(switched.profile, "auto")

        corp_id = by_email["alice@corp.edu.cn"].account_id
        self.setup_mod["switch_default"](corp_id)
        self.assertEqual(accounts.credentials(self.target).email, "alice@corp.edu.cn")

    def test_deleting_default_never_silently_switches(self):
        self.seed_legacy("old@163.com", "old-code")
        corp_id = accounts.save_account(
            "alice@corp.edu.cn", "corp-code", profile="qiye-hz", target=self.target
        )
        other_id = accounts.save_account(
            "bob@126.com", "bob-code", profile="auto", target=self.target, make_default=False
        )

        # Deleting a non-default account preserves the active default.
        reply = self.setup_mod["remove_account"](other_id)
        self.assertIn("保持不变", reply)
        self.assertEqual(accounts.credentials(self.target).email, "alice@corp.edu.cn")

        # Deleting the default v2 account must NOT silently fall back to legacy.
        reply = self.setup_mod["remove_account"](corp_id)
        self.assertIn("未自动切换", reply)
        with self.assertRaises(MailError):
            accounts.credentials(self.target)
        remaining = accounts.list_accounts(self.target)
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].email, "old@163.com")
        self.assertFalse(remaining[0].is_default)

        # Explicitly selecting legacy restores default; deleting last account cleans default marker.
        self.setup_mod["switch_default"](accounts.LEGACY_ID)
        self.assertEqual(accounts.credentials(self.target).email, "old@163.com")
        self.setup_mod["remove_account"](accounts.LEGACY_ID)
        self.assertEqual(self.cred.store, {})
        with self.assertRaises(MailError):
            accounts.credentials(self.target)

    def test_deleting_legacy_default_never_silently_switches_to_v2(self):
        self.seed_legacy("old@163.com", "old-code")
        accounts.save_account(
            "alice@corp.edu.cn", "corp-code", profile="qiye-hz", target=self.target, make_default=False
        )
        self.assertEqual(accounts.credentials(self.target).email, "old@163.com")

        reply = self.setup_mod["remove_account"](accounts.LEGACY_ID)
        self.assertIn("未自动切换", reply)
        with self.assertRaises(MailError):
            accounts.credentials(self.target)
        remaining = accounts.list_accounts(self.target)
        self.assertEqual([item.email for item in remaining], ["alice@corp.edu.cn"])
        self.assertFalse(remaining[0].is_default)

    def test_rejects_arbitrary_servers_and_exposes_auto_separately(self):
        choices = self.setup_mod["profile_choices"]()
        self.assertEqual(choices[0][0], "auto")
        self.assertEqual([cid for cid, _ in choices[1:]], ["qiye", "qiye-hz", "qiye-hw", "ym"])

        with patch.object(mail, "check") as check:
            for bad in ("imap.evil.com", "smtphz.qiye.163.com", "custom", "", "qiye-hz:993"):
                msg = self.setup_mod["verify"]("alice@corp.edu.cn", "secret", bad)
                self.assertIn("预设", msg)
                with self.assertRaises(MailError):
                    accounts.save_account("alice@corp.edu.cn", "secret", profile=bad, target=self.target)
            # Unsupported custom domain under auto mode must also be rejected before check().
            auto_err = self.setup_mod["verify"]("alice@corp.edu.cn", "secret", "auto")
            self.assertIn("自定义域名", auto_err)
            check.assert_not_called()
        self.assertEqual(self.cred.store, {})

        # Endpoint preview reflects fixed provider servers and never accepts arbitrary hosts.
        hz_preview = self.setup_mod["endpoint_text"]("alice@corp.edu.cn", "qiye-hz")
        self.assertIn("imaphz.qiye.163.com", hz_preview)
        self.assertIn("smtphz.qiye.163.com", hz_preview)
        self.assertIn("人工", self.setup_mod["SEND_NOTICE"])

    def test_failure_protection_test_saved_and_same_email_migration(self):
        self.seed_legacy("old@163.com", "old-code")
        before = dict(self.cred.store)

        # IMAP verification failure or unexpected exception never writes credentials or leaks code.
        with patch.object(mail, "check", side_effect=RuntimeError("super-secret-code")):
            err = self.setup_mod["verify"]("new@163.com", "super-secret-code", "auto")
        self.assertNotIn("super-secret-code", err)
        self.assertEqual(self.cred.store, before)

        # Credential write failure preserves existing accounts and default pointer.
        self.cred.fail_next_write = True
        with patch.object(mail, "check", return_value={"inbox_count": 3}):
            err = self.setup_mod["verify"]("alice@corp.edu.cn", "new-secret", "qiye-hz")
        self.assertIn("无法保存凭据", err)
        self.assertEqual(accounts.credentials(self.target), ("old@163.com", "old-code"))

        # test_saved() without account_id invokes mail.check() with zero arguments (legacy test compat).
        with patch.object(mail, "check", return_value={"inbox_count": 9}) as check:
            ok = self.setup_mod["test_saved"]()
            self.assertIn("9", ok)
            check.assert_called_once_with()

        # test_saved(account_id) tests a specific non-default account without changing default.
        corp_id = accounts.save_account(
            "alice@corp.edu.cn", "corp-code", profile="qiye-hz", target=self.target, make_default=False
        )
        with patch.object(mail, "check", return_value={"inbox_count": 5}) as check:
            ok = self.setup_mod["test_saved"](corp_id)
            self.assertIn("5", ok)
            called_acct = check.call_args.kwargs["account"]
            self.assertEqual(called_acct, ("alice@corp.edu.cn", "corp-code"))
            self.assertEqual(called_acct.profile, "qiye-hz")
        self.assertEqual(accounts.credentials(self.target).email, "old@163.com")

        # Updating same legacy campus email with an explicit preset migrates cleanly without duplicates.
        self.cred.store.clear()
        self.seed_legacy("student@stu.shmtu.edu.cn", "old-campus-code")
        accounts.save_account(
            "alice@corp.edu.cn", "corp-code", profile="qiye-hz", target=self.target, make_default=False
        )
        accounts.save_account(
            "student@stu.shmtu.edu.cn", "migrated-code", profile="qiye-hz", target=self.target
        )
        emails = [item.email for item in accounts.list_accounts(self.target)]
        self.assertEqual(sorted(emails), ["alice@corp.edu.cn", "student@stu.shmtu.edu.cn"])
        active = accounts.credentials(self.target)
        self.assertEqual(active, ("student@stu.shmtu.edu.cn", "migrated-code"))
        self.assertEqual(active.profile, "qiye-hz")

    def test_corrupt_credentials_fail_closed_without_leaking(self):
        self.cred.store[self.target] = {
            "Type": self.cred.CRED_TYPE_GENERIC,
            "TargetName": self.target,
            "UserName": "old@163.com",
            "CredentialBlob": b"\xff",  # Invalid UTF-16-LE length
            "Comment": None,
            "Persist": self.cred.CRED_PERSIST_LOCAL_MACHINE,
        }
        with self.assertRaises(MailError):
            accounts.credentials(self.target)

        # First-account auto save uses only legacy target so legacy single-target tests stay clean.
        self.cred.store.clear()
        aid = accounts.save_account("first@163.com", "first-code", profile="auto", target=self.target)
        self.assertEqual(aid, accounts.LEGACY_ID)
        self.assertEqual(list(self.cred.store.keys()), [self.target])

    def test_ui_clears_password_on_account_and_profile_switch(self):
        """Verify main() wires listbox/preset selection and switches to clear the password field."""
        import tkinter as tk

        try:
            probe = tk.Tk()
            probe.withdraw()
            probe.update_idletasks()
            probe.destroy()
        except tk.TclError:
            self.skipTest("Tk display unavailable in this environment")

        self.seed_legacy("old@163.com", "old-code")
        accounts.save_account("alice@corp.edu.cn", "corp-code", profile="qiye-hz", target=self.target)

        # Run main() with mainloop intercepted so we can inspect live Tk widgets deterministically.
        observed = {}

        def fake_mainloop(tk_root):
            tk_root.attributes("-alpha", 0.0)
            tk_root.update()
            entries = []
            listboxes = []
            combos = []
            buttons = []
            labels = []

            def walk(widget):
                if isinstance(widget, tk.Listbox):
                    listboxes.append(widget)
                elif widget.winfo_class() == "TCombobox":
                    combos.append(widget)
                elif widget.winfo_class() == "TEntry":
                    entries.append(widget)
                elif widget.winfo_class() == "TButton":
                    buttons.append(widget)
                elif widget.winfo_class() == "TLabel":
                    labels.append(str(widget.cget("text")))
                for child in widget.winfo_children():
                    walk(child)

            walk(tk_root)
            secret = next(w for w in entries if w.cget("show") == "●")
            lb = listboxes[0]
            combo = combos[0]
            switch_btn = next(b for b in buttons if "设为默认" in str(b.cget("text")))

            secret.insert(0, "typed-secret")
            lb.selection_clear(0, "end")
            lb.selection_set(1)
            lb.event_generate("<<ListboxSelect>>")
            tk_root.update()
            observed["after_select_account"] = secret.get()

            secret.insert(0, "typed-secret-2")
            combo.current(1)
            combo.event_generate("<<ComboboxSelected>>")
            tk_root.update()
            observed["after_select_profile"] = secret.get()

            secret.insert(0, "typed-secret-3")
            lb.selection_clear(0, "end")
            lb.selection_set(1)
            switch_btn.invoke()
            tk_root.update()
            observed["after_switch_default"] = secret.get()
            observed["labels"] = "\n".join(labels)
            observed["rows"] = lb.get(0, "end")
            tk_root.destroy()

        with patch.object(tk.Tk, "mainloop", fake_mainloop):
            self.setup_mod["main"]()

        self.assertEqual(observed["after_select_account"], "")
        self.assertEqual(observed["after_select_profile"], "")
        self.assertEqual(observed["after_switch_default"], "")
        self.assertEqual(accounts.credentials(self.target).email, "old@163.com")
        self.assertIn("所有类型邮箱", observed["labels"])
        self.assertIn("人工", observed["labels"])
        self.assertEqual(len(observed["rows"]), 2)

    def test_gui_add_and_test_worker_callbacks(self):
        import tkinter as tk

        def inspect(root):
            root.withdraw()
            widgets = []

            def visit(w):
                widgets.append(w)
                for child in w.winfo_children():
                    visit(child)

            visit(root)
            address, secret = [w for w in widgets if w.winfo_class() == "TEntry"]
            buttons = [w for w in widgets if w.winfo_class() == "TButton"]
            address.insert(0, "example@126.com")
            secret.insert(0, "mock-only")
            for caption in ("添加 / 验证并保存", "测试已保存账号"):
                button = next(w for w in buttons if str(w.cget("text")) == caption)
                button.invoke()
                deadline = time.monotonic() + 4
                while button.instate(["disabled"]) and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertFalse(button.instate(["disabled"]))
                self.assertEqual(secret.get(), "")
            self.assertEqual(accounts.credentials(self.target).email, "example@126.com")
            root.destroy()

        with (
            patch.object(tk.Tk, "mainloop", inspect),
            patch.object(mail, "check", return_value={"inbox_count": 3}) as check,
        ):
            self.setup_mod["main"]()
            self.assertEqual(check.call_count, 2)

    def test_single_account_legacy_roundtrip(self):
        # Simulate legacy test_setup_roundtrip strictly in mock store: write -> read -> CredDelete(target).
        with patch.object(mail, "check", return_value={"inbox_count": 7}):
            reply = self.setup_mod["verify"]("example@163.com", "dummy-local-test")
        self.assertIn("7", reply)
        self.assertEqual(accounts.credentials(self.target), ("example@163.com", "dummy-local-test"))
        self.cred.CredDelete(self.target, self.cred.CRED_TYPE_GENERIC)
        with self.assertRaises(MailError):
            accounts.credentials(self.target)

    def test_netease_credentials_integration_with_mocked_cred_store(self):
        self.seed_legacy("old@163.com", "old-code")
        self.assertEqual(mail.credentials(), ("old@163.com", "old-code"))
        self.assertEqual(mail.credentials().profile, "auto")
        accounts.save_account("alice@corp.edu.cn", "corp-code", profile="qiye-hz", target=self.target)
        acct = mail.credentials()
        self.assertEqual(acct, ("alice@corp.edu.cn", "corp-code"))
        self.assertEqual(acct.profile, "qiye-hz")
