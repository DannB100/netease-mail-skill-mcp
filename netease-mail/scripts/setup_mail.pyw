"""Local, interactive multi-account setup. No credentials in command lines or model inputs."""

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import messagebox, ttk

try:
    import mail_accounts
    import netease as mail
except ImportError:
    messagebox.showerror("网易邮箱", "缺少运行依赖，请先运行项目里的“安装或更新技能.cmd”。")
    raise SystemExit(1)

SEND_NOTICE = "安全提醒：所有类型邮箱（个人、VIP、企业及校园邮箱）发信均需本机人工预览并逐次确认。"


def profile_choices() -> list[tuple[str, str]]:
    """Return auto-detect first, followed by all manually selectable enterprise/campus presets."""
    choices = [(mail_accounts.AUTO_PROFILE, mail_accounts.AUTO_LABEL)]
    for preset_id, info in mail_accounts.list_profiles().items():
        choices.append((preset_id, getattr(info, "label", preset_id)))
    return choices


def _format_provider(info) -> str:
    lines = []
    label = getattr(info, "label", "")
    if label:
        lines.append(label)
    imap_host = getattr(info, "imap_host", "")
    imap_port = getattr(info, "imap_port", 0)
    if imap_host:
        lines.append(f"IMAP  ·  {imap_host}  ·  SSL/TLS  ·  {imap_port}")
    smtp_host = getattr(info, "smtp_host", "")
    smtp_port = getattr(info, "smtp_port", 0)
    if smtp_host:
        lines.append(f"SMTP  ·  {smtp_host}  ·  SSL/TLS  ·  {smtp_port}")
    return "\n".join(lines)


def endpoint_text(address: str, profile: str = mail_accounts.AUTO_PROFILE) -> str:
    """Describe fixed TLS endpoints for the address/preset without accepting arbitrary hosts."""
    user = address.strip()
    try:
        profile = mail_accounts.normalize_profile(profile)
    except mail.MailError as exc:
        return str(exc)
    if not user:
        if profile == mail_accounts.AUTO_PROFILE:
            return "输入完整邮箱地址后，核对下方的收发信服务器。"
        info = mail_accounts.list_profiles().get(profile)
        return _format_provider(info) if info is not None else "请选择服务区预设"
    try:
        info = mail_accounts.resolve_profile(user, profile)
    except mail.MailError as exc:
        return str(exc)
    return _format_provider(info)


def verify(address, code, profile=mail_accounts.AUTO_PROFILE):
    """Verify IMAP login using an Account object, then save to Windows Credential Manager."""
    user = address.strip() if isinstance(address, str) else ""
    secret_code = code.strip() if isinstance(code, str) else ""
    if not user or not secret_code:
        return "请填写完整邮箱地址和客户端授权码。"
    try:
        profile = mail_accounts.normalize_profile(profile)
        mail_accounts.resolve_profile(user, profile)
    except mail.MailError as exc:
        return str(exc)

    account = mail_accounts.Account(user, secret_code, profile)
    result = mail.run(mail.check, account=account)
    if not result["ok"]:
        return result["error"]
    try:
        mail_accounts.save_account(user, secret_code, profile=profile, target=mail.TARGET)
    except mail.MailError:
        return "验证成功，但 Windows 无法保存凭据。请检查凭据管理器。"
    return f"连接成功，收件箱共 {result['inbox_count']} 封。已保存到 Windows 凭据管理器并设为默认账号。"


def test_saved(account_id=None):
    """Test the default saved account (or a specific account_id) without modifying credentials."""
    if account_id is None:
        result = mail.run(mail.check)
    else:
        try:
            account = mail_accounts.get_account(account_id, target=mail.TARGET)
        except mail.MailError as exc:
            return str(exc)
        result = mail.run(mail.check, account=account)
    if result["ok"]:
        return f"已保存的账号连接正常，收件箱共 {result['inbox_count']} 封。未更改配置。"
    return result["error"]


def switch_default(account_id):
    """Switch the active default account in Windows Credential Manager."""
    try:
        chosen = mail_accounts.set_default(account_id, target=mail.TARGET)
    except mail.MailError as exc:
        return str(exc)
    label = mail_accounts.profile_label(chosen.profile)
    return f"已将默认账号切换为 {chosen.email}（{label}）。"


def remove_account(account_id):
    """Delete a single saved account without silently switching default to another account."""
    try:
        was_default = mail_accounts.delete_account(account_id, target=mail.TARGET)
        remaining = mail_accounts.list_accounts(mail.TARGET)
    except mail.MailError as exc:
        return str(exc)
    if not remaining:
        return "已删除该账号，本地已无此工具的凭据。如需撤销授权码，请在对应邮箱网页版操作。"
    if was_default:
        return "已删除原默认账号。为避免误用其他账号，未自动切换默认账号，请在列表中手动选择。"
    return "已删除选中账号，当前默认账号保持不变。如需撤销授权码，请在对应邮箱网页版操作。"


def _row_label(item: mail_accounts.AccountSummary) -> str:
    prefix = "[默认] " if item.is_default else "       "
    return f"{prefix}{item.email}  ·  {mail_accounts.profile_label(item.profile)}"


def main():
    root = tk.Tk()
    root.title("网易邮箱 · 多账号配置")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=14)
    frame.pack()

    ttk.Label(frame, text="网易邮箱多账号管理", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
    ttk.Label(
        frame,
        text="支持个人、VIP、上海海事大学学生邮箱自动识别，以及手动选择企业/高校服务区。\n"
        "所有账号凭据与默认选择均仅保存在当前用户的 Windows 凭据管理器中。",
        justify="left",
    ).pack(anchor="w", pady=(6, 6))
    ttk.Label(
        frame,
        text=SEND_NOTICE,
        foreground="#8a4b08",
        wraplength=520,
        justify="left",
    ).pack(anchor="w", pady=(0, 14))

    saved_box = ttk.LabelFrame(frame, text="已保存账号", padding=12)
    saved_box.pack(fill="x", pady=(0, 14))
    list_row = ttk.Frame(saved_box)
    list_row.pack(fill="x")
    account_list = tk.Listbox(list_row, width=66, height=3, exportselection=False)
    account_list.pack(side="left", fill="x", expand=True)
    scroll = ttk.Scrollbar(list_row, orient="vertical", command=account_list.yview)
    scroll.pack(side="right", fill="y")
    account_list.configure(yscrollcommand=scroll.set)

    saved_actions = ttk.Frame(saved_box)
    saved_actions.pack(fill="x", pady=(8, 0))

    form_box = ttk.LabelFrame(frame, text="添加或更新账号", padding=12)
    form_box.pack(fill="x", pady=(0, 12))

    ttk.Label(form_box, text="完整邮箱地址").pack(anchor="w")
    account_var = tk.StringVar()
    address_entry = ttk.Entry(form_box, textvariable=account_var, width=64)
    address_entry.pack(fill="x", pady=(3, 8))

    choices = profile_choices()
    id_to_label = dict(choices)
    label_to_id = {label: preset_id for preset_id, label in choices}

    ttk.Label(form_box, text="服务区预设（默认自动识别，企业和其他高校请手动选择）").pack(anchor="w")
    profile_var = tk.StringVar(value=choices[0][1])
    profile_combo = ttk.Combobox(
        form_box,
        textvariable=profile_var,
        values=[label for _, label in choices],
        state="readonly",
        width=61,
    )
    profile_combo.pack(fill="x", pady=(3, 6))

    endpoint_var = tk.StringVar()
    ttk.Label(form_box, textvariable=endpoint_var, foreground="#315d84", justify="left").pack(
        anchor="w", pady=(0, 10)
    )

    ttk.Label(form_box, text="客户端授权密码 / 授权码（请勿输入网页登录密码）").pack(anchor="w")
    secret_entry = ttk.Entry(form_box, show="●")
    secret_entry.pack(fill="x", pady=(3, 0))

    note_var = tk.StringVar(value="验证成功后会保存该账号并设为默认。验证失败不会修改或覆盖已有凭据。")
    ttk.Label(frame, textvariable=note_var, wraplength=520, justify="left").pack(anchor="w", pady=(0, 6))
    progress = ttk.Progressbar(frame, mode="indeterminate")
    progress.pack(fill="x", pady=(0, 12))

    summaries: list[mail_accounts.AccountSummary] = []
    pool = ThreadPoolExecutor(max_workers=1)

    def clear_secret():
        secret_entry.delete(0, "end")

    def current_profile() -> str:
        return label_to_id.get(profile_var.get(), mail_accounts.AUTO_PROFILE)

    def update_preview(*_args):
        clear_secret()
        endpoint_var.set(endpoint_text(account_var.get(), current_profile()))

    def selected_summary() -> mail_accounts.AccountSummary | None:
        sel = account_list.curselection()
        if not sel:
            return None
        idx = sel[0]
        return summaries[idx] if 0 <= idx < len(summaries) else None

    def refresh_accounts(select_id: str | None = None):
        nonlocal summaries
        account_list.delete(0, "end")
        try:
            summaries = mail_accounts.list_accounts(mail.TARGET)
        except mail.MailError as exc:
            summaries = []
            note_var.set(str(exc))
            return
        if not summaries:
            account_list.insert("end", "（尚未保存任何账号）")
            return
        selected_idx = None
        for idx, item in enumerate(summaries):
            account_list.insert("end", _row_label(item))
            if (
                select_id is not None
                and item.account_id == select_id
                or select_id is None
                and item.is_default
                and selected_idx is None
            ):
                selected_idx = idx
        if selected_idx is not None:
            account_list.selection_set(selected_idx)

    def on_select_account(_event=None):
        clear_secret()
        item = selected_summary()
        if item is None:
            return
        account_var.set(item.email)
        profile_var.set(id_to_label.get(item.profile, choices[0][1]))
        update_preview()

    def on_select_profile(_event=None):
        clear_secret()
        update_preview()

    def set_busy(busy: bool):
        state = "disabled" if busy else "normal"
        for widget in controls:
            if widget is profile_combo:
                widget.configure(state="disabled" if busy else "readonly")
            else:
                widget.configure(state=state)

    def finish(future, should_refresh: bool):
        if not future.done():
            root.after(120, finish, future, should_refresh)
            return
        progress.stop()
        note_var.set("操作失败，请检查本机配置。" if future.exception() else future.result())
        if should_refresh:
            refresh_accounts()
        set_busy(False)
        root.protocol("WM_DELETE_WINDOW", root.destroy)

    def start(task, *args, status="正在验证加密连接和收件箱访问权限，请稍候…", should_refresh=False):
        clear_secret()
        set_busy(True)
        note_var.set(status)
        progress.start(12)
        root.protocol("WM_DELETE_WINDOW", lambda: root.bell())
        root.after(120, finish, pool.submit(task, *args), should_refresh)

    def do_save():
        user = account_var.get().strip()
        code = secret_entry.get().strip()
        profile = current_profile()
        if not user or not code:
            note_var.set("请填写完整邮箱地址和客户端授权码。")
            return
        try:
            mail_accounts.resolve_profile(user, profile)
        except mail.MailError as exc:
            note_var.set(str(exc))
            return
        clear_secret()
        start(verify, user, code, profile, should_refresh=True)

    def do_test():
        item = selected_summary()
        clear_secret()
        if item is None or item.is_default:
            start(test_saved, None)
        else:
            start(test_saved, item.account_id)

    def do_switch():
        item = selected_summary()
        clear_secret()
        if item is None:
            note_var.set("请先在上方列表中选择一个已保存账号。")
            return
        note_var.set(switch_default(item.account_id))
        refresh_accounts(select_id=item.account_id)

    def do_delete():
        item = selected_summary()
        clear_secret()
        if item is None:
            note_var.set("请先在上方列表中选择要删除的账号。")
            return
        extra = "\n该账号当前为默认账号，删除后不会自动切换到其他账号。" if item.is_default else ""
        if not messagebox.askyesno(
            "删除单个账号",
            f"仅删除账号 {item.email} 保存在当前 Windows 用户下的凭据？邮箱中的邮件不受影响。{extra}",
        ):
            return
        note_var.set(remove_account(item.account_id))
        account_var.set("")
        profile_var.set(choices[0][1])
        update_preview()
        refresh_accounts()

    set_default_btn = ttk.Button(saved_actions, text="设为默认账号", command=do_switch)
    set_default_btn.pack(side="left")
    test_btn = ttk.Button(saved_actions, text="测试已保存账号", command=do_test)
    test_btn.pack(side="left", padx=8)
    delete_btn = ttk.Button(saved_actions, text="删除单个账号", command=do_delete)
    delete_btn.pack(side="right")

    bottom = ttk.Frame(frame)
    bottom.pack(fill="x")
    submit_btn = ttk.Button(bottom, text="添加 / 验证并保存", command=do_save)
    submit_btn.pack(side="right")

    controls = [
        account_list,
        set_default_btn,
        test_btn,
        delete_btn,
        address_entry,
        profile_combo,
        secret_entry,
        submit_btn,
    ]
    account_var.trace_add("write", update_preview)
    account_list.bind("<<ListboxSelect>>", on_select_account)
    profile_combo.bind("<<ComboboxSelected>>", on_select_profile)
    secret_entry.bind("<Return>", lambda _event: submit_btn.invoke())

    update_preview()
    refresh_accounts()
    address_entry.focus_set()
    root.mainloop()
    pool.shutdown()


if __name__ == "__main__":
    main()
