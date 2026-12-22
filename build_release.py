"""Build the local release ZIP from an explicit source allowlist (no Git history)."""

import argparse
import hashlib
import stat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from install_skill import FILES

ROOT = Path(__file__).resolve().parent
ROOT_FILES = (
    "LICENSE",
    "README.md",
    "README.en.md",
    "docs/digest.gif",
    "docs/setup.png",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "RELEASING.md",
    "install_skill.py",
    "build_release.py",
    "requirements.txt",
    "requirements-skill.txt",
    "安装或更新技能.cmd",
    "配置网易邮箱.cmd",
    "整理收件附件.cmd",
)
TEST_FILES = (
    "fake_imap.py",
    "offline.py",
    "test_accounts.py",
    "test_content.py",
    "test_digest.py",
    "test_evidence.py",
    "test_followup.py",
    "test_incoming.py",
    "test_install.py",
    "test_mail.py",
    "test_multi_search.py",
    "test_organizer_v13.py",
    "test_providers.py",
    "test_release.py",
    "test_reply_styles.py",
    "test_sender.py",
    "test_timeline.py",
)


def build(root: Path, output: Path) -> str:
    root = root.resolve()
    paths = sorted(
        (
            *ROOT_FILES,
            *(f"netease-mail/{p}" for p in FILES),
            *(f"tests/{p}" for p in TEST_FILES),
        )
    )
    for name in paths:
        p = root / name
        if not p.is_file() or p.resolve() != p or p.stat().st_nlink != 1:
            raise ValueError(f"Missing or linked release source: {name}")
    if (root / "LICENSE").read_bytes() != (root / "netease-mail/LICENSE").read_bytes():
        raise ValueError("Skill and repository licenses differ")
    output = output.absolute()
    if output.suffix.lower() != ".zip":
        raise ValueError("Release output must end in .zip")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Refuse to overwrite a previous package, even through a link.
    with output.open("xb") as target, ZipFile(target, "w") as archive:
        for name in paths:
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            data = (root / name).read_bytes()
            if name.endswith(".cmd"):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(output) as archive:
        if archive.namelist() != paths or archive.testzip() is not None:
            raise ValueError("Release ZIP verification failed")
    return hashlib.sha256(output.read_bytes()).hexdigest()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path, help="New ZIP path; refuse to overwrite")
    args = cli.parse_args()
    try:
        digest = build(ROOT, args.output)
    except (OSError, ValueError) as error:
        cli.exit(1, f"{error}\n")
    print(f"SHA256  {digest}  {args.output}")


if __name__ == "__main__":
    main()
