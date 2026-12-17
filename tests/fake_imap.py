"""Read-only IMAP fixture. Uses a socket pair, no network login or real credentials."""

import base64
import imaplib
import re
import socket
import threading
from dataclasses import dataclass
from datetime import date
from email import policy
from email.message import EmailMessage

from imapclient.imap_utf7 import encode

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SENT = encode("已发送")
HEADER = b"BODY[HEADER.FIELDS (FROM DATE SUBJECT)]<0> "


def literal(value):
    return b"{%d}\r\n" % len(value) + value


@dataclass
class Message:
    header: bytes
    structure: bytes
    sections: dict[bytes, bytes]
    received: date = date(2026, 9, 2)
    flags: bytes = b""
    size: int = 1000


def sample(subject="合同确认", body="项目交付\n明天确认", html="<p>备用版本</p>", **kwargs):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = "张三 <test@example.org>"
    msg["Date"] = "Tue, 01 Sep 2026 19:00:00 +0800"
    header = msg.as_bytes(policy=policy.SMTP)
    plain = base64.b64encode(body.encode())
    alternative = html.encode()
    structure = (
        b'((("text" "plain" ("charset" "UTF-8") NIL NIL "base64" %d 1 NIL NIL NIL)'
        b'("text" "html" ("charset" "UTF-8") NIL NIL "8bit" %d 1 NIL NIL NIL)'
        b' "alternative" ("boundary" "one") NIL NIL)'
        b'("application" "pdf" NIL NIL NIL "base64" 12582912 NIL ("attachment" ("filename" '
        b'%s)) NIL NIL) "mixed" ("boundary" "two") NIL NIL)'
    ) % (len(plain), len(alternative), literal("合同.pdf".encode()))
    return Message(header, structure, {b"1.1": plain, b"1.2": alternative}, size=12583912, **kwargs)


def sample_box():
    return {1: sample(), 7: sample("周报"), 9: sample(flags=b"\\Flagged")}


def parse_date(value):
    day, month, year = value.decode().split("-")
    return date(int(year), MONTHS.index(month) + 1, int(day))


class Server(imaplib.IMAP4):
    """The client under test consumes genuine imaplib tuples and literals."""

    def __init__(self, box=None, epoch=123, sent_box=None):
        self.box = sample_box() if box is None else box
        self.inbox = self.box
        self.sent_box = self.box if sent_box is None else sent_box
        self.epoch = epoch
        self.commands = []
        self.requests = []
        self.failures = []
        self.search_counts = []
        self.text_bytes = 0
        super().__init__()

    def open(self, host, port, timeout):
        self.sock, peer = socket.socketpair()
        self.sock.settimeout(5)
        self.file = self.sock.makefile("rb")
        threading.Thread(target=self.serve, args=(peer,), daemon=True).start()

    def search_ids(self, command):
        args = command.split()[2:]
        low, high = map(int, next(item for item in args if b":" in item).split(b":"))
        before = parse_date(args[args.index(b"BEFORE") + 1]) if b"BEFORE" in args else None
        since = parse_date(args[args.index(b"SINCE") + 1]) if b"SINCE" in args else None
        upper = int(args[args.index(b"UID") + 1].split(b":")[1]) if b"UID" in args else 2**32
        found = []
        for uid in self.ordered[low - 1 : high]:
            msg = self.box[uid]
            if uid > upper or (before and msg.received >= before) or (since and msg.received < since):
                continue
            if b"FLAGGED" in args and b"\\Flagged" not in msg.flags:
                continue
            if b"UNSEEN" not in args or b"\\Seen" not in msg.flags:
                found.append(str(uid).encode())
        self.search_counts.append(len(found))
        return b"* SEARCH " + b" ".join(found) + b"\r\n"

    def fetch_items(self, command):
        assert (
            b"BODY.PEEK[" in command or command.endswith(b"(UID BODYSTRUCTURE)")
        ) and b"BODY.PEEK[]" not in command
        requested = command.split()[2].split(b",")
        response = bytearray()
        for uid in reversed(requested):
            msg = self.box.get(int(uid))
            if not msg:
                continue
            seq = self.positions[int(uid)]
            response.extend(b"* %d FETCH (" % seq)
            if b"HEADER.FIELDS" in command:
                received = msg.received
                dt = f"{received.day:2d}-{MONTHS[received.month - 1]}-{received.year} 12:00:00 +0800"
                response.extend(
                    b'FLAGS (%s) RFC822.SIZE %d INTERNALDATE "%s" ' % (msg.flags, msg.size, dt.encode())
                )
                header, marker = msg.header, HEADER
                if b"TO CC" in command and self.sent_box is self.inbox:
                    marker = HEADER.replace(b"SUBJECT)", b"SUBJECT TO CC)")
                    header = (
                        b"To: Alex <alex@example.org>\r\nCc: "
                        + "李四 <li@example.org>\r\n".encode()
                        + header
                    )
                response.extend(marker + literal(header[:65536]))
                if b"BODYSTRUCTURE" in command:
                    response.extend(b" BODYSTRUCTURE " + msg.structure)
            elif b"BODYSTRUCTURE" in command:
                response.extend(b"BODYSTRUCTURE " + msg.structure)
            else:
                match = re.search(rb"BODY\.PEEK\[([\d.]+)\]<0\.(\d+)>", command)
                section = match[1]
                self.requests.append((int(uid), section))
                assert section in msg.sections, "unexpected attachment or section"
                raw = msg.sections[section][: int(match[2])]
                self.text_bytes += len(raw)
                response.extend(b"BODY[" + section + b"]<0> " + literal(raw))
            response.extend(b" UID " + uid + b")\r\n")
        return bytes(response)

    def reply(self, command):
        if command == b"CAPABILITY":
            return b"* CAPABILITY IMAP4rev1 ID\r\n"
        if command.startswith(b"LOGIN "):
            return b""
        if command.startswith(b"ID "):
            return b"* ID NIL\r\n"
        if command == b'LIST "" *':
            return (
                b'* LIST () "/" INBOX\r\n* LIST (\\Sent) "/" "'
                + SENT
                + b'"\r\n* LIST (\\Noselect) "/" "Root"\r\n'
            )
        if command.startswith(b"EXAMINE "):
            assert command == b"EXAMINE INBOX" or command == b'EXAMINE "' + SENT + b'"'
            self.box = self.inbox if command == b"EXAMINE INBOX" else self.sent_box
            self.ordered = sorted(self.box)
            self.positions = {uid: pos for pos, uid in enumerate(self.ordered, 1)}
            return b"* %d EXISTS\r\n* OK [UIDVALIDITY %d] valid\r\n" % (len(self.box), self.epoch)
        if command.startswith(b"UID SEARCH "):
            return self.search_ids(command)
        if command.startswith(b"UID FETCH "):
            return self.fetch_items(command)
        raise AssertionError("unexpected command")

    def serve(self, peer):
        with peer, peer.makefile("rb") as stream:
            peer.sendall(b"* OK local fake\r\n")
            for line in stream:
                tag, cmd = line.rstrip().split(b" ", 1)
                self.commands.append(cmd)
                if cmd == b"LOGOUT":
                    peer.sendall(b"* BYE done\r\n")
                    return
                try:
                    data = self.reply(cmd)
                except Exception as exc:  # noqa: BLE001 - propagate fixture failures to the test thread
                    self.failures.append(exc)
                    peer.sendall(tag + b" BAD unexpected command\r\n")
                else:
                    peer.sendall(data + tag + b" OK done\r\n")
