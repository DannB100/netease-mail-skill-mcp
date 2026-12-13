"""Local, interactive setup. No credentials in command lines or model inputs."""

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import messagebox, ttk

try:
    import netease as mail
except ImportError:
    messagebox.showerror("网易邮箱", "请先在终端运行 python -m pip install pywin32")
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


def main():
    root = tk.Tk()
    root.title("网易邮箱 · 只读连接")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=22)
    frame.pack()
    ttk.Label(frame, text="连接网易邮箱", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
    ttk.Label(
        frame,
        text="先在网页版设置中开启 IMAP/SMTP，生成客户端授权码。\n"
        "支持 163、126、yeah.net、VIP 163、VIP 126 和 188。",
        justify="left",
    ).pack(anchor="w", pady=(8, 18))
    ttk.Label(frame, text="完整邮箱地址").pack(anchor="w")
    address = ttk.Entry(frame, width=52)
    address.pack(fill="x", pady=(3, 12))
    address.focus_set()
    ttk.Label(frame, text="客户端授权码（请勿输入网页登录密码）").pack(anchor="w")
    secret = ttk.Entry(frame, show="●")
    secret.pack(fill="x", pady=(3, 12))
    note = tk.StringVar(value="验证时只检查收件箱数量。成功后会替换本用户之前保存的账号。")
    ttk.Label(frame, textvariable=note, wraplength=380, justify="left").pack(anchor="w", pady=(0, 12))
    pool = ThreadPoolExecutor(max_workers=1)

    def finish(future):
        if not future.done():
            root.after(120, finish, future)
            return
        note.set("验证失败，请检查本机配置。" if future.exception() else future.result())
        for control in controls:
            control.configure(state="normal")
        root.protocol("WM_DELETE_WINDOW", root.destroy)

    def save():
        user, code = address.get().strip(), secret.get().strip()
        if not user or not code:
            note.set("请填写邮箱和授权码。")
            return
        secret.delete(0, "end")
        for control in controls:
            control.configure(state="disabled")
        note.set("正在验证加密连接和收件箱访问权限，请稍候…")
        root.protocol("WM_DELETE_WINDOW", lambda: root.bell())
        root.after(120, finish, pool.submit(verify, user, code))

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
    clear = ttk.Button(frame, text="删除本地凭据", command=remove)
    clear.pack(side="left")
    controls = [submit, clear, address, secret]
    root.mainloop()
    pool.shutdown()


if __name__ == "__main__":
    main()
