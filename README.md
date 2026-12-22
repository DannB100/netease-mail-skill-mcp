# 网易邮箱助手

[**下载 Windows 安装包**](https://github.com/DannB100/netease-mail-skill-mcp/releases/latest/download/netease-mail-windows.zip) · [English](README.en.md) · [快速开始](#快速开始) · [授权码与账号配置](#授权码与账号配置) · [支持的账号](#支持的账号) · [Windows 测试](https://github.com/DannB100/netease-mail-skill-mcp/actions/workflows/tests.yml) · [MIT](LICENSE)

在 Windows 上用自然语言处理网易邮箱。可以在 Codex 中安装 Skill，在支持本地 stdio 的客户端中接入 MCP，或直接使用 Python 命令行。平时使用默认账号，也可按需[跨账号搜索](#跨账号搜索)。

> **默认只读** · MCP 默认只开放查询和拟稿。跨账号访问、保存草稿、获取附件和发送邮件分别开启。发送前须在本机逐封确认。授权码只填在本机配置窗口，切勿粘贴到聊天或 Issue。

**v1.2.0** 新增[跨账号摘要](#跨账号摘要)、[待回复核对](#哪些发出的邮件可能还没收到回复)和[邮件会话时间线](#邮件会话时间线)。从旧版升级时，先把新版 ZIP 解压到新目录。使用 Skill 时重新运行「安装或更新技能.cmd」，然后开启新对话。使用 MCP 时请按下方说明安装依赖，将客户端的脚本路径指向新目录并重启。已保存的邮箱无需重新添加。

| 可以这样问 | 会得到什么 |
| --- | --- |
| 最近五封未读邮件里，有哪些事需要我处理？ | 待办、截止时间和对应原文片段 |
| 找到提及项目验收的邮件，帮我拟一封回复。 | 可编辑的草稿，不自动保存或发送 |
| 查查上次发出的邮件有没有回信。 | 按 Message-ID 核对已发送副本、关联邮件和可能的状态通知 |

**v1.3.0-rc.3 候选版**　长信自动分段，可用收到原信的账号拟回复。也可以用[附件整理器](#批量整理收件附件)按邮箱筛选和勾选文件。以下新功能可在本版源码或候选包中体验。顶部链接仍指向最新正式版。参见[更新记录](CHANGELOG.md)。

## 先用模拟邮箱试一试

![离线摘要示意，3 封未读中有 1 项待办，周报截止时间为下周五 17 点](docs/digest.gif)

在 Windows 上安装 Python 3.11–3.13，将仓库 ZIP 完整解压，在项目根目录打开 PowerShell。首次安装依赖需要联网，示例运行时不连接真实邮箱。

~~~powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-skill.txt
& $py -X utf8 tests\offline.py digest --unread --limit 3
& $py -X utf8 tests\offline.py search-attachments --account demo@126.com --kind csv
~~~

第一个示例中，周报要求「下周五 17 点」前提交，但无需回信。第二个示例在另一个模拟邮箱里找到「课程安排.csv」，只列文件信息。连接自己的邮箱请看[快速开始](#快速开始)。

### 两个邮箱，一封长信

「看一下两个邮箱的未读邮件。哪封要回？请用收信的账号拟个简短回复，先别答应参加。」

下面的演示使用两个模拟邮箱。`--long-demo` 会把摄影课通知的回复要求放到第 3000 个字符之后。在 PowerShell 中继续执行。

~~~powershell
$demo = "tests\offline.py"
$page = & $py -X utf8 $demo --long-demo digest --all-accounts --unread --priority-first --limit 2 | ConvertFrom-Json
$page.messages | Format-Table account, subject, @{n="reply";e={$_.reply_signal.status}}
$course = $page.messages | Where-Object { $_.account -eq "demo@126.com" -and $_.subject -eq "课程安排" }
$course.segments | Format-Table index, summary
$preview = & $py -X utf8 $demo --long-demo draft-reply $course.ref --account $course.account --folder $page.folder --style concise | ConvertFrom-Json
$preview.draft
$preview | Format-List threaded, saved, sent, review_notes
~~~

周报仍有提交任务，但无需回复。课程通知第二段有「周四 18:00 前回复确认是否参加」。草稿的发件人是 `demo@126.com`，模拟默认账号仍是 `demo@163.com`，`saved` 和 `sent` 均为 `false`。`--long-demo` 只属于模拟脚本，真实邮箱的 `digest` 会自动分段。

独立项目，与网易及相关学校无官方隶属关系。由 DannB100 以 [MIT 许可证](LICENSE) 发布源码。参阅[安全与隐私](SECURITY.md)和[参与开发](CONTRIBUTING.md)。

## 支持的账号

| 邮箱类型 | 窗口中的选择 | IMAP（TLS 993） | SMTP（TLS） |
| --- | --- | --- | --- |
| 163、126、yeah.net 个人邮箱 | 自动识别 | imap.邮箱域名 | smtp.邮箱域名 · 465 |
| vip.163.com、vip.126.com、188.com | 自动识别 | imap.邮箱域名 | smtp.邮箱域名 · 465 |
| 旧后缀 vip.188.com（兼容尝试） | 自动识别 | imap.188.com | smtp.188.com · 465 |
| 上海海事大学学生邮箱 | 自动识别 | imaphz.qiye.163.com | smtphz.qiye.163.com · 994 |
| 网易企业 / 高校 · 通用 | qiye | imap.qiye.163.com | smtp.qiye.163.com · 994 |
| 网易企业 / 高校 · 杭州 | qiye-hz | imaphz.qiye.163.com | smtphz.qiye.163.com · 994 |
| 网易企业 · 海外 | qiye-hw | hwimap.qiye.163.com | hwsmtp.qiye.163.com · 994 |
| 网易免费企业邮 · 域名邮 | ym | imap.ym.163.com | smtp.ym.163.com · 994 |

自定义域名请按网页版「客户端设置」显示的收发信地址手动选择匹配项。窗口显示中文名称，表中英文标识供维护者核对。工具不会根据企业域名拼接主机、跨服务器重试密码或关闭证书校验。若组织使用其他服务器、专有登录或禁用客户端访问，当前无法直接连接。旧后缀 vip.188.com 沿用 188 服务地址，尚未用该类真实账号登录验证。

可参阅[网易个人邮箱帮助](https://help.mail.yeah.net/searchFAQ.do?m=search&word=SMTP)、[网易 VIP 的 IMAP 参数](https://help.vip.188.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac205fa9c38aad06acb)和[企业邮参数参考](https://www.163email.com.cn/help/343)。实际权限由对应邮箱服务决定。

## 快速开始

使用 Windows 和带 Tk、pip 的 Python 3.11 或更新版本，推荐 Python 3.12。请先完整解压下载的项目。

1. 双击 **[安装或更新技能.cmd](安装或更新技能.cmd)**。它会为当前用户安装 IMAPClient、pywin32、pypdf 和 defusedxml，复制技能到 `%CODEX_HOME%\skills\netease-mail`。未设置 CODEX_HOME 时使用 `%USERPROFILE%\.codex`。更新时会将即将被覆盖的文件备份到同一 Codex 目录下的 `backups\netease-mail`，保留其他文件和账号配置。
2. 选择对应的网页版指南，生成该账号专用的客户端授权码。[163 个人邮箱](#163-个人邮箱) · [学校和企业邮箱](#学校和企业邮箱)
3. 双击 **[配置网易邮箱.cmd](配置网易邮箱.cmd)**，按[添加和切换账号](#添加和切换账号)完成验证。
4. 在 Codex 新对话里试试下面的指令。如果看不到技能，重启 Codex。

> 用 $netease-mail 汇总今天的未读邮件，列出发件人、待办和截止日期。没有写明截止日期的请注明。

> 在已发送中找上周发给或抄送给李四的合同邮件，按时间整理各封的关键变化。

> 找出上周正文提到“答辩时间”的邮件，列出命中片段和发件人。

> 读取这封邮件的第二个 PDF 附件，整理截止日期和提交要求，不保存文件。

只使用 MCP 时可跳过安装 Skill，先按下方说明准备虚拟环境，再配置邮箱。

## 授权码与账号配置

### 163 个人邮箱

1. 用电脑浏览器登录 [163 免费邮](https://mail.163.com/)。点击顶部邮箱地址右侧、通常在「手机App」左边的 **设置**。
2. 选择 **POP3/SMTP/IMAP**，找到 **IMAP/SMTP 服务**。若尚未开启，点击「开启」，按网页提示完成手机验证。只开启 POP3 无法使用本工具收信。
3. 如果开启服务后已显示授权码，直接使用这枚码。若服务已经开启但没有可用授权码，点击「新增授权密码」或「新增授权码」。如需填写设备名称，可填 `Codex-Windows`，方便以后单独撤销。
4. 在本机配置窗口输入完整地址，例如 `用户名@163.com`，选择「自动识别」。核对 IMAP 为 `imap.163.com`（SSL/TLS 993），SMTP 为 `smtp.163.com`（SSL/TLS 465）。

不同版本的菜单文字可能略有变化，可参考[授权码操作说明](https://consumer.huawei.com/cn/support/content/zh-cn00406699/)。126、yeah.net 和 VIP 用户请登录各自的网页版，服务地址见[支持的账号](#支持的账号)。

### 学校和企业邮箱

以上海海事大学学生邮箱为例，个人邮箱的菜单名称在这里可能找不到。

1. 登录[学校邮箱](https://mail.stu.shmtu.edu.cn/)，点击顶部 **设置 → 邮箱设置**。在左侧「账号安全」下方选择 **客户端设置**。
2. 确认「IMAP / SMTP协议」已勾选。在「非网易官方客户端安全管理（客户端授权密码）」中点击 **生成客户端授权密码**，按提示填写设备名称并完成验证。
3. 本机配置窗口需要完整的 `学号@stu.shmtu.edu.cn`，选择「自动识别」。核对 IMAP 为 `imaphz.qiye.163.com`（SSL/TLS 993），SMTP 为 `smtphz.qiye.163.com`（SSL/TLS 994）。

其他高校或企业自定义域名请按本单位网页显示的服务器选择匹配的服务区。若没有权限开启协议或生成授权码，请联系邮箱管理员。

### 添加和切换账号

<details>
<summary>配置窗口示例，账号均为虚构</summary>

![配置窗口示例，账号均为虚构](docs/setup.png)

</details>

1. 双击 **[配置网易邮箱.cmd](配置网易邮箱.cmd)**。在「添加或更新账号」中先填完整邮箱地址并选好服务区，最后把新码粘贴到「客户端授权密码 / 授权码」。切换账号或服务区会清空授权码输入框。
2. 点击 **添加 / 验证并保存**。看到「连接成功」和已保存提示才算完成。验证失败时旧配置会保留。添加第二个邮箱时，填写新地址和该邮箱自己的授权码，原账号可以保留。
3. 在「已保存账号」里核对默认标记。**测试已保存账号** 只验证选中账号能否收信。要改变后续查信、拟稿和发信使用的账号，请选中目标账号并点击 **设为默认账号**。删除默认账号后需要重新选择。
4. 若要分别检查当前默认账号的收发登录，在项目根目录运行以下命令。两条命令均不会发信。使用虚拟环境时将 `python` 换成 `.\.venv\Scripts\python.exe`。

~~~powershell
python -X utf8 .\netease-mail\scripts\netease.py check
python -X utf8 .\netease-mail\scripts\netease.py check-smtp
~~~

返回 `connected` 为 `true` 表示对应服务登录成功。若提示全局只读模式禁止 SMTP，收信仍可单独验证。

**更换或撤销授权码** 时，在对应邮箱网页版按设备名称找到旧授权并撤销。需要继续使用时，生成新码，在本机选中同一账号，重新「添加 / 验证并保存」。仅删除本机账号不会撤销服务器上的授权。请勿将授权码填入聊天、截图、命令行参数或 GitHub。

## 权限与隐私

- IMAP 使用固定服务器、TLS 993 和[网易要求的 IMAP ID](https://help.mail.yeah.net/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2eda07326646e6eb0)。工具仅使用 EXAMINE 打开文件夹，通过 [BODY.PEEK](https://www.rfc-editor.org/rfc/rfc9051.html#section-6.4.5) 读信以保留未读状态。没有删除、移动或标记工具。各类邮箱都使用 SMTP 发信。
- 先读取邮件头与 [MIME 结构](https://www.rfc-editor.org/rfc/rfc3501.html#section-7.4.2)，再按需取纯文本或 HTML 正文。根据服务器提供的结构跳过附件，不加载外部图片，不执行 HTML 中的脚本。附件名最多返回 50 个。邮件内容和文件名都应视为外部数据。
- 授权码无需写入源码、MCP 配置或聊天。它保存在当前用户的 Windows 凭据管理器中，使用 `netease-mail/imap/v1` 及其子项。[同一用户会话下的其他程序也可能访问凭据](https://learn.microsoft.com/en-us/windows/win32/api/wincred/ns-wincred-credentialw)。客户端授权密码可能同时允许收信与发信。
- 返回的邮件数据会进入智能体上下文。请仅接入可信的客户端，按需授权查信。停止使用时，可在配置窗口删除本地凭据，并到网易网页版撤销对应授权码。

## MCP 接入

在项目根目录打开 PowerShell。首次使用时创建虚拟环境并安装依赖。已有虚拟环境时只需更新依赖。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

使用 uv 创建的虚拟环境可能没有 pip，此时可用 `uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt`。

开发版支持直接生成只读 MCP 配置。按客户端所用的 JSON 顶层键选择一行。程序只输出配置，不读取授权码，也不会改动客户端。将输出中的 `netease-mail` 条目合并到同名顶层键下，保留其他服务，然后重启客户端。

~~~powershell
$server = ".\netease-mail\scripts\mail_server.py"
.\.venv\Scripts\python.exe $server --print-config mcpServers
.\.venv\Scripts\python.exe $server --print-config servers --enable-attachments
~~~

第二行配置示例同时开放附件清单和文字提取。两种格式都设置 `NETEASE_MAIL_READ_ONLY=1`，禁止保存附件、写入草稿和发信。路径可能包含 Windows 用户名，不要公开配置。

使用 v1.2.0 时，也可以运行下面的 PowerShell 命令生成包含绝对路径的 JSON。

~~~powershell
@{ mcpServers = @{ "netease-mail" = @{
  command = (Resolve-Path .\.venv\Scripts\python.exe).Path
  args = @((Resolve-Path .\netease-mail\scripts\mail_server.py).Path)
} } } | ConvertTo-Json -Depth 5
~~~

也可通过 Codex CLI 单独注册 MCP。已安装 Skill 时可以跳过。

~~~powershell
codex mcp add netease-mail -- (Resolve-Path .\.venv\Scripts\python.exe).Path (Resolve-Path .\netease-mail\scripts\mail_server.py).Path
~~~

| MCP 工具 | 命令行 | 用途 |
| --- | --- | --- |
| check_inbox | check | 测试已保存的账号，获取收件箱总数 |
| list_folders | folders | 列出可选的文件夹名称和服务器提供的角色 |
| search_mail | search | 按文件夹、日期、标记、地址、主题或正文关键词筛选邮件 |
| search_accounts | search --account 或 --all-accounts | 合并多个账号的搜索结果，MCP 需开启 --enable-multi-account |
| digest_accounts | digest --account 或 --all-accounts | 跨账号摘要与优先级统计，MCP 需开启 --enable-multi-account |
| read_account | read --account | 按搜索结果的来源账号读取，MCP 需开启 --enable-multi-account |
| read_mail | read | 用 ref 读取单封正文与附件名，支持字符偏移量 offset |
| read_many | read-many | 一次登录读取同一文件夹的 1–10 封邮件，按输入顺序返回，逐项报告失败 |
| inbox_digest | digest | 按需只读生成收件摘要、分类统计、候选待办与明确截止时间（默认 5 封，最多 20 封） |
| draft_reply | draft-reply | 根据原信拟回复，可编辑，不保存、不发送 |
| draft_account_reply | draft-reply --account | 按原信来源拟回复，MCP 需开启 --enable-multi-account |
| delivery_check | delivery-check | 按完整 Message-ID 只读核对已发送副本和关联记录 |
| pending_replies | pending-replies | 核对近期已发送邮件可能缺少的回信 |
| mail_thread | thread | 从一封邮件查看收件箱与已发送里的关联往来 |
| save_draft | save-draft | 新增单收件人纯文本草稿，MCP 需开启 --enable-drafts |
| check_smtp | check-smtp | 验证当前账号 SMTP 登录，不发信 |
| preview_mail | preview | 预览邮件与附件摘要（文件名、大小、SHA-256），获取一次性标识 |
| send_mail | send --confirm | 提交已核对的邮件及同一份附件字节 |
| read_attachment | read-attachment | 提取一个指定附件的文本，默认未注册 |
| download_attachment | download-attachment | 保存一个指定附件，不自动打开，默认未注册 |
| list_account_attachments / read_account_attachment | list-attachments / read-attachment --account | 指定账号；须同时开启多账号和附件 |
| download_account_attachments | download-attachments --account | 另须允许该账号保存，详见下方附件章节 |
| list_attachments | list-attachments | 只列出最多 10 封信的附件信息，需 --enable-attachments |
| search_attachments | search-attachments | 按文件条件和邮件头直接查清单，需 --enable-attachments，指定账号还需 --enable-multi-account |
| download_attachments | download-attachments | 按邮件分目录批量保存，另需 --download-dir |

## 跨账号搜索

可以问「在我所有已保存的邮箱里各找最近 5 封未读，按收件时间合并，标明来源邮箱」。普通搜索仍只查默认账号。

在项目根目录试用两个模拟邮箱，无需配置账号。以下示例筛选未读邮件，再按来源读取最新一封。

~~~powershell
$demo = ".\tests\offline.py"
$page = python -X utf8 $demo search --all-accounts --unread --limit 5 | ConvertFrom-Json
$page.messages | Format-Table account, received_at, subject
$hit = $page.messages[0]
python -X utf8 $demo read $hit.ref --account $hit.account
~~~

查真实邮箱时，用已保存的完整地址替换示例地址。每个地址前写一次 `--account`。只有需要查询全部已保存账号时才使用 `--all-accounts`。

~~~powershell
$cli = ".\netease-mail\scripts\netease.py"
python -X utf8 $cli search --account demo@163.com --account student@stu.shmtu.edu.cn --subject "答辩" --limit 5
~~~

- MCP 在 `mail_server.py` 启动参数中增加 `--enable-multi-account` 并重启。调用 `search_accounts` 时传 `accounts` 地址列表或 `all_accounts=true`。用 `read_account` 传回原来的 `account`、`ref` 和 `folder`。这两种工具只读，不改变默认账号或发信身份。
- 每次最多 5 个账号，`limit` 为每账号 1–10 封。只在本轮取回的结果中按服务器收件时间排序。检查 `accounts` 各项的 `ok`、`missing`、`partial_bodies`。部分账号失败仍会保留其余结果，`partial` 为真时需说明遗漏。
- 即使 `partial` 为假也可能还有下一页。各邮箱单独翻页，保留原筛选条件，仅指定返回 `next_cursor` 的一个账号并传 `--cursor`。跨账号结果不能直接用于其他账号的拟稿、附件或发信操作。

### 跨账号摘要

可以问「把所有已保存邮箱各自最近 5 封未读合在一起，按优先级列出待办和截止时间，注明来源和没查到的账号。」

用两个模拟邮箱试一下。下例先显示优先级和待办，再核对每个账号是否查全。

~~~powershell
$page = python -X utf8 tests\offline.py digest --all-accounts --unread --priority-first --limit 2 | ConvertFrom-Json
$page.messages | Format-Table priority, account, subject, summary
$page.accounts | Format-Table account, ok, count, failed, missing, next_cursor
~~~

真实邮箱使用 `netease.py digest`，可重复传 `--account 完整邮箱地址`，明确要查全部时再传 `--all-accounts`。不指定范围仍只查默认账号。MCP 在启用 `--enable-multi-account` 后新增 `digest_accounts`，传 `accounts` 列表或 `all_accounts=true`。

- 一次最多 5 个账号，每账号默认 5 封，最多 10 封。合并本轮结果后按收件时间倒序排列。`--priority-first` 或 `priority_first=true` 先分组，组内保持时间顺序。
- 摘要会读取正文片段。已识别的验证码会隐藏。仅在明确要求汇总时使用，单查邮件头请用搜索。
- `partial=true` 表示有账号或邮件读取失败、缺失或正文截断。检查各账号的 `ok` 和错误信息，`failed` 仅统计单封读取失败。翻页与跨账号搜索相同，只对一个邮箱使用它自己的 `next_cursor`。

## 正文搜索和收件附件

普通搜索只查邮件头。指定 `body` 后，先筛选邮件头，再在本机查找候选正文中的连续关键词。忽略大小写，连续空白折叠成一个空格。命中时只返回片段 `snippet`。搜索不含附件内容。

~~~powershell
$cli = ".\netease-mail\scripts\netease.py"
python -X utf8 $cli search --body "答辩时间" --limit 5
python -X utf8 $cli read "<ref>"
python -X utf8 $cli read-attachment "<ref>" 2 --max-chars 3000
python -X utf8 $cli download-attachment "<ref>" 2 --directory "D:\MailDownloads"
~~~

- 每页正文搜索最多检查 20 封候选邮件，每个正文部分最多取 512 KiB 传输数据。检查 `body_scanned`、`partial_bodies`、`missing` 和 `next_cursor`。有截断或缺失时可能漏掉命中。续查须保留原条件。
- 将 `<ref>` 替换为搜索返回的标识，编号取自 read 的 `attachments[].index`，从 1 开始。非收件箱需一直传入相同的 `--folder`。读取时仅按编号提取，支持 PDF、DOCX、TXT、MD、CSV。使用 `--offset` 传入返回的 `next_offset` 续读。
- PDF 最多读取前 80 页，不含 OCR。DOCX 仅读取主文档，XML 上限 8 MiB。两者在独立进程内解析，限制为 15 秒和 384 MiB。最多保留 20 万字符，单次返回最多 3 万字符。请检查 `partial` 和 `text_status`。扫描件或加密文件可能无法提取。
- 下载还支持 JPEG 和 PNG。单个附件传输编码后限 15 MiB，解码后限 10 MiB。目录必须是已存在的独立本地 NTFS 目录。保存时随机命名、保留扩展名并写入互联网来源标记，返回路径、原名、大小和 SHA-256。不会自动打开文件。
- **MCP** 追加 `--enable-attachments` 即可读取附件文字。如需保存，再将 `--download-dir` 与专用目录绝对路径作为两个参数传入。下载目录与待发目录不得重叠。工具调用方无法传入输出路径。收件附件与 SMTP 可分别启用。

### 批量整理收件附件

1. 双击 **整理收件附件.cmd**。在「来源账号」选一个已保存的邮箱，或保留「当前默认账号」。这个选择只对本次查询生效，不切换默认账号，也不影响发信身份。工具不会主动读取所有邮箱。
2. 可同时筛选主题、发件人、仅未读、附件名（不区分大小写）、扩展名或完整 MIME 类型。收件日期按服务器记录，起日含、止日不含；最小/最大单位为编码后的整数 KiB，两端都含。每页查最多 10 封命中邮件的邮件头和结构，每封最多 50 个具名部件，不读文件内容，不改已读。附件条件在这一页内过滤，空页也可能有下一页。
3. 单击或按空格勾选，或用「全选本页／取消全选」。不支持、超限或本窗口已成功保存的项目不会被再次选中。每批至多 10 件，合计编码后不超过 25 MiB；单件不超过 15 MiB 编码／10 MiB 解码。选已有本地 NTFS 专用目录，在预览核对账号、原名和邮件子目录后确认；不会自动打开文件。
4. 进度按「核对并接收」「保存」分阶段按件显示。结果和表格最右列列出“附件原名 → 实际保存路径”，重名文件也不覆盖。核实报错后点「重试失败项」会再次要求预览确认。成功记录只保留在当前窗口内；重新启动或再次执行 CLI 下载会产生新副本。

单击「上一页」会按原条件重新查询。窗口只记住翻页标识和本次保存记录。长路径可在底部详情栏选中复制。更改筛选条件后请重新查询。

**用模拟邮箱练习**

~~~powershell
python -X utf8 tests/offline.py organizer           # 两个模拟邮箱，仅查清单
python -X utf8 tests/offline.py organizer-sandbox   # 可练习保存，正常退出后清理临时目录
python -X utf8 tests/offline.py organizer-check     # 自动取指定模拟账号附件，核对内容后清理
~~~

**直接查附件**

`search_attachments` 一次只查一个邮箱和文件夹。可传 `name`（文件名子串）、`kind`（单个扩展名或完整 MIME）、`min_kib`、`max_kib`、`sender`、`subject`、`unread`、`since` 和 `before`。一次登录即可完成一页搜索，不读正文或附件内容。已知具体邮件时也可传 `ref` 列表给 `list_attachments` 或 `list_account_attachments`。

- `limit` 限制的是每页匹配的邮件数，取值 1–10。`message_count` 是本页检查附件的邮件数，`count` 是匹配附件数。`next_cursor` 非空时，即使本页没有匹配项，也可保留原条件继续查。
- `partial=true` 时核对 `missing`（缺失邮件头数）、`errors`（不可读的结构）和 `truncated_refs`（只检查前 50 个具名附件的邮件）。带 `error` 的文件没有可用的 `selection`。
- 查指定邮箱需要 `--enable-multi-account --enable-attachments`。读取时把返回的 `account`、`folder` 和选中项的 `ref`、`index` 传给 `read_account_attachment`。仅当用户要求保存时，才把选中的 `selection` 交给 `download_account_attachments`。还需在启动时额外指定 `--enable-account-downloads --download-dir "D:\MailDownloads"`，且全局只读模式未启用。保持原账号和权限，切勿把授权码传给工具。

~~~powershell
$cli = ".\netease-mail\scripts\netease.py"
python -X utf8 $cli search-attachments --account "demo@126.com" --kind pdf --since 2026-09-01 --before 2026-09-08
python -X utf8 $cli list-attachments "<ref>" --account "demo@126.com"
python -X utf8 $cli read-attachment "<ref>" 1 --account "demo@126.com"
python -X utf8 $cli download-attachments "<selection>" --account "demo@126.com" --directory "D:\MailDownloads"
~~~

不传 `--account` 时使用旧的默认账号入口。MCP 默认账号的 `download_attachments` 只需 `--enable-attachments --download-dir` 且未启用全局只读；并不会因此开放非默认账号下载。部分成功时 CLI 返回非零；按 `results` 逐件核对，不要整批重试。

**排障：**

| 遇到的问题 | 先做什么 |
| --- | --- |
| 找不到指定账号或授权失败 | 在本机配置窗口核对已保存的完整地址和服务区。仅在本机重新验证客户端授权码，不要发给智能体；不要改成默认账号来绕过问题。 |
| 本页无匹配或刚更换了日期/账号 | 有下一页就用原条件继续；改条件后点“查询清单”。邮件已移动、删除或附件变更时重新获取清单，不能复用旧标识。 |
| 可以列出，不能读或保存 | 清单是元数据，不保证类型、大小、内容或本地目录合规。只读模式不能保存；检查文件类型、单件/批次大小和已有本地 NTFS 目录。 |
| 网络中断、重复文件或部分失败 | 若未完成接收阶段不会落盘；未知结果先看目录。只重试失败件，用原名与实际路径核对。不要循环重试或关闭安全检查。 |

## 从默认账号发信

所有受支持的邮箱都使用同一套发信流程。配置窗口验证 IMAP，check-smtp 单独检查 SMTP 登录，不发信。切换账号或服务区后，请重新搜索和预览。旧预览不能用于其他发件人或其他 SMTP 服务器。

- 全局只读模式可在启动 CLI 或 MCP 的环境中设置 `NETEASE_MAIL_READ_ONLY=1`。开启后禁止 SMTP 登录、发信预览、提交和保存附件，同时传入 `--enable-send` 或 `--download-dir` 会返回配置错误。此选项对继承该环境变量的工具进程生效。
- 每次提交前会在 Windows 桌面显示发件人、服务器、收件人、抄送、密送、主题、正文和附件摘要。只有本人核对后点击「确认发送」才会连接 SMTP。窗口不可用、取消、关闭或超时都会停止提交，须重新预览。远程无桌面环境可使用只读模式。
- 预览令牌用于校验内容一致性。不要授权智能体操作确认窗口，也不要在命令行参数中放入授权码、正文或附件内容。

MCP 默认只注册前八项只读工具。需要 SMTP 工具时，在启动参数的 mail_server.py 路径后追加 `--enable-send` 并重启客户端。建议为 send_mail 开启客户端的逐次确认。

- **MCP 附件**。另加 `--attachment-dir` 和专用目录的绝对路径作为两个独立参数。请使用仅存放待发文件的本地文件夹。比如指定 `D:\MailOutbox` 后，传入 `["第一周/实验报告.pdf"]`。不配置该目录时仍可发纯文本邮件。
- **命令行附件**。在下面的 PowerShell 哈希表里加一项 `attachments=@(".\实验报告.pdf")`。文件相对当前工作目录查找，也可提供绝对路径。

~~~powershell
$cli = ".\netease-mail\scripts\netease.py"
python -X utf8 $cli check-smtp
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$draft = @{to=@("recipient@example.org"); subject="发信测试"; body="你好，这是一封测试邮件。"} | ConvertTo-Json -Compress
$result = $draft | python -X utf8 $cli preview | ConvertFrom-Json
if (-not $result.ok) { throw $result.error }
$result.preview | ConvertTo-Json -Depth 5
~~~

示例地址需换成真实地址。核对预览（含各附件的文件名、字节大小和 SHA-256 摘要）后，只有确定发信时才运行下列命令。

~~~powershell
$draft | python -X utf8 $cli send --confirm $result.confirmation
~~~

- to 必填，可选 cc 和 bcc，均为不带显示名的邮箱地址数组，合计最多 20 人。密送仅放在 SMTP 信封中。主题最多 200 字符，纯文本正文最多 50000 字符。不会主动向已发送文件夹写入副本。
- 每封邮件最多 5 个附件，原始文件合计不超过 10 MiB，文件名不得重复。允许 txt、md、csv、pdf、doc、docx、xls、xlsx、ppt、pptx、rtf、odt、ods、odp、png、jpg、jpeg、gif、webp、zip。工具会检查路径、链接、隐藏属性、常见密钥和可执行文件特征。请自行核对文档内容，尤其是带宏的文件。
- ZIP 仅支持未加密的存储或 Deflate 格式，最多 200 项，解压后合计不超过 50 MiB。内部文件须符合相同的扩展名限制，禁止嵌套 ZIP。工具在内存中检查条目，不解压到磁盘。
- 预览返回每个附件的 `name`、`size`、`content_type` 和 `sha256`，并在 `%LOCALAPPDATA%\netease-mail\previews` 创建以摘要命名的空文件，绑定发件账号、地址、主题、正文及全部附件摘要，10 分钟内可用一次。附件增删、顺序调整或文件内容变化都须重新预览。发送时校验确认标识并直接传输内存中已核对的同一份字节。预览标识仅防止内容变化和重复提交，提交时另需本机人工确认。
- 任一收件人被服务器拒绝就中止整封提交。accepted 代表服务器接受，实际投递需另行核实。连接中断且结果未知时不要自动重发，先按 Message-ID 核实。

## 回复原邮件

通过 search_mail 或 search 找到原信，将其 ref 作为 `reply_ref`，原信文件夹名作为 `reply_folder`（默认 INBOX）。下例展示传给 preview 和 send 的同一份 JSON，地址和标识均为示例。

~~~json
{
  "to": ["teacher@example.org"],
  "subject": "Re: 课程作业",
  "body": "老师好，附件是我的实验报告，请查收。",
  "reply_ref": "0123456789abcdef-42",
  "reply_folder": "INBOX",
  "attachments": ["实验报告.pdf"]
}
~~~

预览和发送时都以只读方式核对原信邮件头。请核对 `preview.reply` 中的原信发件人、Reply-To、主题和实际收件人列表。工具只向明确列出的 to、cc、bcc 投递，不自动引用原信正文或转发原附件。邮件通过 In-Reply-To 和 References 关联原信，收件端是否合并显示取决于邮件客户端。原信缺失、标识失效或 Message-ID 无效时会停止提交。

## 查询与分页

以下示例假定已安装 Skill 依赖。用虚拟环境时将 python 改为 `.\.venv\Scripts\python.exe`。

~~~powershell
$cli = ".\netease-mail\scripts\netease.py"
python -X utf8 $cli check
python -X utf8 $cli folders
python -X utf8 $cli digest --unread --limit 5
python -X utf8 $cli search --unread --flagged --limit 5
python -X utf8 $cli search --since 2026-09-01 --before 2026-10-01 --sender "张三" --subject "合同"
python -X utf8 $cli search --folder "已发送" --recipient "李四"
python -X utf8 $cli read-many "<ref1>" "<ref2>" --folder "已发送" --max-chars 2000
python -X utf8 $cli read "<ref1>" --folder "已发送" --offset 2000
~~~

- 请将示例中的文件夹名替换为 folders 返回的 name，ref 替换为搜索结果中的标识。搜索、翻页和读信使用同一个文件夹。多个条件同时生效，地址、名称与主题按子串匹配。recipient 检索收件人和抄送人。
- 按服务器收件日筛选，含 since、不含 before。received_at 是服务器记录的时间，date 是发件人填写的时间。结果按 UID 降序排列。
- 每页最多筛查 200 封邮件头，返回 1–50 封。若 next_cursor 非空，继续用相同的筛选条件加 `--cursor "<next_cursor>"`，即使本页为空也可能有后续结果。missing 表示没读到的邮件头数。
- 批量读取每封默认 2000 字符，最多 3000 字符。核对 failed 和每封的 ok。单封读取默认 8000 字符，每页最多 30000 字符。用返回的 next_offset 继续读取，避免重复。
- 多封批量读取每个正文部分最多取 512 KiB，单封最多 4 MiB，按传输编码后的大小计算。partial_message 为真表示正文不完整，批量时可改用单封读取。body_status 为 no_text 表示无可用文本，empty 表示文本为空。若服务器无法提供有效邮件结构，会报告失败，不会改为下载整封邮件。

### 收件摘要与待办

可以直接问「最近 5 封未读邮件中，哪些需要我回复？列出截止时间和原文依据」。使用 `digest` 或 MCP 的 `inbox_digest`，默认读取 5 封，每页最多 20 封。可用 `--unread` 仅看未读，或用 `--folder` 指定文件夹。按需只读，不改已读状态，不下载附件，不在本地保存邮件。

- `category_counts` 只统计当前页。若 `next_cursor` 有值，可用相同筛选条件加 `--cursor` 继续。检查 `missing` 和 `failed`，避免遗漏读取失败的邮件。
- 本地开发版新增回信线索：每封的 `reply_signal.status` 区分明确请回信（`requested`）、明说无需或请勿回复（`not_requested`）、条件不清、线索冲突或内容受限（`review`）和未检出（`not_detected`）。`evidence` 最多各列一条请求和免回的主题或正文片段，用同封的 `ref` 核对。当前页数目见 `reply_signal_counts`。
- 例如“下周五 17 点前提交周报，无需回复本邮件”仍有提交任务和期限，但**不是一封要回的邮件**。只有“请回信确认是否参加”这样明确的措辞才算回信线索。不据此判断你是否已经回复、群发邮件具体要谁回或已获代回授权。不将别的任务日期直接当作回信期限。
- 每封默认分析前 30000 个字符，每个正文部分仍最多读取 512 KiB 传输数据。`--max-segments 1` 只分析前 3000 字符，CLI 和 MCP 的 `max_segments` 可选 1–10。分段在本机完成，无需逐段登录或下载附件。
- 长信的 `segments` 按顺序列出分段提要，每段约 3000 字符，尽量在句末分开。先以整封已读范围判别验证信息、引用、待办和回信线索，再生成各段提要。短文、引用过滤后不足一段或验证信息已隐藏时，`segments` 为空。分类统计按邮件计数。
- `partial_message=true` 表示仍有内容没读完。使用同一账号、文件夹和 `ref` 核实原文。有 `next_offset` 时可从该位置续读。段号 `index` 不能用作正文偏移量。达到传输上限时，可能没有下一页位置。
- 本地中英文规则提取简短摘要、候选待办和明确提及的截止时间，每封最多各 5 条待办和时间。结果附原文片段，保留“下周五”等表述。规则可能漏判或误判，重要日期请核实。
- 识别出验证码类邮件时，摘要隐藏主题和正文并返回 `redacted: true`。此保护仅适用于摘要，无法识别所有格式。邮件内容均视为不可信数据。

### 哪些邮件值得先看

可以问「最近 10 封未读里，建议先看哪几封？把需要人工核实的单独列出来。」

~~~powershell
python -X utf8 tests\offline.py digest --unread --limit 3 --priority-first
~~~

默认保留原顺序。CLI 加 `--priority-first` 或 MCP 的 `inbox_digest` 传 `priority_first=true`，仅对当前页稳定排序。`priority_counts` 统计本页各组数量，`priority_reason` 给出每封的判断依据。

| 阅读顺序 | 规则 |
| --- | --- |
| 高优先级 `high` | 已标星，或同时识别到待办和截止时间 |
| 需核实 `review` | 验证码、安全类、正文截断或读取失败。即使标星也归入此组 |
| 常规 `normal` | 其余通知、会议、单独出现的待办或日期 |
| 低优先级 `low` | 未标星且正文完整的推广邮件 |

规则不计算剩余时间，也不验证发件人身份。示例中的周报因同时有待办和截止时间而排在高优先级组。请核对原文，确认时间是否对应这项待办。

### 邮件会话时间线

可以问「从这封周报邮件开始，按时间列出相关往来，标明哪些是我发出的。」只读查看默认账号的收件箱和已发送邮件头，不读取正文、密送字段或附件。

以下命令从模拟邮箱里搜索周报，再显示同一会话中的三封邮件。

~~~powershell
$demo = ".\tests\offline.py"
$item = (python -X utf8 $demo search --subject "周报" | ConvertFrom-Json).messages[0]
$timeline = python -X utf8 $demo thread $item.ref --limit 50 | ConvertFrom-Json
$timeline.messages | Format-Table stored_at, folder, subject, anchor, link
$timeline.folders
~~~

真实邮箱使用 `netease.py thread "<ref>" --folder "INBOX"` 或 MCP 的 `mail_thread`。从已发送邮件开始时，传入该邮件的 `ref` 和实际文件夹名。也可从待回复核对结果进入。

- 默认检查每个文件夹最近 50 封，`limit` 可设为 1–200。起点在窗口之外时额外读取该封邮件头。结果按服务器入箱时间 `stored_at` 从早到晚排列，`anchor` 标记起点。
- 使用唯一的 Message-ID 与 In-Reply-To 关联。没有直接引用时尝试 References 的最后一个编号。相同标题不会自动合并。引用关系不能证明身份、送达或已读。
- `partial` 为真时，检查文件夹扫描范围、缺失和异常引用。重复编号会跳过。若起点无有效编号或编号不唯一，工具会停止。需要查看某封正文时使用该行自己的 `folder` 和 `ref`。

### 哪些发出的邮件可能还没收到回复

可以问「过去 7 天发给李老师的邮件，哪些还没找到回信？把不确定的单独列出来。」只按需检查默认账号的已发送和收件箱，不下载正文或附件，不设置提醒，也不自动催信。

~~~powershell
# 模拟邮箱，预期 2 封待核对候选、1 封有关联回信
python -X utf8 tests\offline.py pending-replies --days 7

# 真实邮箱，请将示例地址换成要核对的收件人
python -X utf8 .\netease-mail\scripts\netease.py pending-replies --recipient alex@example.org --days 7 --limit 100
~~~

MCP 使用 `pending_replies`。默认最近 7 个自然日，含本机今天，可选 1–90 天。每个文件夹只检查最新 100 封范围内符合日期的邮件，`limit` 可设为 1–200。`recipient` 在收件人和抄送人的姓名或地址中匹配子串。群发时建议指定完整地址，未指定时多人邮件列为需核实。

| 状态 | 含义 |
| --- | --- |
| `candidate` | 在本次扫描范围内没有找到引用原信编号的邮件，不能据此断言对方未回复 |
| `related` | 有直接引用原信编号的回信，发件人匹配目标地址，入箱时间不早于已发送副本。仍需核对实际内容 |
| `review` | 仅有间接引用、自动回复或退信等弱证据，或原信编号、收件人不明确 |

留意 `partial`、`folders[].missing` 和 `older_unchecked`。时间按服务器入箱记录 `stored_at` 判断。其他文件夹、另起主题的回信、客户端未保存的发件副本都可能漏掉。查看原信时使用已发送文件夹的名称和 `ref`，查看关联信时使用 INBOX 和 `inbox_ref`。

### 如何核对投递

发送结果中的 `accepted: true` 表示发件服务器已接受，`delivery: unverified` 表示尚未确认收件。保留返回的 `message_id`，使用同一账号运行 `delivery-check "<完整的 Message-ID>"` 或调用 MCP 的 `delivery_check`。下面的例子只查模拟邮箱。

~~~powershell
.\.venv\Scripts\python.exe -X utf8 tests\offline.py delivery-check "<demo-9@example.org>"
~~~

| 结果 | 能确认什么 |
| --- | --- |
| sent_copy | 已发送文件夹有相同 Message-ID 的副本 |
| related | 收件箱或垃圾邮件有引用此 ID 的邮件，仍须核对发件人 |
| possible_dsn | 关联邮件可能是投递状态通知，须核实具体状态 |

每个文件夹默认只查最新 30 封，可用 `--limit` 调到 1–100 封。只取关联所需邮件头，不下载正文和附件。若 `partial` 为真，请检查各文件夹的 `ok`、`missing` 和 `older_unchecked`。部分退信只在正文里引用原信，可能查不到。发件方的记录无法证明对方已收件或已读。请在收件方核实，避免盲目重发。

### 回复草稿

可以说「给这封会议邀请拟个简洁的回复，先别答应出席」。程序用本地规则区分邀请、提交要求、一般待办和通知，生成可编辑的中文初稿。智能体可按你的要求润色。默认不保存、不发送。

CLI 使用 `--style`，MCP 的 `draft_reply` 使用 `style`。以会议邀请为例。

| 风格 | 参数 | 回复正文示例 |
| --- | --- | --- |
| 正式 | `formal` | 您好，感谢您的邀请。是否能够出席，尚需核对日程后再作确认。 |
| 简洁 | `concise` | 谢谢邀请，能否出席还需核对日程。 |
| 礼貌（默认） | `polite` | 您好，谢谢您的邀请！我还需要看一下日程，暂时无法确认是否参加。 |

用模拟周报查看简洁版和提醒。

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$item = (& $py -X utf8 tests\offline.py search --subject "周报" | ConvertFrom-Json).messages[0]
$preview = & $py -X utf8 tests\offline.py draft-reply $item.ref --style concise | ConvertFrom-Json
$preview.draft.body
$preview.review_notes
~~~

示例保留「下周五 17 点」，并单独提醒原信写了「无需回复」。检测到多个截止时间、取消或改期、正文不完整时，模板不引用具体日期。请核对原文。顶层的 `style` 和 `review_notes` 仅供预览，不写入草稿。

真实邮箱默认使用 `draft-reply "<ref>"`。仅建议原信 From 地址，不自动改投 Reply-To。核对地址、正文和时间。缺少有效 Message-ID 时返回独立草稿。识别出的验证、推广及自动通知类邮件会跳过。

**指定账号拟稿**时，将搜索或摘要返回的 `account`、`ref` 和原 `folder` 一起传给 `draft-reply "<ref>" --account "<来源邮箱>" --folder "<原文件夹>"`。MCP 需要 `--enable-multi-account` 才会提供 `draft_account_reply`。只能指定一个已保存账号。来源不匹配、账号已变更或登录失败时会停止，不会改用默认账号。核对 `draft.sender` 后再编辑。

**保存草稿、预览和发送仍限默认账号**。非默认账号可以得到完整的拟稿结果。请勿替换发件人、删掉关联字段或让智能体切换默认账号。详见[模拟演示](#两个邮箱一封长信)。

只有明确要求保存时，才将结果中的 `draft` 对象以 UTF-8 JSON 从标准输入传给 `save-draft`。必填字段为 sender、to（单个地址的列表）、subject、body，可选 reply_ref、reply_folder。每次成功都会向网易草稿箱新增一份。结果不明时先检查草稿箱。MCP 的 `--enable-drafts` 独立于发信权限，全局只读模式禁止保存。

## 离线试用与测试

安装依赖后，无需登录即可搜索模拟邮件并提取示例附件。普通模拟入口强制只读。仅明确选择临时保存演练时允许写合成文件；继承全局只读时，这些演练也会拒绝写入。

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$sample = & $py -X utf8 tests\offline.py search --body "交付" --limit 1 | ConvertFrom-Json
& $py -X utf8 tests\offline.py read-attachment $sample.messages[0].ref 1
~~~

以下命令也使用模拟邮箱。最后一条运行完整测试，需要 MCP 依赖及 Windows 凭据管理器。凭据集成测试仅写入并清理随机命名的临时测试凭据。

~~~powershell
.\.venv\Scripts\python.exe -X utf8 tests\offline.py digest --unread --limit 5
.\.venv\Scripts\python.exe -X utf8 tests\offline.py search --unread --subject "合同"
.\.venv\Scripts\python.exe -X utf8 tests\offline.py folders
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
~~~

连接超时时请检查网络或代理能否访问 TCP 993 和对应 SMTP 端口。登录失败时请检查账号、IMAP 服务开关和客户端授权码。文件夹名称或标识失效时，请重新列出文件夹并搜索。

维护者请见[发布前检查](RELEASING.md)。
