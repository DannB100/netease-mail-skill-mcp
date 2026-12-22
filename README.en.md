# NetEase Mail Skill and MCP server

[**Download the Windows ZIP**](https://github.com/DannB100/netease-mail-skill-mcp/releases/latest/download/netease-mail-windows.zip) · [简体中文](README.md) · [Setup](#set-up-the-skill) · [Account setup](#authorization-codes-and-account-setup) · [Windows tests](https://github.com/DannB100/netease-mail-skill-mcp/actions/workflows/tests.yml) · [Security](SECURITY.md) · [MIT](LICENSE)

Search your inbox, generate on-demand local read-only inbox digests, read threads, extract text from selected attachments and reply from Windows. This independent project provides a Codex Skill, a Python CLI and a local stdio MCP server. NetEase and the schools mentioned here are unaffiliated with the project.

The MCP server starts with read-only tools. Cross-account access, draft storage, attachment access and SMTP are separate opt-ins. Sending requires a local Windows confirmation for each message.

**v1.2.0** adds [cross-account digests](#inbox-digest), [pending reply checks](#checking-for-pending-replies) and a [conversation timeline](#conversation-timeline). To upgrade, extract the ZIP to a new directory. For the Skill, run **安装或更新技能.cmd** again and start a new conversation. For MCP, install the dependencies, update the script path and restart your client. Existing saved accounts carry over.

**v1.3.0-rc.3 candidate** · Summarize long messages in sections, draft from the original receiving account or use the [attachment organizer](#organize-incoming-attachments) to review selected files. These features are in the candidate package and source tree. The top link points to the latest stable release. See the [changelog](CHANGELOG.md).

## Try a simulated inbox

![Illustrated offline digest with one task from three messages. The weekly report is due next Friday at 5 PM.](docs/digest.gif)

On Windows with Python 3.11–3.13, extract the ZIP and open PowerShell in the project directory. Installing dependencies requires internet access. The demo uses three synthetic messages and needs no mailbox account.

~~~powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-skill.txt
& $py -X utf8 tests\offline.py digest --unread --limit 3
& $py -X utf8 tests\offline.py search-attachments --account demo@126.com --kind csv
~~~

The weekly report (周报) has a deadline of next Friday at 5 PM and explicitly waives a reply. The second example finds 课程安排.csv in a separate simulated inbox without downloading it. See the [contribution guide](CONTRIBUTING.md) and [MIT license](LICENSE).

## Set up the Skill

1. Use Windows with Python 3.11–3.13, pip and Tk. Extract the entire ZIP. Run **[安装或更新技能.cmd](安装或更新技能.cmd)** to install dependencies and copy the Skill to the current user's Codex skills directory. Updates back up replaced files under the Codex home directory.
2. Follow the webmail guide for your mailbox to generate a dedicated client authorization code. See [163 personal mail](#163-personal-mail) · [School and enterprise mail](#school-and-enterprise-mail). Never paste it into a chat, repository, screenshot, command-line argument or MCP configuration.
3. Run **[配置网易邮箱.cmd](配置网易邮箱.cmd)** and follow [Add and switch accounts](#add-and-switch-accounts) to verify and save your account.
4. Start a new Codex conversation. Try “Use $netease-mail to summarize unread messages from this week. Include deadlines and senders.”

Automatic routing covers 163.com, 126.com, yeah.net, vip.163.com, vip.126.com, 188.com and Shanghai Maritime University student mail. The legacy vip.188.com suffix uses the 188.com endpoints and needs live account verification. For custom NetEase domains, select the enterprise, Hangzhou, overseas or domain-mail preset matching your administrator's [server addresses](README.md#支持的账号). Accounts without client access or with other endpoints are unsupported.

## Authorization codes and account setup

### 163 personal mail

1. Sign in to [163 Mail](https://mail.163.com/) in a desktop browser. Click **设置** (Settings) at the top, to the right of your email address (usually to the left of **手机App**).
2. Open **POP3/SMTP/IMAP** and locate **IMAP/SMTP服务** (IMAP/SMTP Service). If it is off, click **开启** (Enable) and finish phone verification. Enabling POP3 alone does not work with this tool.
3. If an authorization code appears right after enabling the service, use it directly. If the service is already enabled without a usable code, click **新增授权密码** or **新增授权码** (Add authorization password/code). If asked for a device name, use a label such as `Codex-Windows` so you can revoke it individually later.
4. In the local setup window, enter the full address (for example `username@163.com`) and select **自动识别** (Auto-detect). Confirm that IMAP is `imap.163.com` (SSL/TLS 993) and SMTP is `smtp.163.com` (SSL/TLS 465).

Menu labels can vary slightly across webmail versions. See this [authorization code guide](https://consumer.huawei.com/cn/support/content/zh-cn00406699/). For 126, yeah.net and VIP accounts, sign in to their respective webmail portals and check [supported accounts](README.md#支持的账号) for server endpoints.

### School and enterprise mail

Using Shanghai Maritime University student mail as an example (personal mailbox menu labels may not appear here).

1. Sign in to [school webmail](https://mail.stu.shmtu.edu.cn/), click **设置 → 邮箱设置** (Settings → Mailbox Settings) at the top, then select **客户端设置** (Client Settings) under **账号安全** (Account Security) on the left.
2. Confirm that **IMAP / SMTP协议** (IMAP/SMTP protocol) is checked. Under **非网易官方客户端安全管理（客户端授权密码）** (Third-party client security / client authorization password), click **生成客户端授权密码** (Generate client authorization password), enter a device label if prompted, and complete verification.
3. In the local setup window, enter the full address `student_id@stu.shmtu.edu.cn` and select **自动识别** (Auto-detect). Confirm that IMAP is `imaphz.qiye.163.com` (SSL/TLS 993) and SMTP is `smtphz.qiye.163.com` (SSL/TLS 994).

For other university or enterprise custom domains, choose the preset matching the server addresses shown in your organization's webmail client settings. If you do not have permission to enable the protocol or generate an authorization code, contact your mailbox administrator.

### Add and switch accounts

<details>
<summary>Setup window with fictional accounts</summary>

![Setup window with fictional accounts](docs/setup.png)

</details>

You can save multiple accounts locally. Ordinary operations use the default account. Cross-account search requires an explicit selection.

1. Run **[配置网易邮箱.cmd](配置网易邮箱.cmd)**. Under **添加或更新账号** (Add or update account), enter the full email address and pick the service region first, then paste the code into **客户端授权密码 / 授权码** (Client authorization password / code). Switching the account or service region clears the code field.
2. Click **添加 / 验证并保存** (Add / Verify and save). Wait for the connection success and saved confirmation. If verification fails, the previous configuration stays intact. To add another mailbox, enter the new address and its own authorization code. Existing accounts remain saved.
3. Check the default marker under **已保存账号** (Saved accounts). **测试已保存账号** (Test saved account) only verifies incoming IMAP login for the selected account. To change the active account for subsequent searches, drafts and sending, select the target account and click **设为默认账号** (Set as default). Removing the current default account leaves the default unset until you select another one.
4. To test incoming (IMAP) and outgoing (SMTP) login separately for the current default account, run the commands below from the project root. Neither command sends mail. Replace `python` with `.\.venv\Scripts\python.exe` when using a virtual environment.

~~~powershell
python -X utf8 .\netease-mail\scripts\netease.py check
python -X utf8 .\netease-mail\scripts\netease.py check-smtp
~~~

`"connected": true` confirms login succeeded for that service. If global read-only mode disables SMTP, incoming IMAP login can still be tested separately.

**Replacing or revoking an authorization code**

 In your webmail portal, locate the old authorization by its device label and revoke it. To keep using the account here, generate a new code, select the same account in the local setup window and click **添加 / 验证并保存** again. Removing an account locally does not revoke the code on the server. Never put authorization codes into chats, screenshots, command-line arguments or GitHub.

## Run locally

From the extracted project in PowerShell, create a virtual environment for MCP and tests.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 tests\offline.py digest --unread --limit 5
.\.venv\Scripts\python.exe -X utf8 tests\offline.py search --body "交付"
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
~~~

The offline example uses synthetic messages. An inherited global read-only setting also blocks the optional disposable-save rehearsal. The suite includes a temporary Windows Credential Manager integration test. No live mailbox is required.

For Codex CLI, register the default read-only MCP server with the following command.

~~~powershell
codex mcp add netease-mail -- (Resolve-Path .\.venv\Scripts\python.exe).Path (Resolve-Path .\netease-mail\scripts\mail_server.py).Path
~~~

Other stdio clients can use the same absolute Python executable and script path. Append the desired options to the script arguments and restart the client.

In the preview, choose the JSON key your client expects. Each command prints one read-only configuration with absolute paths and `NETEASE_MAIL_READ_ONLY=1`. The second example also enables attachment listing and text extraction.

~~~powershell
$server = ".\netease-mail\scripts\mail_server.py"
.\.venv\Scripts\python.exe $server --print-config mcpServers
.\.venv\Scripts\python.exe $server --print-config servers --enable-attachments
~~~

Merge the `netease-mail` entry into the corresponding object and restart the client. The generator leaves client files untouched and does not access credentials. Local paths can contain your username.

| Access | MCP tools | Configuration |
| --- | --- | --- |
| Mailbox | check_inbox, list_folders, search_mail, read_mail, read_many, inbox_digest, draft_reply, delivery_check | Default |
| Pending replies | pending_replies | Default, read-only |
| Conversation timeline | mail_thread | Default, read-only |
| Cross-account reading and drafting | search_accounts, read_account, digest_accounts, draft_account_reply | `--enable-multi-account` |
| Save a draft | save_draft | --enable-drafts |
| Inventory and read attachments from an explicit account | list_account_attachments, read_account_attachment | both multi-account and attachment opt-ins |
| Save files from an explicit account | download_account_attachments | additionally requires --enable-account-downloads and --download-dir, with read-only off |
| List attachments and extract text | list_attachments, read_attachment | `--enable-attachments` |
| Find files by name, type, size and headers | search_attachments | `--enable-attachments` plus `--enable-multi-account` when specifying an account |
| Save selected attachments | download_attachment, download_attachments | Also set `--download-dir` to an existing, dedicated local NTFS directory |
| Send and reply | check_smtp, preview_mail, send_mail | `--enable-send` |
| Attach files to outgoing mail | preview_mail, send_mail | Also set `--attachment-dir` to a separate existing directory |

Use absolute directory paths. Incoming and outgoing folders must not overlap. Set `NETEASE_MAIL_READ_ONLY=1` in the launching process to disable SMTP, outgoing previews and disk downloads. Do not enable incompatible flags in that mode.

## Search and read

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$cli = ".\netease-mail\scripts\netease.py"
& $py -X utf8 $cli digest --unread --limit 5
& $py -X utf8 $cli search --unread --subject "Project"
& $py -X utf8 $cli search --body "deadline" --limit 5
& $py -X utf8 $cli read "<ref>"
& $py -X utf8 $cli read-attachment "<ref>" 1 --max-chars 3000
& $py -X utf8 $cli download-attachment "<ref>" 1 --directory "D:\MailDownloads"
~~~

Replace the reference with a search result and the number with its one-based attachment index. Keep the same folder across calls. References are scoped to the account and mailbox. IMAP uses EXAMINE and BODY.PEEK to preserve unread status.

- Search examines up to 200 headers per page. Body search checks up to 20 matching messages per page and the first 512 KiB of each selected encoded text part. It ignores case and collapses whitespace. It excludes attachments. Check `missing`, `partial_bodies` and `next_cursor` even on empty pages. Continue with unchanged filters and the returned cursor.
- Read a single message with `read` or up to ten with `read-many`. Use `next_offset` to continue. A true `partial_message` indicates a source section was cut short.

### Organize incoming attachments

1. Double-click **整理收件附件.cmd**. Choose a saved source account (or keep **当前默认账号**, the current default). The choice is scoped to this search; it never changes the default or sending identity. Opening the organizer does not query your mailboxes.
2. Combine sender, subject, unread status, case-insensitive attachment name, exact extension or MIME type, receipt dates and encoded size. Dates use the server's received day: start inclusive, end exclusive. Minimum/maximum are whole KiB, both inclusive. Each page inspects headers and structures for up to ten matching messages, up to 50 named parts each. Listing does not fetch file bytes or mark mail read. Part filters apply to the current page; an empty page can have a continuation.
3. Click or press Space, or choose **全选本页** / **取消全选** (select/clear this page). Unsupported, over-limit and already saved items are skipped. Limit: ten parts, 25 MiB encoded combined, 15 MiB encoded and 10 MiB decoded per part. Choose a dedicated existing local NTFS directory, review account, original names and subfolders, then confirm. Files are not opened.
4. Progress is per item, first receiving and checking, then saving. The report and rightmost column map each original name to its actual randomized path. **重试失败项** previews only failed selections again; successful files are not retried. Duplicate protection covers this window, including refreshed pages, not a new session or repeated CLI requests.

Choose **上一页** to query the previous page again. The detail field lets you select and copy long paths. Start a fresh query after changing filters.

**Try the offline organizer**

~~~powershell
python -X utf8 tests/offline.py organizer           # two simulated accounts, read-only
python -X utf8 tests/offline.py organizer-sandbox   # local saves, temporary directory removed on normal exit
python -X utf8 tests/offline.py organizer-check     # fetch from the synthetic second account and verify contents
~~~

**Search for files directly**

`search_attachments` searches one account and folder in one IMAP session per page. Combine `name` (substring), `kind` (one extension or full MIME type), `min_kib`, `max_kib`, `sender`, `subject`, `unread`, `since` and `before`. Only headers and structure are fetched. If you already have specific message references, use `list_attachments` or `list_account_attachments`.

- `limit` sets the number of matching messages per page (1–10). `message_count` counts messages checked and `count` counts matching files. Follow `next_cursor` with unchanged filters even when the current page has no matches.
- For `partial=true`, check `missing` for missing headers, `errors` for unreadable structures and `truncated_refs` for messages exceeding the 50 named parts inspected per message. Blocked items include an `error` instead of a `selection`.
- Explicit accounts require `--enable-multi-account --enable-attachments`. Use the original `account`, `folder`, `ref` and `index` with `read_account_attachment`. Only on explicit request, pass selected values to `download_account_attachments`. This requires `--enable-account-downloads --download-dir "D:\MailDownloads"` at startup with global read-only mode off. Keep the original account and permissions.

~~~powershell
$cli = ".\netease-mail\scripts\netease.py"
python -X utf8 $cli search-attachments --account "demo@126.com" --kind pdf --since 2026-09-01 --before 2026-09-08
python -X utf8 $cli list-attachments "<ref>" --account "demo@126.com"
python -X utf8 $cli read-attachment "<ref>" 1 --account "demo@126.com"
python -X utf8 $cli download-attachments "<selection>" --account "demo@126.com" --directory "D:\MailDownloads"
~~~

Without `--account`, existing commands use the default account. The default-account MCP downloader still requires `--enable-attachments --download-dir` with read-only mode off; it does not authorize downloads from other accounts. A partial CLI download exits nonzero: inspect each row in `results` and retry only failed items.

**Troubleshooting:**

| Symptom | What to do |
| --- | --- |
| Saving or authorizing an account failed | Check the exact saved address and provider region in the local setup window. Verify the client authorization code locally. Never paste it into chat; never change the default as a workaround. |
| Page empty or account/filters changed | Follow a continuation using the same filters, or start a new search after changing them. Refresh moved, missing or changed messages instead of reusing old references. |
| Listed item cannot be read or saved | Metadata is not approval. Check allowed type, individual and batch size limits, the dedicated local NTFS directory and read-only mode. |
| Connection lost, duplicates or partial success | Nothing is written before receiving finishes. For uncertain outcomes, inspect the destination; compare original and actual names and retry only failed items. Never disable checks or retry the entire batch automatically. |

### Cross-account search

Try two simulated inboxes with `python -X utf8 tests\offline.py search --all-accounts --unread --limit 5`. For real accounts, run `search` on `netease.py` with one `--account ADDRESS` per saved mailbox or explicitly choose `--all-accounts`. Use `read REF --account ADDRESS` with the original folder.

For MCP, restart with `--enable-multi-account`. Pass either an address list in `accounts` or `all_accounts=true` to `search_accounts`. Use the original `account`, `ref` and `folder` with `read_account`. Both tools are read-only and leave the default and sending identity unchanged.

Search up to five accounts, with 1–10 results per account. Only the retrieved pages are sorted together by server receipt time. Check `partial` and each account's status for gaps. Even if every account succeeded, check each `next_cursor` and continue one account at a time using the same filters.

### Inbox digest

**Cross-account digests** combine selected accounts in a single read-only report. Try `python -X utf8 tests\offline.py digest --all-accounts --unread --priority-first --limit 2`. Use repeated `--account ADDRESS` options to restrict the scope. The opt-in MCP tool `digest_accounts` takes either an `accounts` list or `all_accounts=true`. The existing `inbox_digest` stays limited to the default account.

Each account contributes up to 10 messages (default 5) from up to five mailboxes. The digest reads body excerpts and masks recognized verification codes. The merged page is ordered by receipt time within each priority group. Inspect `partial` for missing, truncated or failed reads, check each account's `ok` and continue with its own `next_cursor` one account at a time.

Try `python -X utf8 tests\offline.py digest --unread --limit 3 --priority-first`. The CLI flag or MCP `priority_first=true` sorts only the current page, preserving order within groups. The default order stays unchanged. See `priority_counts` for page totals and `priority_reason` for each suggestion.

The order is `high` (starred or both a task and a deadline), `review` (verification, security, truncated or failed reads, even if starred), `normal` (other messages), then `low` (unstarred promotions). Check whether a deadline actually applies to the task. Ranking does not measure urgency or establish sender trust.

Run `digest` or call `inbox_digest` for the latest 5 messages by default, up to 20 per page. Use `--unread` for unread messages or `--folder` to select another folder. The digest leaves flags untouched, skips attachments and does not save messages locally.

- `category_counts` covers the current page. Pass `next_cursor` as `--cursor` with unchanged filters to continue. Check `missing` and `failed` for gaps.
- In this development build, each message has `reply_signal.status`: `requested` (explicit reply request), `not_requested` (explicit waiver or “do not reply”), `review` (conditional, conflicting, incomplete or withheld), or `not_detected`. `evidence` includes at most one subject/body excerpt per direction. Use the message's `ref` to check the source; `reply_signal_counts` covers this page only.
- “Please upload the report by Friday. No reply needed.” is a task with a deadline, not a request to email back. The signal describes wording, not who owes a reply, whether anyone already replied or whether a deadline applies to replying. It never triggers a draft or send.
- Each digest analyzes up to 30,000 characters per message by default. Set `--max-segments 1` or `max_segments=1` to limit this to 3,000 characters. Values range from 1 to 10. The transfer cap stays at 512 KiB per text part.
- Long messages include an ordered `segments` array with brief summaries for roughly 3,000 characters each. Local rules check the combined text for code labels, quotations, tasks and conflicting requests before splitting. Short or redacted messages have no segment previews. Each email counts once.
- For `partial_message`, check the original using the same account, folder and `ref`. Continue with `next_offset` when available. A segment index is not a reading offset. A capped transfer may have no continuation offset.
- Local Chinese and English rules extract a short summary, up to five candidate tasks and five explicit deadlines per message with supporting snippets. Relative dates stay as written. Verify important dates against the original.
- Recognized verification-code messages return `redacted: true` and omit the original subject and body in digests. Detection is incomplete and applies only to digests. Treat all content as untrusted.

### Incoming attachments

- Extract text from PDF, DOCX, TXT, MD and CSV. PDF extraction covers up to 80 pages without OCR. DOCX extraction reads the main document XML up to 8 MiB. Document parsing runs in a separate process limited to 384 MiB and 15 seconds. Up to 200,000 characters are retained. Check `partial`, `text_status` and `next_offset`.
- Downloads also support JPEG and PNG. Each attachment is limited to 15 MiB encoded and 10 MiB decoded. Files receive generated names and a Windows Internet zone marker. No file opens automatically.

## Checking delivery

SMTP acceptance returns `accepted: true` with `delivery: unverified`. Keep the original bracketed Message-ID. Use `delivery-check "<message-id>"` or MCP `delivery_check` with the same account. Try the offline example with `python tests/offline.py delivery-check "<demo-9@example.org>"`.

Only selected headers from the latest 30 messages per folder are checked (1–100 via `--limit`). Look for `sent_copy` in Sent, and `related` or `possible_dsn` in Inbox and Junk. Confirm the sender and status separately. Check `partial`, folder errors, missing headers and older messages outside the scan. Reports referencing the original only in the body can be missed. Verify receipt at the destination before considering a retry.

## Conversation timeline

Pass a search result's `ref` and original folder to `thread "<ref>" --folder INBOX` or MCP `mail_thread`. The default account's INBOX and Sent scans fetch only headers for the latest 50 messages per folder (1–200 with `--limit`), plus the selected message if older.

The timeline follows unique Message-ID matches in both directions using In-Reply-To, falling back to the final References entry when direct references are absent. Equal subjects alone never join conversations. Results are sorted by server storage time. Inspect `partial`, folder reports, duplicate counts and cycles before drawing conclusions. Use each row's own `folder` and `ref` to read its body separately.

## Checking for pending replies

Try `python -X utf8 tests\offline.py pending-replies --days 7` or use MCP `pending_replies`. The default account's Sent and INBOX scans use headers only. The window covers 1–90 calendar days including today (default 7), within the latest 1–200 messages per folder (default 100). Filter To or Cc with `--recipient`. Use a full address for group mail.

Treat `candidate` as no match in this scan. A `related` message directly references the original ID, matches the target address and passes the server timestamp check. Indirect references, detected automated mail and ambiguous recipients require `review`. Check `partial` and both folder reports. Missing sent copies, other folders or replies without references can leave gaps. No reminders are sent or scheduled.

## Reply drafts

Use `draft-reply "<ref>"` or `draft_reply` to generate an editable Chinese template without saving or sending. Check the suggested From address, ignored Reply-To and any quoted dates. Without a valid Message-ID the draft is unthreaded.

For an explicit mailbox, use `draft-reply REF --account ADDRESS --folder FOLDER` or the opt-in MCP tool `draft_account_reply` with the original `account`, `ref` and `folder`. This requires `--enable-multi-account` on the MCP server. It never switches the default or retries against a different mailbox. Check `draft.sender`. Saving, previewing and sending remain limited to the default account.

Try both features with simulated messages in PowerShell. Only the offline script needs `--long-demo`. The course notice puts the reply deadline after character 3,000.

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$demo = "tests\offline.py"
$page = & $py -X utf8 $demo --long-demo digest --all-accounts --unread --priority-first --limit 2 | ConvertFrom-Json
$course = $page.messages | Where-Object { $_.account -eq "demo@126.com" }
$course.segments | Format-Table index, summary
$result = & $py -X utf8 $demo --long-demo draft-reply $course.ref --account $course.account --folder $page.folder --style concise | ConvertFrom-Json
$result.draft
$result | Format-List threaded, saved, sent, review_notes
~~~

Choose `formal`, `concise` or `polite` (default) with CLI `--style` or MCP `style`. Local rules distinguish invitations, submission requests, general tasks and notices. A single deadline keeps the original wording. The template omits dates for incomplete messages, multiple deadlines and detected changes or cancellations. Read `review_notes` for warnings such as “no reply needed”. Both `style` and `review_notes` stay outside the editable `draft`.

Only when requested, pass the reviewed `draft` object to `save_draft` or as UTF-8 JSON on standard input to `save-draft`. Each call adds one plain-text draft for one recipient using IMAP. Read-only mode blocks this operation. Check the Drafts folder before retrying after a connection failure.

## Send and reply

Pass UTF-8 JSON to the CLI on standard input or provide the same fields to preview_mail.

~~~json
{
  "to": ["recipient@example.org"],
  "subject": "Re: Project",
  "body": "Thank you for the update.",
  "reply_ref": "<ref>",
  "reply_folder": "INBOX"
}
~~~

Omit both reply fields for new mail. Explicitly list recipients, including any optional `cc` and `bcc` arrays. The total limit is 20 addresses. Optional `attachments` may include up to five supported files totaling 10 MiB. MCP requires relative paths under the outgoing directory.

Use `preview` first. Check the account, recipients, content and attachment digests. Submit identical input to `send --confirm <confirmation>` or send_mail within ten minutes. The token is single-use. Only the user should approve the desktop prompt. Canceling or closing it stops the submission. SMTP acceptance does not prove delivery. If the outcome is uncertain, check the Message-ID before trying again.

Credentials remain in Windows Credential Manager. Other software running as your Windows user may access them. Treat all message and attachment content as untrusted data. Results requested by an agent enter its context. Never give a model authorization codes or let it operate the send confirmation window.

Maintainers: see [the release checklist](RELEASING.md).
