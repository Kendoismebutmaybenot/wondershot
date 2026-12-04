"""Keep the lift's placeholder functions in sync with native Local Wireless support."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


class OnlineLiftTests(unittest.TestCase):
    def test_only_offline_linux_needs_room_stubs(self):
        root = Path(__file__).resolve().parents[1]
        with mock.patch.object(sys, "path", [str(root / "nx2"), *sys.path]):
            import standalone
        with tempfile.TemporaryDirectory() as tmp:
            host = Path(tmp)
            (host / "nn_wonder_ldn.c").write_text("HLE(room) {}\n")
            archive = Path(standalone.linux_online_archive(host))
            with mock.patch.object(standalone.toolchain, "windows", return_value=False):
                self.assertNotIn("imp_room", standalone.implemented(host))
                archive.parent.mkdir()
                archive.touch()
                self.assertIn("imp_room", standalone.implemented(host))
                archive.unlink()
            with mock.patch.object(standalone.toolchain, "windows", return_value=True):
                self.assertIn("imp_room", standalone.implemented(host))
