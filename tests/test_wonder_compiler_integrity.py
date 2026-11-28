"""Compiler integrity and repair in the Wondershot Builder."""
import contextlib
import hashlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

spec = importlib.util.spec_from_file_location('wonder', Path(__file__).resolve().parents[1] / 'nx2/make_wonder.py')
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

class CompilerIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tools = Path(self.tmp) / 'tools'
        self.tools.mkdir()
        self.files = {'bin/clang.exe': b'compiler', 'bin/clang++.exe': b'cxx', 'bin/llvm-ar.exe': b'archiver'}
        hashes = {name: hashlib.sha256(data).hexdigest() for name, data in self.files.items()}
        self.enterContext(patch.object(w, 'LLVM_ESSENTIALS', hashes))
        self.enterContext(patch.object(w, 'lock_tools', return_value=[('llvm-mingw', w.LLVM_ARCHIVE_SHA256, 100, 'llvm-mingw', 'pinned', ['https://example.invalid'])]))
        self.enterContext(patch.object(w, 'MARKERS', {'llvm-mingw': 'bin/clang.exe'}))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def install(self):
        for name, data in self.files.items():
            p = self.tools / 'llvm-mingw' / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

    def download(self, urls, sha, size, target, progress):
        with zipfile.ZipFile(target, 'w') as z:
            for name, data in self.files.items():
                z.writestr('pinned/' + name, data)

    def test_healthy_install_needs_no_download(self):
        self.install()
        with patch.object(w, 'download') as download:
            w.ensure_tools(str(self.tools))
            download.assert_not_called()

    def test_missing_and_corrupt_tools_are_repaired(self):
        for defect in ('missing', 'corrupt'):
            with self.subTest(defect=defect):
                self.install()
                p = self.tools / 'llvm-mingw/bin/llvm-ar.exe'
                p.unlink() if defect == 'missing' else p.write_bytes(b'bad')
                with patch.object(w, 'download', side_effect=self.download) as download:
                    w.ensure_tools(str(self.tools))
                    self.assertEqual(download.call_count, 1)
                self.assertIsNone(w.llvm_problem(str(self.tools / 'llvm-mingw')))
                self.assertFalse((self.tools / 'llvm-mingw.previous').exists())

    def test_failed_download_preserves_existing_install(self):
        self.install()
        broken = self.tools / 'llvm-mingw/bin/llvm-ar.exe'
        broken.unlink()
        with patch.object(w, 'download', side_effect=OSError('offline')):
            with self.assertRaises(SystemExit):
                w.ensure_tools(str(self.tools))
        self.assertEqual((self.tools / 'llvm-mingw/bin/clang.exe').read_bytes(), b'compiler')
        self.assertFalse(broken.exists())

    def test_bad_extraction_does_not_replace_existing_install(self):
        self.install()
        (self.tools / 'llvm-mingw/bin/llvm-ar.exe').unlink()
        def bad_download(urls, sha, size, target, progress):
            with zipfile.ZipFile(target, 'w') as z:
                z.writestr('pinned/bin/clang.exe', b'bad')
        with patch.object(w, 'download', side_effect=bad_download):
            with self.assertRaises(SystemExit):
                w.ensure_tools(str(self.tools))
        self.assertEqual((self.tools / 'llvm-mingw/bin/clang.exe').read_bytes(), b'compiler')

if __name__ == '__main__':
    unittest.main()
