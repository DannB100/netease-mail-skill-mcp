import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_release import ROOT, build


class ReleaseTests(unittest.TestCase):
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
                self.assertIn("tests/test_release.py", names)
                for name in ("安装或更新技能.cmd", "配置网易邮箱.cmd"):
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
