---
name: 问题反馈 / Bug Report
about: 报告复现步骤明确的程序缺陷（安全漏洞请勿公开提交）
title: "[Bug] "
labels: bug
assignees: ''
---

> **隐私与安全提醒 / Privacy & Security Notice**
> - 请勿粘贴真实邮箱地址、授权码/凭据、邮件正文、附件内容、含隐私的截图或原始调试日志。
> - Do not include real email addresses, authorization codes/credentials, message bodies, attachments, sensitive screenshots, or raw logs.
> - 如涉及安全漏洞，请勿在此公开提交。请按仓库内 `SECURITY.md` 说明通过 GitHub 私密安全通道报告（Report security issues privately per `SECURITY.md`）。

## 问题描述 / Summary

简述实际现象与预期行为（Describe what happened vs. what you expected）。

## 离线复现步骤 / Offline Reproduction

优先使用模拟邮箱入口 `tests/offline.py` 或 `unittest` 最小化复现（Prefer reproducing offline with `tests/offline.py` or a minimal synthetic unit test）。

1. 执行的命令或工具名称（Command or MCP tool name，脱敏参数）
2. 使用的脱敏示例输入（Sanitized synthetic input）
3. 观察到的错误码或脱敏提示（Observed sanitized error message）

## 环境信息 / Environment

- Windows 版本（Windows version）：
- Python 版本（Python version，如 3.12）：
- 使用入口（Entry point）：CLI / MCP / Skill / 配置窗口
- 账号类型或预设名（Mailbox type or preset ID，仅填类型如 163 / qiye-hz，勿填真实邮箱）：
