# 网易邮箱只读助手

在 Windows 上用 Codex Skill 或本地 stdio MCP 查收邮件。两个入口共用一个已验证的个人邮箱账号，只访问收件箱。支持 163.com、126.com、yeah.net、vip.163.com、vip.126.com、188.com。暂未支持自定义企业域名。

## 首次使用

1. 在[网易邮箱网页版](https://mail.163.com/)进入「设置 → POP3/SMTP/IMAP」，开启 IMAP/SMTP 服务，按提示生成客户端授权码。可参考[授权码操作说明](https://consumer.huawei.com/cn/support/content/zh-cn00406699/)。
2. 双击项目中的 **配置网易邮箱.cmd**，填写完整邮箱地址和客户端授权码，点击「验证并保存」。工具会用 TLS 连接 993 端口，发送[网易要求的 IMAP ID](https://help.mail.yeah.net/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2eda07326646e6eb0)，只读打开收件箱并显示邮件总数。验证失败会保留原配置。
3. 在已安装技能的 Codex 中新开对话，试试「用 $netease-mail 总结今天的未读邮件，列出我需要回复的事项，并保留未读状态」。如果没有发现新技能，重启 Codex。

授权码无需发到对话中。它保存在当前 Windows 用户的凭据管理器中，目标名称为 `netease-mail/imap/v1`。[同一用户会话下的其他程序也可能访问凭据](https://learn.microsoft.com/en-us/windows/win32/api/wincred/ns-wincred-credentialw)。只将本工具接入可信的智能体，查到的邮件会进入智能体上下文。只读限制由工具实现，授权码本身可能允许更多操作。停止使用时，可在配置窗口删除本地凭据，并在网易网页版撤销对应授权码。

## 在另一台 Windows 电脑安装

使用 Python 3.12 及其 Tk 组件。以下 PowerShell 命令均在项目根目录运行。只用 Skill 时需要 pywin32，安装前请确认目标目录为空。

```powershell
python -m pip install pywin32
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }
$dest = Join-Path $base "skills\netease-mail"
if (Test-Path $dest) { throw "技能目录已存在，请先检查" }
New-Item -ItemType Directory -Force (Split-Path $dest)
Copy-Item -Recurse .\netease-mail $dest
```

## 可选的 MCP 接入

首次从 GitHub 下载后，在项目根目录运行以下两条命令准备 MCP 环境。已有可用的 .venv 时可跳过。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

在支持 stdio 的客户端中，将 command 设为项目下 `.venv\Scripts\python.exe` 的绝对路径，将 `netease-mail\scripts\mail_server.py` 的绝对路径作为唯一参数。用下面的命令输出本机 JSON 配置，合并到客户端已有的 mcpServers 中。

```powershell
@{ mcpServers = @{ "netease-mail" = @{
  command = (Resolve-Path .\.venv\Scripts\python.exe).Path
  args = @((Resolve-Path .\netease-mail\scripts\mail_server.py).Path)
} } } | ConvertTo-Json -Depth 5
```

也可通过 Codex CLI 单独注册 MCP。已使用 Skill 时可以跳过。

```powershell
codex mcp add netease-mail -- (Resolve-Path .\.venv\Scripts\python.exe).Path (Resolve-Path .\netease-mail\scripts\mail_server.py).Path
```

| MCP 工具 | 用途 |
| --- | --- |
| check_inbox | 验证连接，返回收件箱邮件总数 |
| search_mail | 用 unread、since、before、sender、subject 筛选邮件头，返回 ref。用 cursor 翻页 |
| read_mail | 用 ref 获取正文与附件名，使用 offset 续读 |

日期按服务器收件日计算，含起始日、不含截止日。主题和发件人按子串匹配。每页最多扫描 200 封，若 next_cursor 非空仍可继续。通过 EXAMINE 和 [BODY.PEEK](https://www.rfc-editor.org/rfc/rfc9051.html#section-6.4.5) 读取，不发送、删除或标记。读取正文时最多获取原始邮件前 4 MiB，可能包含附件数据，工具不保存附件或向模型返回附件内容。partial_message 为真时，正文或附件名可能不全。

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
python -X utf8 .\netease-mail\scripts\netease.py check
python -X utf8 .\netease-mail\scripts\netease.py search --unread --limit 5
```

第一条命令使用本地模拟邮箱和独立的临时凭据，不访问真实邮箱。后两条命令在配置后连接真实邮箱。若连接超时，请检查网络或代理是否支持 IMAP 的 TCP 993 端口。若登录失败，请检查服务开关、完整地址和授权码。
