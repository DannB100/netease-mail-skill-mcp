# 发布前检查 / Release checklist

项目使用 [MIT 许可证](LICENSE)，署名 DannB100。根目录和技能目录均保留一份，打包器会校验两份内容一致。依赖由用户安装，各自适用原许可证。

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
- MCP 默认只读。核对发信确认、草稿写入、授权码存储及收发附件独立目录的说明。不要把真实邮件、凭据、账号截图或错误日志放进示例。
- 检查仓库简介、Issue、PR、Actions 日志及历史构建产物。核对安全报告渠道和协作者权限，单独决定何时切换可见性。准备候选包和运行测试均不会更改仓库可见性。
