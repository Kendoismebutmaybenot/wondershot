"""Game-free opt-in bundle integrity, replacement and rollback tests."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from wonder_linux_fsr4 import FILES, LIBRARY, MANIFEST, NOTICES, RECEIPT, Provider, checksum


def bundle(base, payload):
    base.mkdir()
    header = bytearray(64)
    header[:7] = b"\x7fELF\x02\x01\x01"
    header[16:20] = b"\x03\x00\x3e\x00"
    (base / LIBRARY).write_bytes(header + payload)
    (base / NOTICES).write_bytes(b"fixture notices: " + payload)
    (base / MANIFEST).write_text(json.dumps({name: checksum(base / name) for name in FILES}))
    return Provider(base)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.old = root / "old bundle"
        self.new = root / "new bundle"
        self.out = root / "game data"
        self.out.mkdir()
        self.original = bundle(self.old, b"old")
        self.update = bundle(self.new, b"new")

    def test_unmanaged_provider_is_not_overwritten(self):
        user = self.out / LIBRARY
        user.write_bytes(b"user's provider")
        with self.assertRaises(ValueError):
            self.update.install(self.new, self.out)
        self.assertEqual(user.read_bytes(), b"user's provider")
        self.assertFalse((self.out / RECEIPT).exists())

    def test_upgrade_and_repair_keep_other_files(self):
        save = self.out / "unrelated"
        save.write_text("keep")
        self.original.install(self.old, self.out)
        self.update.install(self.new, self.out)
        self.assertTrue(self.update.complete(self.out))
        (self.out / LIBRARY).unlink()
        self.update.install(self.new, self.out)
        self.assertTrue(self.update.complete(self.out))
        self.assertEqual(save.read_text(), "keep")

    def test_replace_failure_restores_previous_provider(self):
        self.original.install(self.old, self.out)
        original_replace = Path.replace

        def replace(path, target):
            if path.name == LIBRARY:
                raise OSError("simulated rename failure")
            return original_replace(path, target)

        with patch.object(Path, "replace", replace), self.assertRaises(OSError):
            self.update.install(self.new, self.out)
        self.assertTrue(self.original.complete(self.out))
        self.assertEqual(json.loads((self.out / RECEIPT).read_text()), self.original.hashes)
        self.assertFalse(any(p.is_dir() for p in self.out.glob(".wondershot-fsr4-*")))

    def test_valid_checksum_does_not_accept_windows_binary(self):
        binary = self.new / LIBRARY
        binary.write_bytes(b"MZ" + bytes(100))
        hashes = {name: checksum(self.new / name) for name in FILES}
        (self.new / MANIFEST).write_text(json.dumps(hashes))
        with self.assertRaises(ValueError):
            Provider(self.new).install(self.new, self.out)
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
