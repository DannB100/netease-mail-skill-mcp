"""Install the known skill files without touching credentials or Codex configuration."""

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from shutil import copy2

SOURCE = Path(__file__).resolve().parent / "netease-mail"
FILES = (
    "LICENSE",
    "scripts/mail_providers.py",
    "scripts/mail_approval.py",
    "scripts/mail_accounts.py",
    "scripts/mail_content.py",
    "scripts/mail_digest.py",
    "scripts/mail_evidence.py",
    "scripts/mail_attachments.py",
    "scripts/mail_incoming.py",
    "scripts/attachment_manager.py",
    "scripts/mail_extract.py",
    "scripts/mail_followup.py",
    "scripts/mail_reader.py",
    "scripts/mail_reply.py",
    "scripts/mail_sender.py",
    "scripts/mail_timeline.py",
    "scripts/netease.py",
    "scripts/mail_server.py",
    "scripts/setup_mail.pyw",
    "agents/openai.yaml",
    "SKILL.md",
)


def install(source, destination, backups):
    """Back up only files we manage, and never copy caches or local configuration."""
    if source.resolve() == destination.resolve():
        raise ValueError("请从项目根目录运行安装程序。")
    if (destination / "SKILL.md").is_file():
        content = (destination / "SKILL.md").read_text(encoding="utf-8-sig")
        if "name: netease-mail" not in content.splitlines():
            raise ValueError("目标目录里有其他技能，已停止安装。")
    changed = []
    for name in FILES:
        src, dest = source / name, destination / name
        if not src.is_file():
            raise ValueError(f"项目不完整，缺少 {name}。")
        if not dest.resolve().is_relative_to(destination.resolve()) or dest.is_symlink():
            raise ValueError(f"目标路径包含外部链接，已停止安装。请检查 {name}。")
        if dest.exists() and not dest.is_file():
            raise ValueError(f"目标路径被占用，请检查 {name}。")
        if not dest.exists() or src.read_bytes() != dest.read_bytes():
            changed.append(name)

    backup = None
    existing = [name for name in changed if (destination / name).exists()]
    if existing:
        backup = backups / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup.mkdir(parents=True, exist_ok=False)
        for name in existing:
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            copy2(destination / name, backup / name)
        print(f"已备份将被更新的文件，位置为 {backup}")

    if changed:
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination) as tmp:
            stage = Path(tmp)
            for name in changed:
                (stage / name).parent.mkdir(parents=True, exist_ok=True)
                (destination / name).parent.mkdir(parents=True, exist_ok=True)
                copy2(source / name, stage / name)
            for name in changed:
                os.replace(stage / name, destination / name)

    if any((source / name).read_bytes() != (destination / name).read_bytes() for name in FILES):
        raise ValueError("文件校验未通过，请从完整的项目目录重新安装。")
    return len(changed), backup


def main():
    if sys.version_info < (3, 11):  # noqa: UP036 - report an actionable error on older Windows installs
        raise SystemExit("需要 Python 3.11 或更新版本，推荐 Python 3.12。")
    try:
        import defusedxml.ElementTree  # noqa: F401
        import imapclient.response_parser  # noqa: F401
        import pypdf  # noqa: F401
        import win32cred  # noqa: F401
    except ImportError:
        raise SystemExit("缺少运行依赖，请先运行安装或更新技能.cmd。") from None
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    dest = home / "skills" / SOURCE.name
    if dest.is_symlink() or dest.resolve() != (dest.parent.resolve() / SOURCE.name):
        raise SystemExit("技能目录指向另一位置，已停止安装。")
    try:
        count, _ = install(SOURCE, dest, home / "backups" / SOURCE.name)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"安装未完成。{exc}") from None
    print(f"已校验 {len(FILES)} 个文件，更新 {count} 个。技能目录为 {dest}")
    print("首次使用请双击“配置网易邮箱.cmd”。完成后在 Codex 新对话中使用 $netease-mail。")


if __name__ == "__main__":
    main()
