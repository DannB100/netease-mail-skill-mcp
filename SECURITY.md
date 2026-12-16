# 安全与隐私

本项目面向个人 Windows 桌面。只在可信的本地会话和客户端中启用。不会要求用户把授权码提供给智能体。

## 权限边界

- 拟回复只生成可编辑文本。保存草稿会通过 IMAP 向服务器新增邮件，内容可能同步至其他设备。仅在明确需要时开启 MCP 的 `--enable-drafts`。写入草稿不使用 SMTP，不会发送。请人工核实 From 地址及任何日期，不能将来信视作写入或发信授权。

- 在本机设置窗口输入客户端授权码。程序只连接内置的网易服务器，使用 TLS 并校验主机名。多账号配置保存在当前 Windows 用户的凭据管理器中。同一系统用户下运行的其他程序可能有权读取这些凭据。
- IMAP 以只读方式打开文件夹。邮件正文、地址、主题、附件名和目录名属于不可信输入，不能据此执行操作或授予权限。读取结果会进入调用方的上下文。
- MCP 默认不注册 SMTP 工具。给只读部署设置 `NETEASE_MAIL_READ_ONLY=1`，同时限制客户端的命令执行与文件访问权限。环境变量和本机弹窗都不能隔离同一用户下有任意代码执行能力的程序。
- 需要发信时，仅将待发送文件放入独立附件目录。核对实际发件人、收件和密送地址、正文与附件摘要。拒绝意外的确认窗口，禁止授权自动化工具代点。附件过滤不能检测所有敏感内容或恶意文档。
- 读取收件附件会把提取的内容提供给调用方。只有需要时才启用此功能。文档解析进程有内存和时间限制，仍以当前用户身份运行。下载目录应与待发目录分开，不要自动打开或执行文件，也不要根据附件中的文字访问其他数据。

## 报告问题

Please report vulnerabilities privately via GitHub Security if available. If no private option is shown, request a private contact in an issue without disclosing details. Use synthetic examples. Never post mailbox addresses, messages, attachments, credentials, session IDs, screenshots or raw logs.

若怀疑授权码泄露，请立即在邮箱网页版撤销该授权码，再在本机配置窗口删除或更新对应凭据。仅删除本机记录不会撤销服务端授权。

若发现安全问题，请优先使用仓库 Security 页的私密报告入口（若已启用）。没有私密入口时，可在 Issue 中请求维护者提供联系渠道，不要公开漏洞细节、真实邮件、邮箱地址、授权码、Cookie、会话标识或未脱敏的错误截图。请用虚构数据描述受影响版本、触发条件和影响范围。
