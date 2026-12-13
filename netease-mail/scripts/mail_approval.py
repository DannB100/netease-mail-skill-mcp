"""Isolated Tk confirmation, with no credential, file path, or attachment bytes."""

import json
import math
import subprocess
import sys
import time
from pathlib import Path


def approve(message, expires_at):
    remaining = expires_at - time.time()
    if remaining <= 0:
        return False
    # A separate process keeps Tk off FastMCP's worker threads. Do not put mail in argv.
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve())],
            input=json.dumps([message, expires_at]).encode("ascii"),
            capture_output=True,
            timeout=remaining,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0 and result.stdout.strip() == b"APPROVED"
    except (OSError, subprocess.TimeoutExpired):
        return False


def details(message):
    rows = [
        ("发件人", message["sender"]),
        ("服务器", message["smtp"]),
        ("收件人", ", ".join(message["to"])),
        ("抄送", ", ".join(message["cc"]) or "无"),
        ("密送", ", ".join(message["bcc"]) or "无"),
        ("主题", message["subject"]),
    ]
    if "reply" in message:
        rows.append(("回复原信", message["reply"]["in_reply_to"]))
    for a in message["attachments"]:
        rows.append(("附件", f"{a['name']}  ·  {a['size']:,} 字节\nSHA-256  {a['sha256']}"))
    if not message["attachments"]:
        rows.append(("附件", "无"))
    return rows


def dialog(message, expires_at):
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText

    root = tk.Tk()
    root.title("网易邮箱 · 发送前确认")
    root.geometry(f"720x{min(710, max(440, root.winfo_screenheight() - 130))}")
    panel = ttk.Frame(root, padding=18)
    panel.pack(fill="both", expand=True)
    count = sum(len(message[key]) for key in ("to", "cc", "bcc"))
    heading = f"发送给 {count} 位收件人，含 {len(message['attachments'])} 个附件"
    ttk.Label(panel, text=heading, font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
    buttons = ttk.Frame(panel)
    buttons.pack(side="bottom", fill="x", pady=(12, 0))
    note = ttk.Label(buttons)
    note.pack(side="left")
    content = ScrolledText(panel, wrap="word", font=("Microsoft YaHei UI", 10), padx=12, pady=10)
    content.pack(fill="both", expand=True, pady=(12, 0))
    content.tag_configure("field", foreground="#165270", spacing1=5)
    for label, value in details(message):
        content.insert("end", label + "  ", "field")
        content.insert("end", value + "\n")
    content.insert("end", "\n正文\n", "field")
    content.insert("end", message["body"])
    content.configure(state="disabled")
    accepted = False

    def submit():
        nonlocal accepted
        accepted = time.time() < expires_at
        root.destroy()

    def tick():
        seconds = math.ceil(expires_at - time.time())
        if seconds <= 0:
            root.destroy()
            return
        note.configure(text=f"请本人核对后确认，剩余 {seconds} 秒")
        root.after(500, tick)

    ttk.Button(buttons, text="确认发送", command=submit).pack(side="right")
    cancel = ttk.Button(buttons, text="取消", command=root.destroy)
    cancel.pack(side="right", padx=8)
    root.bind("<Escape>", lambda event: root.destroy())
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    cancel.focus_set()
    root.after(0, tick)
    root.mainloop()
    return accepted


if __name__ == "__main__":
    if dialog(*json.load(sys.stdin)):
        print("APPROVED")
