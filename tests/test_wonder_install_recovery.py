"""Exercise the install boundary with synthetic user data and real process interruption."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import make_wonder as builder


class Recovery(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Wonder game (test) ")))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        for name in ("wonder.exe", "wondershot_version.txt", "romfs/level", "user/save/one/a", "user/save/two/b"):
            path = self.out / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(name)

    def test_interrupted_install_and_retry(self):
        worker = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import make_wonder as builder
out = Path(sys.argv[2])
with builder.install_transaction(out, builder.GAME_OUTPUTS, 'game'):
    (out / 'wonder.exe').write_text('partial')
    (out / 'wondershot_version.txt').unlink()
    (out / 'romfs/level').unlink()
    (out / 'image.bin').touch()
    os._exit(42)
"""
        code = subprocess.call([sys.executable, "-I", "-B", "-c", worker, str(ROOT / "nx2"), str(self.out)])
        self.assertEqual(code, 42)
        for _ in range(2):
            builder.recover_install(self.out, builder.GAME_OUTPUTS, "game")
        self.assertFalse((self.out / "image.bin").exists())
        for name in ("wonder.exe", "wondershot_version.txt", "romfs/level"):
            self.assertEqual((self.out / name).read_text(), name)
        with builder.install_transaction(self.out, builder.GAME_OUTPUTS, "game"):
            (self.out / "wonder.exe").write_text("complete")
        self.assertEqual((self.out / "wonder.exe").read_text(), "complete")
        for name in ("user/save/one/a", "user/save/two/b"):
            self.assertEqual((self.out / name).read_text(), name)

    def test_failed_source_update(self):
        for name in ("nx2", "host", "third_party"):
            (self.out / name).mkdir()
            (self.out / name / "original").touch()
        with self.assertRaises(SystemExit):
            with builder.install_transaction(self.out, builder.SOURCE_OUTPUTS, "sources"):
                for name in ("nx2", "host", "third_party"):
                    (self.out / name / "original").unlink()
                (self.out / "version.txt").write_text("bad")
                builder.fail("interrupted")
        self.assertFalse((self.out / "version.txt").exists())
        for name in ("nx2", "host", "third_party"):
            self.assertTrue((self.out / name / "original").exists())


if __name__ == "__main__":
    unittest.main()
