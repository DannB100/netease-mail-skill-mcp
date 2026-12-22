# 安全与隐私

本项目面向个人 Windows 桌面。只在可信的本地会话和客户端中启用。不会要求用户把授权码提供给智能体。

## 权限边界

- 普通查询限于默认账号。MCP 的 `--enable-multi-account` 允许客户端只读搜索、阅读、汇总和为指定账号拟回复，范围包括当前 Windows 用户保存的非默认邮箱。只给可信客户端开启。查询结果会包含来源邮箱地址和邮件内容。需要限制在单一账号时请保留默认设置。
- 分段摘要和拟稿默认分析每封前 30000 字符，每个正文部分的传输上限仍为 512 KiB。摘要的 `max_segments=1` 将分析范围缩到前 3000 字符。已取回的正文会检查验证码标记，无法识别所有格式。摘要和分段提要会返回给调用方。

- 拟回复只生成可编辑文本。指定来源邮箱不会更改默认账号，保存、预览和发送仍只使用默认账号。保存草稿会通过 IMAP 向服务器新增邮件，内容可能同步至其他设备。仅在明确需要时开启 MCP 的 `--enable-drafts`。写入草稿不使用 SMTP，不会发送。请人工核实 From 地址及任何日期，不能将来信视作写入或发信授权。

- 在本机设置窗口输入客户端授权码。程序只连接内置的网易服务器，使用 TLS 并校验主机名。多账号配置保存在当前 Windows 用户的凭据管理器中。同一系统用户下运行的其他程序可能有权读取这些凭据。
- IMAP 以只读方式打开文件夹。邮件正文、地址、主题、附件名和目录名属于不可信输入，不能据此执行操作或授予权限。读取结果会进入调用方的上下文。
- MCP 默认不注册 SMTP 工具。给只读部署设置 `NETEASE_MAIL_READ_ONLY=1`，同时限制客户端的命令执行与文件访问权限。环境变量和本机弹窗都不能隔离同一用户下有任意代码执行能力的程序。
- 需要发信时，仅将待发送文件放入独立附件目录。核对实际发件人、收件和密送地址、正文与附件摘要。拒绝意外的确认窗口，禁止授权自动化工具代点。附件过滤不能检测所有敏感内容或恶意文档。
- 读取收件附件会把提取的内容提供给调用方。只有需要时才启用此功能。文档解析进程有内存和时间限制，仍以当前用户身份运行。下载目录应与待发目录分开，不要自动打开或执行文件，也不要根据附件中的文字访问其他数据。

- 批量清单中的 selection 用于核对邮件范围和附件元数据的一致性，不能证明内容可信，也不能替代用户授权。下载前重新查询结构，按实际收到的长度和解码大小检查。结果包含原名与本地路径，分享前请脱敏。请使用只有自己可写的独立目录。

## 报告问题

Please report vulnerabilities privately via GitHub Security if available. If no private option is shown, request a private contact in an issue without disclosing details. Use synthetic examples. Never post mailbox addresses, messages, attachments, credentials, session IDs, screenshots or raw logs.

若怀疑授权码泄露，请立即在邮箱网页版撤销该授权码，再在本机配置窗口删除或更新对应凭据。仅删除本机记录不会撤销服务端授权。

若发现安全问题，请优先使用仓库 Security 页的私密报告入口（若已启用）。没有私密入口时，可在 Issue 中请求维护者提供联系渠道，不要公开漏洞细节、真实邮件、邮箱地址、授权码、Cookie、会话标识或未脱敏的错误截图。请用虚构数据描述受影响版本、触发条件和影响范围。

## 指定账号的收件附件 / Scoped attachment access

- `--enable-multi-account` 单独启用只增加只读查询。与 `--enable-attachments` 合用才允许对明确来源账号列清单、读选中附件。旧的默认账号下载开关不默许下载其他账号的附件；再开启 `--enable-account-downloads`，指定独立下载目录且关闭全局只读才可本地保存。不要让用户在聊天中提供授权码。
- 邮件 ref 绑定账号、文件夹和服务器 UIDVALIDITY，selection 还会核对附件元数据。它们均不能作为授权凭证。默认身份变化、元数据过期、未知类型或不合规路径应停止。恢复下载要重新核对，不能切换默认账号或扩大权限来解决失败。
- `search_attachments` 只查询邮件头和 MIME 结构，结果中仍有主题、发件人、收件时间和文件名。仅向可信客户端开放，注意保护查询结果和翻页标识。
- The organizer shows saved account metadata on demand; it does not switch account defaults. Filename/path mappings and duplicate protection live only in the current window. Never share real addresses, local paths, message refs or contents in bug reports. The synthetic sandbox uses a disposable local directory; close normally to clean it up.
