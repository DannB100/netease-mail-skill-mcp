## 变更说明 / Summary

- 简述本次改动目标与影响范围（Briefly describe what changed and why）。
- 关联 Issue（如有，如 `Fixes #123` / Related issue if any）。

## 安全与隐私自查 / Security & Privacy Checklist

- [ ] 未包含真实邮箱地址、授权码、凭据、真实邮件正文/附件或含敏感信息的日志与截图（No real accounts, credentials, message content, attachments, or sensitive logs/screenshots）。
- [ ] 未破坏默认只读边界、本地人工确认或路径/类型安全限制（Preserves read-only defaults, local manual confirmation, and path/type guardrails）。
- [ ] 如涉及安全漏洞修复，已在提交前遵循 `SECURITY.md` 沟通流程（Security fixes follow `SECURITY.md`）。

## 离线测试 / Offline Verification

请用模拟邮箱验证，并勾选实际完成的检查。Use synthetic data and mark completed checks.

- [ ] 已运行 `.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v` 并全部通过
- [ ] 如改动 CLI/MCP，已用 `tests/offline.py` 离线抽测
- [ ] 如新增脚本或测试文件，已同步更新安装与打包清单及中英文说明（如有需要）

## 补充说明 / Notes

列出已知局限或待审阅要点（Known limitations or review focus）。
