"""Install into a temporary Codex home only."""

import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "install_skill.py"


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "临时 Codex"
        self.dest = self.home / "skills" / "netease-mail"
        self.backups = self.home / "backups"
        self.module = runpy.run_path(str(INSTALLER))

    def invoke(self):
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(INSTALLER)],
            env={**os.environ, "CODEX_HOME": str(self.home)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=True,
        )

    def test_new_install_and_repeat(self):
        self.invoke()
        files = {p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*") if p.is_file()}
        self.assertEqual(files, set(self.module["FILES"]))
        self.invoke()
        self.assertFalse(self.backups.exists())
        result = subprocess.run(
            [sys.executable, str(self.dest / "scripts/netease.py"), "--help"],
            capture_output=True,
            timeout=15,
            check=True,
        )
        self.assertIn(b"read-many", result.stdout)

    def test_update_preserves_local_files_and_backs_up_only_changed_files(self):
        self.invoke()
        config = self.dest / "local.cfg"
        config.write_text("local preferences")
        script = self.dest / "scripts/netease.py"
        script.write_text("# my local change")
        self.invoke()
        self.assertEqual(config.read_text(), "local preferences")
        backups = [p for p in self.backups.rglob("*") if p.is_file()]
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "# my local change")
        self.assertEqual(script.read_bytes(), (ROOT / "netease-mail/scripts/netease.py").read_bytes())

    def test_unrelated_skill_is_never_overwritten(self):
        self.dest.mkdir(parents=True)
        other = self.dest / "SKILL.md"
        other.write_text("---\nname: another-skill\n---")
        with self.assertRaises(ValueError):
            self.module["install"](ROOT / "netease-mail", self.dest, self.backups)
        self.assertEqual(list(self.dest.iterdir()), [other])

    def test_missing_source_does_not_change_destination(self):
        self.invoke()
        with self.assertRaises(ValueError):
            self.module["install"](self.home / "missing", self.dest, self.backups)
        self.assertFalse(self.backups.exists())
