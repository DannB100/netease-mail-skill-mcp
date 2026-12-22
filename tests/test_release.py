import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_release import ROOT, build


class ReleaseTests(unittest.TestCase):
    def test_extracted_package_installs_and_runs_offline_from_unicode_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "网易邮箱 demo"
            package = root / "candidate.zip"
            build(ROOT, package)
            with ZipFile(package) as archive:
                archive.extractall(src)
            home = root / "codex"
            env = {
                **os.environ,
                "CODEX_HOME": str(home),
                "LOCALAPPDATA": str(root / "local"),
                "NETEASE_MAIL_READ_ONLY": "1",
            }

            def run(script, *args):
                return subprocess.check_output(
                    [sys.executable, "-X", "utf8", str(script), *args],
                    env=env,
                    cwd=src,
                    timeout=30,
                )

            run("install_skill.py")
            skill = home / "skills" / "netease-mail"
            self.assertEqual((skill / "LICENSE").read_bytes(), (ROOT / "LICENSE").read_bytes())
            self.assertIn(b"delivery-check", run(skill / "scripts/netease.py", "--help"))
            self.assertIn(b"--account", run(skill / "scripts/netease.py", "search-attachments", "--help"))
            files = json.loads(run(
                "tests/offline.py", "search-attachments", "--account", "demo@126.com",
                "--kind", "text/csv", "--min-kib", "0", "--max-kib", "1",
            ))
            self.assertEqual([f["name"] for f in files["attachments"]], ["课程安排.csv"])
            self.assertNotIn("模拟教室", str(files))
            digest = json.loads(run("tests/offline.py", "digest", "--unread", "--limit", "3"))
            self.assertEqual(digest["count"], 3)
            self.assertEqual(digest["messages"][1]["reply_signal"]["status"], "not_requested")
            self.assertEqual(digest["messages"][1]["deadlines"][0]["mention"], "下周五 17 点")
            args = ["tests/offline.py", "--long-demo"]
            course, = json.loads(run(*args, "digest", "--account", "demo@126.com"))["messages"]
            self.assertEqual(len(course["segments"]), 2)
            draft = json.loads(run(*args, "draft-reply", course["ref"], "--account", course["account"]))
            self.assertEqual(draft["draft"]["sender"], "demo@126.com")
            self.assertIn("周四 18:00", draft["draft"]["body"])
            self.assertFalse(draft["sent"] or draft["saved"])
            # Use an independent synthetic-only process for the opt-in disposable save.
            rehearsal = json.loads(subprocess.check_output(
                [sys.executable, "-X", "utf8", "tests/offline.py", "organizer-check"],
                cwd=src, env={**env, "NETEASE_MAIL_READ_ONLY": "0"}, timeout=30,
            ))
            self.assertEqual((rehearsal["saved"], rehearsal["failed"]), (1, 0))
            self.assertEqual(rehearsal["files"][0]["original"], "课程安排.csv")
            self.assertTrue(rehearsal["files"][0]["content_ok"])
            self.assertNotEqual(rehearsal["files"][0]["saved_name"], "课程安排.csv")
            rebuilt = root / "rebuilt.zip"
            self.assertEqual(build(src, rebuilt), build(ROOT, root / "reference.zip"))

    def test_license_required_and_kept_in_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "test.zip"
            build(ROOT, root / "original.zip")
            with ZipFile(root / "original.zip") as archive:
                archive.extractall(root)
            (root / "LICENSE").rename(root / "original.txt")
            with self.assertRaisesRegex(ValueError, "LICENSE"):
                build(root, target)
            (root / "LICENSE").write_text("unexpected license", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "licenses differ"):
                build(root, target)
            self.assertFalse(target.exists())

    def test_archive_contains_skill_and_launchers_not_local_state(self):
        with tempfile.TemporaryDirectory() as d:
            one = Path(d) / "one.zip"
            two = Path(d) / "two.zip"
            self.assertEqual(build(ROOT, one), build(ROOT, two))
            with ZipFile(one) as archive:
                names = archive.namelist()
                self.assertIn("安装或更新技能.cmd", names)
                self.assertIn("配置网易邮箱.cmd", names)
                self.assertIn("tests/offline.py", names)
                self.assertIn("build_release.py", names)
                for doc in ("README.md", "README.en.md"):
                    for asset in ("docs/digest.gif", "docs/setup.png"):
                        self.assertIn(f"({asset})".encode(), archive.read(doc))
                        self.assertEqual(archive.read(asset), (ROOT / asset).read_bytes())
                self.assertIn("tests/test_release.py", names)
                for name in ("安装或更新技能.cmd", "配置网易邮箱.cmd", "整理收件附件.cmd"):
                    data = archive.read(name)
                    self.assertIn(b"\r\n", data)
                    self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
                from install_skill import FILES

                for rel in FILES:
                    path = f"netease-mail/{rel}"
                    self.assertEqual(archive.read(path), (ROOT / path).read_bytes())
                self.assertFalse(
                    any(
                        n.startswith((".git", ".venv", "dist/"))
                        or "__pycache__" in n
                        or Path(n).suffix in {".zip", ".eml", ".mbox"}
                        for n in names
                    )
                )
            with self.assertRaises(FileExistsError):
                build(ROOT, one)
