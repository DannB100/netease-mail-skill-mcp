"""Offline unit tests for header-only outbound delivery evidence classification."""

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "netease-mail" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from mail_evidence import MAX_HEADER_BYTES, classify

TARGET = "<20261216.abc123@stu.shmtu.edu.cn>"
PARENT = "<20261215.parent@example.org>"
OTHER = "<20261216.other999@example.org>"


class EvidenceTests(unittest.TestCase):
    def test_sent_exact_and_folded_message_id(self):
        raw = f"From: stu@stu.shmtu.edu.cn\r\nMessage-ID: {TARGET}\r\n\r\n".encode("ascii")
        self.assertEqual(classify(raw, TARGET, "sent"), "sent_copy")

        folded = f"Subject: test\r\nMessage-ID:\r\n\t{TARGET}\r\n\r\n".encode("ascii")
        self.assertEqual(classify(folded, TARGET, "sent"), "sent_copy")

        # Non-ASCII unrelated header (e.g. raw GBK Subject) must not break valid ASCII Message-ID.
        gbk_header = "Subject: 合同确认\r\n".encode("gbk") + f"Message-ID: {TARGET}\r\n\r\n".encode(
            "ascii"
        )
        self.assertEqual(classify(gbk_header, TARGET, "sent"), "sent_copy")

        # Sent reply has both its own Message-ID and parent In-Reply-To/References.
        sent_reply = (
            f"Message-ID: {TARGET}\r\nIn-Reply-To: {PARENT}\r\nReferences: {PARENT}\r\n\r\n"
        ).encode("ascii")
        self.assertEqual(classify(sent_reply, TARGET, "sent"), "sent_copy")

    def test_sent_rejects_in_reply_to_only_and_substrings(self):
        # Matching only In-Reply-To or References in sent must NOT return sent_copy.
        reply_only = (
            f"Message-ID: {OTHER}\r\nIn-Reply-To: {TARGET}\r\nReferences: {TARGET}\r\n\r\n"
        ).encode("ascii")
        self.assertIsNone(classify(reply_only, TARGET, "sent"))

        for bad in (
            f"Message-ID: <prefix-{TARGET[1:]}\r\n\r\n",
            f"Message-ID: {TARGET[:-1]}.evil.com>\r\n\r\n",
            f"Message-ID: {TARGET} {OTHER}\r\n\r\n",
            f"Message-ID: <{TARGET}>\r\n\r\n",
            f'Message-ID: "{TARGET}"\r\n\r\n',
            f"Message-ID: {TARGET.upper()}\r\n\r\n",
        ):
            self.assertIsNone(classify(bad.encode("ascii"), TARGET, "sent"), bad)

    def test_inbox_and_junk_related_and_folded_multiple_references(self):
        for role in ("inbox", "junk"):
            irt = f"Message-ID: {OTHER}\r\nIn-Reply-To: {TARGET}\r\n\r\n".encode("ascii")
            self.assertEqual(classify(irt, TARGET, role), "related")

            multi_ref = (
                f"Message-ID: {OTHER}\r\nReferences: {PARENT}\r\n {OTHER}\r\n\t{TARGET}\r\n\r\n"
            ).encode("ascii")
            self.assertEqual(classify(multi_ref, TARGET, role), "related")

            # Same Message-ID without In-Reply-To/References must NOT match inbox/junk.
            same_mid = f"Message-ID: {TARGET}\r\n\r\n".encode("ascii")
            self.assertIsNone(classify(same_mid, TARGET, role))

    def test_possible_dsn_requires_both_id_match_and_delivery_status_content_type(self):
        for role in ("inbox", "junk"):
            dsn = (
                f"From: MAILER-DAEMON@qiye.163.com\r\n"
                f"Message-ID: {OTHER}\r\n"
                f"In-Reply-To: {TARGET}\r\n"
                f'Content-Type: Multipart/Report;\r\n\tboundary="b1";\r\n\treport-type="delivery-status"\r\n\r\n'
            ).encode("ascii")
            self.assertEqual(classify(dsn, TARGET, role), "possible_dsn")

            dsn_via_refs = (
                f"References: {PARENT} {TARGET}\r\n"
                f"Content-Type: multipart/report; report-type=delivery-status; boundary=x\r\n\r\n"
            ).encode("ascii")
            self.assertEqual(classify(dsn_via_refs, TARGET, role), "possible_dsn")

            # DSN Content-Type WITHOUT matching In-Reply-To/References must return None.
            unrelated_dsn = (
                f"Message-ID: {OTHER}\r\n"
                f"In-Reply-To: {PARENT}\r\n"
                f"Content-Type: multipart/report; report-type=delivery-status\r\n\r\n"
            ).encode("ascii")
            self.assertIsNone(classify(unrelated_dsn, TARGET, role))

            # Do NOT guess DSN from Subject/From or other report-type / media types.
            for non_dsn_ct in (
                "text/plain; charset=utf-8",
                "multipart/report; report-type=disposition-notification",
                "multipart/mixed; report-type=delivery-status",
                "multipart/report; boundary=abc",
                'multipart/report; report-type="delivery-status',
            ):
                msg = (
                    f"From: MAILER-DAEMON@qiye.163.com\r\n"
                    f"Subject: Delivery Status Notification (Failure)\r\n"
                    f"In-Reply-To: {TARGET}\r\n"
                    f"Content-Type: {non_dsn_ct}\r\n\r\n"
                ).encode("ascii")
                self.assertEqual(classify(msg, TARGET, role), "related", non_dsn_ct)

            # Non-ASCII unrelated Content-Type on a normal reply still classifies as related.
            non_ascii_ct = f"In-Reply-To: {TARGET}\r\nContent-Type: multipart/mixed; name=".encode(
                "ascii"
            ) + '"合同.pdf"\r\n\r\n'.encode("gbk")
            self.assertEqual(classify(non_ascii_ct, TARGET, role), "related")

    def test_rejects_duplicate_ambiguous_headers(self):
        dup_mid = f"Message-ID: {TARGET}\r\nMessage-ID: {OTHER}\r\n\r\n".encode("ascii")
        self.assertIsNone(classify(dup_mid, TARGET, "sent"))
        dup_mid_same = f"Message-ID: {TARGET}\r\nmessage-id: {TARGET}\r\n\r\n".encode("ascii")
        self.assertIsNone(classify(dup_mid_same, TARGET, "sent"))

        dup_irt = f"In-Reply-To: {TARGET}\r\nIn-Reply-To: {OTHER}\r\n\r\n".encode("ascii")
        self.assertIsNone(classify(dup_irt, TARGET, "inbox"))

        dup_refs = f"References: {TARGET}\r\nReferences: {PARENT}\r\n\r\n".encode("ascii")
        self.assertIsNone(classify(dup_refs, TARGET, "junk"))

        dup_ct = (
            f"In-Reply-To: {TARGET}\r\n"
            f"Content-Type: text/plain\r\n"
            f"Content-Type: multipart/report; report-type=delivery-status\r\n\r\n"
        ).encode("ascii")
        self.assertIsNone(classify(dup_ct, TARGET, "inbox"))

        dup_report_type = (
            f"In-Reply-To: {TARGET}\r\n"
            f"Content-Type: multipart/report; report-type=delivery-status; report-type=feedback-report\r\n\r\n"
        ).encode("ascii")
        self.assertIsNone(classify(dup_report_type, TARGET, "inbox"))

    def test_rejects_substrings_truncation_body_and_invalid_inputs(self):
        # Substring / smuggling in In-Reply-To and References.
        for bad in (
            f"In-Reply-To: <x{TARGET[1:]}\r\n\r\n",
            f"References: {PARENT} <{TARGET[1:-1]}.org>\r\n\r\n",
            f"References: comment {TARGET}\r\n\r\n",
            f"In-Reply-To: <{TARGET}>\r\n\r\n",
            f"References: {TARGET} <truncated@id\r\n\r\n",
        ):
            self.assertIsNone(classify(bad.encode("ascii"), TARGET, "inbox"), bad)

        # Truncated headers: missing trailing newline or hitting the 65536-byte cap.
        self.assertIsNone(classify(f"Message-ID: {TARGET}".encode("ascii"), TARGET, "sent"))
        self.assertIsNone(classify(f"In-Reply-To: {TARGET}".encode("ascii"), TARGET, "inbox"))
        base = f"Message-ID: {TARGET}\r\nX-Pad: ".encode("ascii")
        at_limit = base + b"a" * (MAX_HEADER_BYTES - len(base) - 4) + b"\r\n\r\n"
        self.assertEqual(len(at_limit), MAX_HEADER_BYTES)
        self.assertIsNone(classify(at_limit, TARGET, "sent"))
        under_limit = base + b"a" * (MAX_HEADER_BYTES - len(base) - 5) + b"\r\n\r\n"
        self.assertEqual(len(under_limit), MAX_HEADER_BYTES - 1)
        self.assertEqual(classify(under_limit, TARGET, "sent"), "sent_copy")

        # Body content after header separator must be rejected (headers-only contract).
        with_body = f"From: a@example.org\r\n\r\nMessage-ID: {TARGET}\r\n".encode("ascii")
        self.assertIsNone(classify(with_body, TARGET, "sent"))
        with_body_after_valid = f"Message-ID: {TARGET}\r\n\r\nhello body\r\n".encode("ascii")
        self.assertIsNone(classify(with_body_after_valid, TARGET, "sent"))

        # Bare CR or NUL bytes.
        self.assertIsNone(
            classify(f"Message-ID: {TARGET}\rX-A: 1\r\n\r\n".encode("ascii"), TARGET, "sent")
        )
        self.assertIsNone(classify(f"Message-ID: {TARGET}\x00\r\n\r\n".encode("ascii"), TARGET, "sent"))

        # Invalid arguments: role, message_id, raw types/empty.
        valid_raw = f"Message-ID: {TARGET}\r\n\r\n".encode("ascii")
        self.assertIsNone(classify(b"", TARGET, "sent"))
        self.assertIsNone(classify(valid_raw.decode("ascii"), TARGET, "sent"))
        self.assertIsNone(classify(None, TARGET, "sent"))
        self.assertIsNone(classify(valid_raw, TARGET[1:-1], "sent"))  # missing angle brackets
        self.assertIsNone(classify(valid_raw, f" {TARGET} ", "sent"))
        self.assertIsNone(classify(valid_raw, "<no-at-sign>", "sent"))
        self.assertIsNone(classify(valid_raw, TARGET, "drafts"))
        self.assertIsNone(classify(valid_raw, TARGET, "SENT"))
        self.assertIsNone(classify(valid_raw, TARGET, ""))
