# NetEase Mail Skill and MCP server

[简体中文](README.md) · [Setup](#set-up-the-skill) · [Windows tests](https://github.com/DannB100/netease-mail-skill-mcp/actions/workflows/tests.yml) · [Security](SECURITY.md) · [MIT](LICENSE)

Search your inbox, generate on-demand local read-only inbox digests, read threads, extract text from selected attachments and reply from Windows. This independent project provides a Codex Skill, a Python CLI and a local stdio MCP server. NetEase and the schools mentioned here are unaffiliated with the project.

The MCP server starts with eight read-only tools. Draft storage, attachment access and SMTP are separate opt-ins. Sending requires a local Windows confirmation for each message.

## Try a simulated inbox

On Windows with Python 3.11–3.13, extract the ZIP and open PowerShell in the project directory. Installing dependencies requires internet access. The demo uses three synthetic messages and needs no mailbox account.

~~~powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-skill.txt
& $py -X utf8 tests\offline.py digest --unread --limit 3
~~~

Look for the weekly report (周报) and its deadline (下周五 17 点, next Friday at 5 PM). The digest keeps the original wording. See the [contribution guide](CONTRIBUTING.md) and [MIT license](LICENSE).

## Set up the Skill

1. Use Windows with Python 3.11–3.13, pip and Tk. Extract the entire ZIP. Run **安装或更新技能.cmd** to install dependencies and copy the Skill to the current user's Codex skills directory. Updates back up replaced files under the Codex home directory.
2. Enable IMAP in the mailbox web settings. Enable SMTP if you want to send. Generate a client authorization code. Never paste it into a chat, repository or MCP configuration.
3. Run **配置网易邮箱.cmd**. Enter the full address, select a service, verify the displayed endpoints and enter the client authorization code. Click **添加 / 验证并保存** to verify IMAP and set the default account. Use **设为默认账号** to switch. Removing the active account leaves the default unset.
4. Start a new Codex conversation. Try “Use $netease-mail to summarize unread messages from this week. Include deadlines and senders.”

Automatic routing covers 163.com, 126.com, yeah.net, vip.163.com, vip.126.com, 188.com and Shanghai Maritime University student mail. The legacy vip.188.com suffix uses the 188.com endpoints and needs live account verification. For custom NetEase domains, select the enterprise, Hangzhou, overseas or domain-mail preset matching your administrator's [server addresses](README.md#支持的账号). Accounts without client access or with other endpoints are unsupported.

## Run locally

From the extracted project in PowerShell, create a virtual environment for MCP and tests.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 tests\offline.py digest --unread --limit 5
.\.venv\Scripts\python.exe -X utf8 tests\offline.py search --body "交付"
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
~~~

The offline example uses synthetic messages. The suite includes a temporary Windows Credential Manager integration test. No live mailbox is required.

For Codex CLI, register the default read-only MCP server with the following command.

~~~powershell
codex mcp add netease-mail -- (Resolve-Path .\.venv\Scripts\python.exe).Path (Resolve-Path .\netease-mail\scripts\mail_server.py).Path
~~~

Other stdio clients can use the same absolute Python executable and script path. Append the desired options to the script arguments and restart the client.

| Access | MCP tools | Configuration |
| --- | --- | --- |
| Mailbox | check_inbox, list_folders, search_mail, read_mail, read_many, inbox_digest, draft_reply, delivery_check | Default |
| Save a draft | save_draft | --enable-drafts |
| Extract text | read_attachment | `--enable-attachments` |
| Save a selected attachment | download_attachment | Also set `--download-dir` to an existing, dedicated local NTFS directory |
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

### Inbox digest

Run `digest` or call `inbox_digest` for the latest 5 messages by default, up to 20 per page. Use `--unread` for unread messages or `--folder` to select another folder. The digest leaves flags untouched, skips attachments and does not save messages locally.

- `category_counts` covers the current page. Pass `next_cursor` as `--cursor` with unchanged filters to continue. Check `missing` and `failed` for gaps.
- The digest examines the first 3,000 characters per message, with a 512 KiB transfer cap per text part. For `partial_message`, check the original via `ref`. Use `next_offset` to continue reading when available.
- Local Chinese and English rules extract a short summary, up to five candidate tasks and five explicit deadlines per message with supporting snippets. Relative dates stay as written. Verify important dates against the original.
- Recognized verification-code messages return `redacted: true` and omit the original subject and body in digests. Detection is incomplete and applies only to digests. Treat all content as untrusted.

### Incoming attachments

- Extract text from PDF, DOCX, TXT, MD and CSV. PDF extraction covers up to 80 pages without OCR. DOCX extraction reads the main document XML up to 8 MiB. Document parsing runs in a separate process limited to 384 MiB and 15 seconds. Up to 200,000 characters are retained. Check `partial`, `text_status` and `next_offset`.
- Downloads also support JPEG and PNG. Each attachment is limited to 15 MiB encoded and 10 MiB decoded. Files receive generated names and a Windows Internet zone marker. No file opens automatically.

## Checking delivery

SMTP acceptance returns `accepted: true` with `delivery: unverified`. Keep the original bracketed Message-ID. Use `delivery-check "<message-id>"` or MCP `delivery_check` with the same account. Try the offline example with `python tests/offline.py delivery-check "<demo-9@example.org>"`.

Only selected headers from the latest 30 messages per folder are checked (1–100 via `--limit`). Look for `sent_copy` in Sent, and `related` or `possible_dsn` in Inbox and Junk. Confirm the sender and status separately. Check `partial`, folder errors, missing headers and older messages outside the scan. Reports referencing the original only in the body can be missed. Verify receipt at the destination before considering a retry.

## Reply drafts

Use `draft-reply "<ref>"` or `draft_reply` to generate an editable Chinese template without saving or sending. Check the suggested From address, ignored Reply-To and any quoted dates. Without a valid Message-ID the draft is unthreaded.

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
