# 发布前检查 / Release checklist

这是独立的 Windows 项目。公开源码和授予开源许可是两件事。当前未选定许可证；公开或分发前请由维护者确认权属，明确许可范围。如选用开源许可，加入相应的 `LICENSE` 后重新打包。不要把公开可读等同于允许再分发。

## 发布候选包

从仓库根目录，使用已安装项目依赖的 Windows Python 环境：

~~~powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 -m unittest discover -s tests -v
& $py -X utf8 build_release.py "dist\netease-mail-rc.zip"
Get-FileHash "dist\netease-mail-rc.zip" -Algorithm SHA256
~~~

- 使用全新的文件名；打包器拒绝覆盖。它按允许清单打包源码、文档、安装脚本及模拟试用文件，不带 Git 历史、本地凭据、缓存、旧 ZIP 或虚拟环境。
- 将 ZIP 解压到新目录，再从解压目录使用上面的 Python 解释器执行 `tests\offline.py search --unread`，以及 `netease-mail\scripts\netease.py --help`，核对中文文件名和上述入口。不拿真实账户验证公开包。
- 发布前检查待公开的全部分支、标签、Git 作者元数据和附件，不只查最新提交。若发现真实授权码，先撤销再处理历史；不要只删除工作区文件。
- 确认 Windows Python 3.11、3.12、3.13 的 CI 均通过，再发布包及上面的 SHA-256。仅在有独立测试账号和授权时，才单独做真实 IMAP/SMTP 验证；应明确区分已验证和未验证的服务区。
- 发信默认关闭。向用户明确说明本地逐封确认、授权码存储、收件附件和待发文件的独立目录。不要把真实邮件、凭据、账号截图或错误日志放进示例。
