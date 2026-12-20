# 更新记录 / Changelog

## v1.3.0-rc.1 · 本地候选 / Local candidate

- 附件整理：指定已保存账号而不改默认；组合名称、扩展名/MIME、收件日期与编码大小；全选本页、两阶段按件进度、原名对应实际路径、只重试失败项与本窗口去重。
- Scoped attachment inventory and text extraction link cross-account searches to individual files. Saving from an explicitly selected account requires a separate MCP opt-in; old defaults and SMTP confirmation remain unchanged.
- 收件摘要增加可追溯的回信信号，区分“被要求回信”“无需回复”“需复核”“未检出”。它只根据当前作者正文，不是催办、回信或投递凭证。
- Clearer errors for changed account scope, vanished messages and invalid references; limited charset fallback for mislabeled UTF-8 Chinese mail. Offline two-account native organizer, stdio tests and disposable download rehearsal. No new runtime dependencies.
- This is a review candidate, not a new public tag or release. See [release checks](RELEASING.md) and [security](SECURITY.md).

## v1.2.0

跨账号摘要、已发邮件待回复核对及会话时间线。Cross-account digests, pending reply checks and conversation timelines.
