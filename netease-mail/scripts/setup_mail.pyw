"""Local, interactive setup. No credentials in command lines or model inputs."""

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import messagebox, ttk

try:
    import netease as mail
except ImportError:
    messagebox.showerror("网易邮箱", "缺少运行依赖，请先运行项目里的“安装或更新技能.cmd”。")
    raise SystemExit(1)


def verify(address, code):
    result = mail.run(mail.check, account=(address, code))
    if not result["ok"]:
        return result["error"]
    cred = mail.win32cred
    try:
        cred.CredWrite(
            {
                "Type": cred.CRED_TYPE_GENERIC,
                "TargetName": mail.TARGET,
                "UserName": address,
                "CredentialBlob": code,
                "Persist": cred.CRED_PERSIST_LOCAL_MACHINE,
            },
            0,
        )
    except mail.pywintypes.error:
        return "验证成功，但 Windows 无法保存凭据。请检查凭据管理器。"
    return f"连接成功，收件箱共 {result['inbox_count']} 封。已保存到 Windows 凭据管理器，可以关闭窗口。"


def test_saved():
    result = mail.run(mail.check)
    if result["ok"]:
        return f"已保存的账号连接正常，收件箱共 {result['inbox_count']} 封。未更改配置。"
    return result["error"]


def main():
    root = tk.Tk()
    root.title("网易邮箱 · 个人与校园邮箱配置")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=24)
    frame.pack()
    ttk.Label(frame, text="连接网易邮箱", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
    ttk.Label(
        frame,
        text="上海海事大学学生邮箱请在「设置 → 客户端设置」生成授权密码。\n"
        "个人邮箱支持 163、126、yeah.net、VIP 163、VIP 126 和 188。",
        justify="left",
    ).pack(anchor="w", pady=(8, 18))
    ttk.Label(frame, text=f"完整邮箱地址（学生邮箱填写 学号@{mail.STUDENT_DOMAIN}）").pack(anchor="w")
    account = tk.StringVar()
    address = ttk.Entry(frame, textvariable=account, width=52)
    address.pack(fill="x", pady=(3, 4))
    endpoint = tk.StringVar(value="输入邮箱地址后自动选择加密收信服务器")
    ttk.Label(frame, textvariable=endpoint, foreground="#315d84").pack(anchor="w", pady=(0, 12))

    def preview(*_args):
        user = account.get().strip()
        try:
            host = mail.host_for(user)
        except mail.MailError:
            endpoint.set("请输入支持的完整地址" if user else "输入邮箱地址后自动选择加密收信服务器")
        else:
            label = f"IMAP  ·  {host}  ·  SSL/TLS  ·  {mail.IMAP_PORT}"
            if user.lower().endswith("@" + mail.STUDENT_DOMAIN):
                label += f"\nSMTP  ·  {mail.mail_sender.SMTP_HOST}  ·  SSL/TLS  ·  {mail.mail_sender.SMTP_PORT}"
            endpoint.set(label)

    account.trace_add("write", preview)
    address.focus_set()
    ttk.Label(frame, text="客户端授权密码 / 授权码（请勿输入网页登录密码）").pack(anchor="w")
    secret = ttk.Entry(frame, show="●")
    secret.pack(fill="x", pady=(3, 12))
    note = tk.StringVar(
        value="验证成功后会替换本机原有账号。已配置的用户可直接测试连接，无需重新输入授权码。"
    )
    ttk.Label(frame, textvariable=note, wraplength=400, justify="left").pack(anchor="w", pady=(0, 6))
    progress = ttk.Progressbar(frame, mode="indeterminate")
    progress.pack(fill="x", pady=(0, 14))
    pool = ThreadPoolExecutor(max_workers=1)

    def finish(future):
        if not future.done():
            root.after(120, finish, future)
            return
        progress.stop()
        note.set("验证失败，请检查本机配置。" if future.exception() else future.result())
        for control in controls:
            control.configure(state="normal")
        root.protocol("WM_DELETE_WINDOW", root.destroy)

    def start(task, *args):
        for control in controls:
            control.configure(state="disabled")
        note.set("正在验证加密连接和收件箱访问权限，请稍候…")
        progress.start(12)
        root.protocol("WM_DELETE_WINDOW", lambda: root.bell())
        root.after(120, finish, pool.submit(task, *args))

    def save():
        user, code = address.get().strip(), secret.get().strip()
        if not user or not code:
            note.set("请填写邮箱和授权码。")
            return
        try:
            mail.host_for(user)
        except mail.MailError as exc:
            note.set(str(exc))
            return
        secret.delete(0, "end")
        start(verify, user, code)

    def remove():
        if not messagebox.askyesno(
            "删除本地凭据", "删除此工具保存在当前 Windows 用户下的凭据？邮箱中的邮件不受影响。"
        ):
            return
        try:
            mail.win32cred.CredDelete(mail.TARGET, mail.win32cred.CRED_TYPE_GENERIC)
        except mail.pywintypes.error as exc:
            if exc.winerror != 1168:
                note.set("删除失败，请检查 Windows 凭据管理器。")
                return
        secret.delete(0, "end")
        address.delete(0, "end")
        note.set("本地已无此工具的凭据。如需撤销授权码，请在网易邮箱中操作。")

    submit = ttk.Button(frame, text="验证并保存", command=save)
    submit.pack(side="right")
    test = ttk.Button(frame, text="测试已保存账号", command=lambda: start(test_saved))
    test.pack(side="right", padx=8)
    clear = ttk.Button(frame, text="删除本地凭据", command=remove)
    clear.pack(side="left")
    controls = [submit, test, clear, address, secret]
    secret.bind("<Return>", lambda _event: submit.invoke())
    root.mainloop()
    pool.shutdown()


if __name__ == "__main__":
    main()
