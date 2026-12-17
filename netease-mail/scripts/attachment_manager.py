"""On-demand Windows attachment organizer for the default inbox."""

import re
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import netease as mail


def scan(subject, sender, unread, cursor):
    page = mail.search(subject=subject, sender=sender, unread=unread, cursor=cursor, limit=10)
    messages = {msg["ref"]: msg for msg in page["messages"]}
    rows = []
    missing = page["missing"]
    if messages:
        listing = mail.list_attachments(list(messages))
        missing += listing["failed"]
        for item in listing["attachments"]:
            msg = messages[item["ref"]]
            rows.append({**item, "subject": msg["subject"], "sender": msg["from"]})
    return {"rows": rows, "count": len(messages), "missing": missing, "next": page["next_cursor"]}


def size(value):
    if value is None or value < 0:
        return "未知"
    if value < 1024:
        return f"{value} B"
    if value < 1024**2:
        return f"{value / 1024:.1f} KiB"
    return f"{value / 1024**2:.2f} MiB"


def display(value):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]", " ", value)


class Organizer:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self.rows = {}
        self.cursor = None
        self.filters = {}
        self.readonly = mail.mail_sender.read_only()
        self.pool = ThreadPoolExecutor(max_workers=1)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.title("整理收件附件 · 网易邮箱")
        root.geometry("990x600")
        root.minsize(800, 480)
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style = ttk.Style(root)
        style.configure("Treeview", rowheight=32)
        style.configure("Note.TLabel", foreground="#435c75")
        body = ttk.Frame(root, padding=(22, 18))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="整理收件附件", font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w")
        note = "默认账号 · 收件箱    每页查 10 封邮件，查看清单不会下载正文或附件。"
        if self.readonly:
            note += "    当前为只读模式。"
        ttk.Label(body, text=note, style="Note.TLabel").pack(anchor="w", pady=(4, 15))

        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(0, 12))
        self.subject, self.sender, self.unread = tk.StringVar(), tk.StringVar(), tk.BooleanVar()
        for title, var in [("主题", self.subject), ("发件人", self.sender)]:
            ttk.Label(bar, text=title).pack(side="left")
            ttk.Entry(bar, textvariable=var, width=15).pack(side="left", padx=(6, 14), fill="x", expand=True)
        ttk.Checkbutton(bar, text="仅未读", variable=self.unread).pack(side="left")
        self.search = ttk.Button(bar, text="查询清单", command=self.load)
        self.search.pack(side="left", padx=8)
        self.more = ttk.Button(bar, text="下一页", command=lambda: self.load(True))
        self.more.pack(side="left")

        table = ttk.Frame(body)
        table.pack(expand=True, fill="both")
        columns = [("mark", "选择", 60), ("name", "附件名", 218), ("size", "编码大小", 105),
                   ("subject", "主题", 212), ("sender", "发件人", 171), ("state", "状态", 95)]
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns], show="headings", selectmode="browse")
        for key, label, width in columns:
            self.tree.heading(key, text=label, anchor="w")
            self.tree.column(key, width=width, stretch=key in ("name", "sender", "subject"))
        self.tree.tag_configure("blocked", foreground="#82603b")
        self.tree.tag_configure("done", foreground="#117350")
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(expand=True, fill="both")
        self.tree.bind("<ButtonRelease-1>", lambda e: self.toggle(self.tree.identify_row(e.y)))
        self.tree.bind("<space>", lambda e: self.toggle(self.tree.focus()))
        self.detail = tk.StringVar(value="单击一行或按空格勾选。每批最多 10 个，编码后合计不超过 25 MiB。")
        ttk.Label(body, textvariable=self.detail, wraplength=740, style="Note.TLabel").pack(
            anchor="w", pady=(10, 4)
        )
        footer = ttk.Frame(body)
        footer.pack(fill="x", side="bottom", pady=(8, 0))
        self.status = tk.StringVar(value="点击「查询清单」开始。筛选条件可以留空。")
        ttk.Label(footer, textvariable=self.status).pack(side="left")
        self.preview = ttk.Button(footer, text="选目录并预览…", command=self.choose)
        self.preview.pack(side="right")
        self.total = tk.StringVar()
        ttk.Label(footer, textvariable=self.total).pack(side="right", padx=14)
        self.refresh()

    def close(self):
        if self.busy:
            self.detail.set("正在处理，请等待结果后再关闭窗口。")
            return
        self.pool.shutdown(wait=False)
        self.root.destroy()

    def chosen(self):
        return [row for row in self.rows.values() if row.get("checked")]

    def refresh(self):
        choices = self.chosen()
        total = sum(row["encoded_bytes"] for row in choices)
        self.total.set(f"已选 {len(choices)} 个 · {size(total)}")
        self.search.configure(state="disabled" if self.busy else "normal")
        self.more.configure(state="normal" if self.cursor and not self.busy else "disabled")
        self.preview.configure(state="normal" if choices and not self.busy and not self.readonly else "disabled")

    def run(self, action, callback, **params):
        self.busy = True
        self.refresh()
        task = self.pool.submit(mail.run, action, **params)

        def poll():
            if not task.done():
                self.root.after(100, poll)
                return
            self.busy = False
            result = task.result()
            if "error" in result:
                self.status.set("操作未完成")
                self.detail.set(result["error"])
            else:
                callback(result)
            self.refresh()

        self.root.after(100, poll)

    def load(self, more=False):
        filters = dict(subject=self.subject.get().strip(), sender=self.sender.get().strip(),
                       unread=self.unread.get())
        if more and filters != self.filters:
            self.detail.set("筛选条件已改变，请点击「查询清单」重新开始。")
            return
        if self.chosen() and not messagebox.askyesno("重新查询", "查询会清除当前勾选，继续吗？"):
            return
        self.status.set("正在查询…")

        def show(result):
            self.filters, self.cursor = filters, result["next"]
            self.tree.delete(*self.tree.get_children())
            self.rows.clear()
            for row in result["rows"]:
                key = self.tree.insert("", "end")
                self.rows[key] = row
                self.draw(key)
            self.status.set(f"本页 {result['count']} 封 · {len(self.rows)} 个附件 · 缺失 {result['missing']} 封")
            self.detail.set("单击行查看详情或勾选。每批最多 10 个，编码后合计不超过 25 MiB。"
                            if self.rows else "本页没有可列出的附件。可调整筛选条件或继续翻页。")

        self.run(scan, show, **filters, cursor=self.cursor if more else "")

    def draw(self, key):
        row = self.rows[key]
        tag, mark, state = "", "☑" if row.get("checked") else "☐", "可选择"
        if "saved_as" in row:
            tag, mark, state = "done", "✓", "已保存"
        elif "error" in row:
            tag, mark, state = "blocked", "—", "不可保存"
        elif row.get("failure"):
            tag, state = "blocked", "失败"
        elif self.readonly:
            mark, state = "—", "只读"
        self.tree.item(key, tags=(tag,), values=(
            mark, display(row["name"]), size(row["encoded_bytes"]), display(row["subject"]),
            display(row["sender"]), state,
        ))

    def toggle(self, key):
        if self.busy or key not in self.rows:
            return
        row = self.rows[key]
        info = row.get("error") or row.get("saved_as") or row.get("failure") or row["subdirectory"]
        self.detail.set(f"{display(row['name'])}  ·  {info}")
        if self.readonly or "selection" not in row or "saved_as" in row:
            return
        if not row.get("checked"):
            choices = self.chosen()
            if len(choices) >= 10 or sum(r["encoded_bytes"] for r in choices + [row]) > mail.mail_incoming.MAX_BATCH_WIRE:
                self.detail.set("超过每批 10 个或编码后合计 25 MiB 的限制，请分批保存。")
                return
        row["checked"] = not row.get("checked")
        self.draw(key)
        self.refresh()

    def report(self, title, text, confirm=None):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.geometry("700x420")
        dialog.grab_set()
        footer = ttk.Frame(dialog, padding=12)
        footer.pack(side="bottom", fill="x")
        box = ScrolledText(dialog, wrap="word", padx=12, pady=12)
        box.pack(expand=True, fill="both")
        box.insert("1.0", text)
        box.configure(state="disabled")
        ttk.Button(footer, text="取消" if confirm else "关闭", command=dialog.destroy).pack(side="left")
        if confirm:
            def submit():
                dialog.destroy()
                confirm()
            ttk.Button(footer, text="确认保存", command=submit).pack(side="right")
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    def choose(self):
        directory = filedialog.askdirectory(title="选择独立的本地 NTFS 下载目录", mustexist=True)
        if not directory:
            return
        try:
            root = mail.mail_incoming.attachment_root(directory)
        except mail.MailError as exc:
            self.detail.set(str(exc))
            return
        choices = self.chosen()
        summary = [f"下载到 {root}", f"{self.total.get()}，文件将随机命名，不自动打开。"]
        for i, row in enumerate(choices, 1):
            summary.append(f"{i}. {display(row['name'])}  ·  {size(row['encoded_bytes'])}\n"
                           f"{display(row['subject'])}  ·  {display(row['sender'])}\n→ {row['subdirectory']}")
        selections = [row["selection"] for row in choices]

        def save():
            self.status.set("正在核对并保存…")
            self.run(mail.download_attachments, self.finished, selections=selections, directory=root)

        self.report("核对附件和保存位置", "\n\n".join(summary), save)

    def finished(self, result):
        outcomes = {r["selection"]: r for r in result["results"]}
        self.status.set(f"已保存 {result['saved']} 个 · 失败 {result['failed']} 个")
        lines = [self.status.get()]
        for key, row in self.rows.items():
            outcome = outcomes.get(row.get("selection"))
            if outcome is None:
                continue
            if outcome["ok"]:
                row.update(checked=False, saved_as=outcome["saved_as"])
            else:
                row["failure"] = outcome["error"]
            self.draw(key)
            lines.append(f"{display(row['name'])}\n{outcome.get('saved_as') or outcome['error']}")
        self.detail.set("失败项仍被勾选，可核实后重试。" if result["failed"] else "单击已保存的行查看路径。")
        self.report("保存结果", "\n\n".join(lines))


def main():
    root = tk.Tk()
    Organizer(root)
    root.mainloop()


if __name__ == "__main__":
    main()
