# 更新记录 / Changelog

## v1.3.0-rc.3 · 候选版 / Release candidate

- 指定账号拟稿可用 `draft-reply REF --account ADDRESS` 或 MCP 的 `draft_account_reply`。沿用原信来源、文件夹和关联校验，不切换默认账号。保存、预览和发送权限保持不变。
- Long messages now include segment summaries. Digests and reply suggestions analyze up to 30,000 characters by default. Set `max_segments=1` for the previous 3,000-character digest window. The 512 KiB transfer limit per text part stays in place.
- 分段前统一判断验证码、历史引用和回信线索，保留跨段的截止时间依据。修复 HTML 部分读取时未结束的注释可能混入正文的问题。
- Reproduce both features with `tests/offline.py --long-demo` using a synthetic two-account inbox, without login or SMTP.

## v1.3.0-rc.2 · 候选版 / Release candidate

- 新增 `search_attachments` 与 `search-attachments`，与桌面整理器共用筛选条件。每页只登录一次，支持指定来源、筛选和分页，明确提示缺失和截断。
- The organizer supports previous pages, scaled minimum dimensions and selectable paths. All sample inbox files can be saved in the disposable demo, including two with identical names.
- 摘要和拟稿识别常见 HTML 引用块，避免把旧信的截止时间当成新要求。普通阅读和正文搜索保留引用内容。
- Attachment searches reject cursors from other filters. Invalid or overlong original names cannot be selected for download.

## v1.3.0-rc.1 · 本地候选 / Local candidate

- 附件整理：指定已保存账号而不改默认；组合名称、扩展名/MIME、收件日期与编码大小；全选本页、两阶段按件进度、原名对应实际路径、只重试失败项与本窗口去重。
- Scoped attachment inventory and text extraction link cross-account searches to individual files. Saving from an explicitly selected account requires a separate MCP opt-in; old defaults and SMTP confirmation remain unchanged.
- 收件摘要增加可追溯的回信信号，区分“被要求回信”“无需回复”“需复核”“未检出”。它只根据当前作者正文，不是催办、回信或投递凭证。
- Clearer errors for changed account scope, vanished messages and invalid references; limited charset fallback for mislabeled UTF-8 Chinese mail. Offline two-account native organizer, stdio tests and disposable download rehearsal. No new runtime dependencies.
- This is a review candidate, not a new public tag or release. See [release checks](RELEASING.md) and [security](SECURITY.md).

## v1.2.0

跨账号摘要、已发邮件待回复核对及会话时间线。Cross-account digests, pending reply checks and conversation timelines.
