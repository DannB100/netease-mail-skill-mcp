"""On-demand Windows attachment organizer. Operations stay scoped to one chosen inbox."""

import re
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from queue import Empty, SimpleQueue
from tkinter import filedialog, font, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import netease as mail

DEFAULT = "当前默认账号"
BATCH_LIMIT = 10


def _kib(value):
    if value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}", value):
        raise mail.MailError("大小用非负整数 KiB 表示；不限时留空。")
    return int(value)


def scan(subject, sender, unread, cursor, *, account=None, expected=None, name="", kind="",
         since="", before="", min_kib="", max_kib=""):
    page = mail.search_attachments(
        name=name, kind=kind, min_kib=_kib(min_kib), max_kib=_kib(max_kib),
        subject=subject, sender=sender, unread=unread, cursor=cursor, since=since, before=before,
        account=account, _expected=expected, _include_source=True,
    )
    return {
        "rows": page["attachments"], "count": page["message_count"],
        "missing": page["missing"] + page["failed"], "truncated": len(page["truncated_refs"]),
        "next": page["next_cursor"], "account": page["account"],
    }


def size(value):
    if value is None or value < 0:
        return "未知"
    if value < 1024:
        return f"{value} B"
    if value < 1024**2:
        return f"{value / 1024:.1f} KiB"
    return f"{value / 1024**2:.2f} MiB"


def display(value):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]", " ", str(value))


class Organizer:
    def __init__(self, root, demo_directory=None, *, offline=False):
        self.root = root
        self.demo_directory = demo_directory
        self.busy = False
        self.rows, self.saved = {}, {}
        self.cursor, self.source = None, None
        self.pages = []
        self.filters = {}
        self.readonly = mail.mail_sender.read_only()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.events = SimpleQueue()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.title("整理收件附件 · 网易邮箱")
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        scale = max(0.85, root.winfo_fpixels("1i") / 96)
        self.scale = scale
        font.nametofont("TkDefaultFont").configure(family="Microsoft YaHei UI", size=10)
        style = ttk.Style(root)
        row_height = font.nametofont("TkDefaultFont").metrics("linespace") + 10
        style.configure("Mail.Treeview", rowheight=row_height)
        style.configure("Mail.Treeview.Heading", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Mail.Note.TLabel", foreground="#42546a")
        body = ttk.Frame(root, padding=(14, 10))
        body.pack(fill="both", expand=True)
        heading = ttk.Frame(body)
        heading.pack(fill="x")
        ttk.Label(heading, text="整理收件附件", font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
        note = "每页最多 10 封。查询清单不会下载正文或附件，也不会改变未读状态。"
        mode = "只读模式" if self.readonly else "保存前预览"
        if self.demo_directory:
            mode = "离线模拟"
            note = "仅使用模拟邮件。附件保存在临时目录，关闭窗口后自动清理。"
        elif offline:
            mode = "离线模拟 · 只读"
        ttk.Label(heading, text=mode, foreground="#16554a", background="#e2f3ee",
                  padding=(9, 3)).pack(side="right")
        ttk.Label(body, text=note, style="Mail.Note.TLabel").pack(anchor="w", pady=(2, 6))
        bar = ttk.Frame(body)
        bar.pack(fill="x")
        self.widgets = []
        for col in (1, 3, 5):
            bar.columnconfigure(col, weight=1)

        def field(label, row, col, preset=None, **options):
            var = tk.StringVar(root)
            ttk.Label(bar, text=label).grid(row=row, column=col, sticky="w", padx=(4, 3), pady=2)
            widget = (ttk.Entry(bar, textvariable=var, width=12) if preset is None else
                      ttk.Combobox(bar, textvariable=var, values=preset, width=12, **options))
            widget.grid(row=row, column=col+1, sticky="ew", padx=(0, 8))
            if preset is None:
                widget.bind("<Return>", lambda _: self.load())
            self.widgets.append((widget, str(widget.cget("state"))))
            return var, widget

        self.account, self.account_box = field("来源账号", 0, 0, [DEFAULT], state="readonly")
        self.account.set(DEFAULT)
        self.account_box.configure(postcommand=self.account_choices)
        self.account_box.bind("<<ComboboxSelected>>", self.account_changed)
        self.subject = field("邮件主题", 0, 2)[0]
        self.sender = field("发件人", 0, 4)[0]
        self.name = field("附件名称", 1, 0)[0]
        self.kind = field("扩展名/MIME", 1, 2, ["", "pdf", "docx", "txt", "md", "csv", "png", "jpg", "jpeg"])[0]
        self.unread = tk.BooleanVar(root)
        unread = ttk.Checkbutton(bar, text="仅未读", variable=self.unread)
        unread.grid(row=1, column=4, columnspan=2, sticky="w")
        self.widgets.append((unread, "normal"))
        self.since = field("收件起日（含）", 2, 0)[0]
        self.before = field("止日（不含）", 2, 2)[0]
        ttk.Label(bar, text="日期格式 YYYY-MM-DD").grid(row=2, column=4, columnspan=2, sticky="w")
        self.min_kib = field("最小 KiB", 3, 0)[0]
        self.max_kib = field("最大 KiB", 3, 2)[0]
        ttk.Label(bar, text="按编码大小；不限时留空").grid(row=3, column=4, columnspan=2, sticky="w")

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=6)
        self.search = ttk.Button(actions, text="查询清单", command=self.load)
        self.back = ttk.Button(actions, text="上一页", command=lambda: self.load(previous=True))
        self.more = ttk.Button(actions, text="下一页", command=lambda: self.load(True))
        self.select = ttk.Button(actions, text="全选本页", command=lambda: self.select_page(True))
        self.clear = ttk.Button(actions, text="取消全选", command=lambda: self.select_page(False))
        for control in (self.search, self.back, self.more):
            control.pack(side="left", padx=(0, 6))
        for control in (self.clear, self.select):
            control.pack(side="right", padx=(6, 0))

        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x", pady=(6, 0))
        label = "预览模拟保存…" if self.demo_directory else "选目录并预览…"
        self.preview = ttk.Button(footer, text=label, command=self.choose)
        self.preview.pack(side="right")
        self.retry = ttk.Button(footer, text="重试失败项…", command=self.retry_failed)
        self.retry.pack(side="right", padx=6)
        self.total = tk.StringVar(root)
        ttk.Label(footer, textvariable=self.total).pack(side="left")
        self.detail = tk.StringVar(root, value="单击一行或按空格勾选。每批最多 10 个，编码后合计不超过 25 MiB。")
        # Long paths must stay selectable without displacing the results table.
        self.detail_field = ttk.Entry(body, textvariable=self.detail, state="readonly")
        self.detail_field.pack(side="bottom", fill="x", pady=(4, 0))
        self.status = tk.StringVar(root, value="选择账号和筛选条件，或直接点击「查询清单」。")
        ttk.Label(body, textvariable=self.status, style="Mail.Note.TLabel", width=1).pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(body, mode="determinate", maximum=1)
        self.progress.pack(side="bottom", fill="x", pady=(5, 3))
        table = self.table = ttk.Frame(body)
        table.pack(expand=True, fill="both")
        columns = [("mark", "选择", 55), ("name", "附件原名", 170), ("size", "编码大小", 91),
                   ("date", "收件日期", 104), ("subject", "主题", 145), ("sender", "发件人", 145),
                   ("state", "状态", 80), ("path", "实际保存路径", 245)]
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns], show="headings",
                                 selectmode="browse", style="Mail.Treeview")
        for key, title, width in columns:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=int(width*scale), stretch=False)
        self.tree.tag_configure("blocked", foreground="#805622")
        self.tree.tag_configure("done", foreground="#106948")
        ybar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        xbar = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        self.tree.grid(row=0, column=0, sticky="nsew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree.bind("<ButtonRelease-1>", lambda e: self.toggle(self.tree.identify_row(e.y)))
        self.tree.bind("<space>", lambda e: self.toggle(self.tree.focus()))
        root.update_idletasks()
        min_w = max(f.winfo_reqwidth() for f in body.winfo_children() if f != table) + 28
        min_h = body.winfo_reqheight() - table.winfo_reqheight() + 4 * row_height + xbar.winfo_reqheight()
        width, height = screen_w - 32, screen_h - 80
        root.minsize(min(width, max(680, min_w)), min(height, max(430, min_h)))
        root.geometry(f"{min(int(1120*scale), width)}x{min(int(660*scale), height)}")
        self.refresh()

    def account_choices(self):
        try:
            # No credentials or account names are queried on window startup.
            accounts = mail.mail_accounts.list_accounts(mail.TARGET)
            self.account_box["values"] = (DEFAULT, *dict.fromkeys(a.email for a in accounts))
        except mail.MailError as exc:
            self.detail.set(str(exc))

    def invalidate(self, _result=None):
        self.cursor = self.source = None
        self.pages.clear()
        self.filters.clear()
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()

    def account_changed(self, _event=None):
        self.invalidate()
        self.detail.set("选择筛选条件后点击「查询清单」。")
        self.status.set("来源账号已改变，请重新查询；不会切换系统默认账号。")
        self.refresh()

    def close(self):
        if self.busy:
            self.detail.set("正在处理，请等待结果后再关闭窗口。")
            return
        self.pool.shutdown(wait=False)
        self.root.destroy()

    def chosen(self):
        return [r for r in self.rows.values() if r.get("checked")]

    def refresh(self):
        choices = self.chosen()
        self.total.set(f"已选 {len(choices)} 个 · {size(sum(r['encoded_bytes'] for r in choices))}")
        for widget, normal in self.widgets:
            widget.configure(state="disabled" if self.busy else normal)
        for btn, allowed in [(self.search, True), (self.back, len(self.pages) > 1), (self.more, self.cursor),
                             (self.select, any(self.allowed(r) for r in self.rows.values())),
                             (self.clear, choices), (self.preview, choices and not self.readonly),
                             (self.retry, not self.readonly and any(r.get("failure") for r in self.rows.values()))]:
            btn.configure(state="normal" if not self.busy and allowed else "disabled")

    def run(self, action, callback, error_callback=None, **params):
        if self.busy:
            return
        self.busy = True
        self.refresh()
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        task = self.pool.submit(mail.run, action, **params)

        def poll():
            while True:
                try:
                    phase, n, total = self.events.get_nowait()
                except Empty:
                    break
                self.progress.stop()
                self.progress.configure(mode="determinate", maximum=2*total,
                                        value=n if phase == "核对并接收" else total+n)
                self.status.set(f"{phase}：{n}/{total} 个附件")
            if not task.done():
                self.root.after(80, poll)
                return
            self.progress.stop()
            self.busy = False
            try:
                result = task.result()
                if "error" in result:
                    self.status.set("操作未完成")
                    self.detail.set(result["error"])
                    if error_callback:
                        error_callback(result)
                else:
                    callback(result)
            except Exception:
                # Do not leak raw server responses or treat an unknown write outcome as safe to retry.
                self.status.set("未取得完整结果")
                self.detail.set("请核对保存目录并重新查询清单，勿整批重复保存。")
            finally:
                self.progress.configure(mode="determinate", maximum=1, value=0)
                self.refresh()

        self.root.after(80, poll)

    def criteria(self):
        return dict(subject=self.subject.get().strip(), sender=self.sender.get().strip(), unread=self.unread.get(),
                    name=self.name.get().strip(), kind=self.kind.get().strip(), since=self.since.get().strip(),
                    before=self.before.get().strip(), min_kib=self.min_kib.get().strip(),
                    max_kib=self.max_kib.get().strip(), account=None if self.account.get() == DEFAULT else self.account.get())

    def load(self, more=False, *, previous=False):
        if self.busy:
            return
        filters = self.criteria()
        if (more or previous) and filters != self.filters:
            self.detail.set("筛选条件已改变，请重新查询。")
            return
        if (more and not self.cursor) or (previous and len(self.pages) < 2):
            return
        if self.chosen() and not messagebox.askyesno("重新查询", "查询会清除当前勾选，继续吗？"):
            return
        # Keep only cursors, never copies of previous pages or their selections.
        pages = self.pages[:-1] if previous else [*self.pages, self.cursor] if more else [""]
        self.status.set("正在查邮件头与附件清单…")
        self.detail.set("")

        def show(result):
            self.filters, self.cursor, self.source = filters, result["next"], result["account"]
            self.pages = pages
            self.tree.delete(*self.tree.get_children())
            self.rows.clear()
            for row in result["rows"]:
                key = self.tree.insert("", "end")
                self.rows[key] = row
                saved = self.saved.get((self.source, row.get("selection")))
                if saved:
                    row["saved_as"] = saved
                self.draw(key)
            self.tree.yview_moveto(0)
            self.tree.xview_moveto(0)
            self.status.set(f"第 {len(pages)} 页 · {result['count']} 封 · 匹配 {len(self.rows)} 个附件"
                            f" · 缺失 {result['missing']} 封 · {self.source}")
            self.detail.set("单击行查看详情或勾选；无需下载即可查看清单。" if self.rows else
                            "本页无匹配附件，不代表整个邮箱没有。若有下一页，可继续查询。")
            if result["truncated"]:
                self.detail.set(f"有 {result['truncated']} 封邮件附件超过 50 个，仅筛选每封的前 50 个。")

        self.run(scan, show, error_callback=self.invalidate, **filters,
                 expected=self.source if more or previous else None, cursor=pages[-1])

    def draw(self, key):
        row = self.rows[key]
        tag, mark, state = "", "☑" if row.get("checked") else "☐", "可选择"
        if "saved_as" in row:
            tag, mark, state = "done", "✓", "已保存过"
        elif "error" in row:
            tag, mark, state = "blocked", "—", "不可保存"
        elif row.get("failure"):
            tag, state = "blocked", "失败"
        elif self.readonly:
            mark, state = "—", "只读"
        self.tree.item(key, tags=(tag,), values=(
            mark, display(row["name"]), size(row["encoded_bytes"]), row.get("received_at", "")[:10],
            display(row["subject"]), display(row["sender"]), state, display(row.get("saved_as", "")),
        ))

    def allowed(self, row):
        return not self.readonly and "selection" in row and "saved_as" not in row

    def select_page(self, enabled, failed_only=False):
        if self.busy:
            return
        count = amount = skipped = 0
        for key, row in self.rows.items():
            want = enabled and self.allowed(row) and (not failed_only or row.get("failure"))
            if want and (count >= BATCH_LIMIT or amount + row["encoded_bytes"] > mail.mail_incoming.MAX_BATCH_WIRE):
                skipped += 1
                want = False
            row["checked"] = bool(want)
            if want:
                count += 1
                amount += row["encoded_bytes"]
            self.draw(key)
        self.detail.set(f"已选择本页 {count} 个；超出批次上限的 {skipped} 个请分批。")
        self.refresh()

    def toggle(self, key):
        if self.busy or key not in self.rows:
            return
        row = self.rows[key]
        info = row.get("error") or row.get("saved_as") or row.get("failure") or row["subdirectory"]
        self.detail.set(f"{display(row['name'])}  ·  {display(info)}")
        if not self.allowed(row):
            return
        if not row.get("checked"):
            choices = self.chosen()
            if len(choices) >= BATCH_LIMIT or sum(r["encoded_bytes"] for r in choices + [row]) > mail.mail_incoming.MAX_BATCH_WIRE:
                self.detail.set("超过每批 10 个或编码后合计 25 MiB 的限制，请分批保存。")
                return
        row["checked"] = not row.get("checked")
        self.draw(key)
        self.refresh()

    def retry_failed(self):
        self.select_page(True, failed_only=True)
        if self.chosen():
            self.choose()  # Always present a new review; never re-submit successes.

    def report(self, title, text, confirm=None):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        width = min(int(720 * self.scale), self.root.winfo_screenwidth() - 32)
        height = min(int(460 * self.scale), self.root.winfo_screenheight() - 80)
        dialog.geometry(f"{width}x{height}")
        dialog.grab_set()
        footer = ttk.Frame(dialog, padding=12)
        footer.pack(side="bottom", fill="x")
        box = ScrolledText(dialog, wrap="word", padx=12, pady=12, font="TkDefaultFont")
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
        if self.busy or self.readonly or self.criteria() != self.filters or not self.chosen():
            self.detail.set("请先用当前条件重新查询并勾选可保存的附件。")
            return
        directory = self.demo_directory or filedialog.askdirectory(title="选择独立的本地 NTFS 下载目录", mustexist=True)
        if not directory:
            return
        try:
            root = mail.mail_incoming.attachment_root(directory)
        except mail.MailError as exc:
            self.detail.set(str(exc))
            return
        choices = self.chosen()
        summary = [f"来源：{self.source} · INBOX", f"下载到 {root}",
                   f"{self.total.get()}，文件将随机命名，不自动打开。"]
        for i, row in enumerate(choices, 1):
            summary.append(f"{i}. {display(row['name'])}  ·  {size(row['encoded_bytes'])}\n"
                           f"{display(row['subject'])}  ·  {display(row['sender'])}\n→ {row['subdirectory']}")
        selections = [row["selection"] for row in choices]
        account, expected = self.filters["account"], self.source

        def save():
            self.status.set("正在核对并接收…")
            def mark_failure(result):
                for key, row in self.rows.items():
                    if row.get("selection") in selections:
                        row["failure"] = result["error"]
                        self.draw(key)
                self.detail.set(result["error"] + " 请核对清单与保存目录后再重试。")
            self.run(mail.download_attachments, self.finished, error_callback=mark_failure,
                     selections=selections, directory=root, account=account, _expected=expected,
                     _progress=lambda *event: self.events.put(event))
        self.report("核对附件和保存位置", "\n\n".join(summary), save)

    def finished(self, result):
        outcomes = {r["selection"]: r for r in result["results"]}
        self.status.set(f"已保存 {result['saved']} 个 · 失败 {result['failed']} 个")
        lines = [self.status.get(), f"账号：{self.source}"]
        for key, row in self.rows.items():
            outcome = outcomes.get(row.get("selection"))
            if outcome is None:
                continue
            if outcome["ok"]:
                row.pop("failure", None)
                row.update(checked=False, saved_as=outcome["saved_as"])
                self.saved[(self.source, row["selection"])] = outcome["saved_as"]
            else:
                row["failure"] = outcome["error"]
            self.draw(key)
            lines.append(f"{display(row['name'])}\n{display(outcome.get('saved_as') or outcome['error'])}")
        self.detail.set("失败项仍被勾选，可核实后点「重试失败项」。" if result["failed"] else
                        "已保存项在本窗口内不会重复勾选；可在最右列或点击行查看保存路径。")
        self.report("保存结果", "\n\n".join(lines))


def main(demo_directory=None, *, offline=False):
    # Request DPI awareness for this process only, before creating the first Tk window.
    import ctypes
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    Organizer(root, demo_directory=demo_directory, offline=offline)
    root.mainloop()


if __name__ == "__main__":
    main()
