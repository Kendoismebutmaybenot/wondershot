"""The offline Windows package must remain installable by the alpha.44 updater."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile


spec = importlib.util.spec_from_file_location("wonder_package", Path(__file__).resolve().parents[1] / "scripts" / "wonder_builder_package.py")
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class LegacyPackageTests(unittest.TestCase):
    def test_remove_build_artifacts_preserves_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            emitter = root / 'third_party/a64-kit/lift'
            emitter.mkdir(parents=True)
            for name in ('a64emit.dll', 'a64emit.dll.sha1', 'a64emit.lib', 'a64emit.cpp'):
                (emitter / name).touch()
            cache = root / 'cpm/vma/bin'
            cache.mkdir(parents=True)
            (cache / 'sample.spv').touch()
            (cache / 'source.cpp').touch()
            package.remove_build_artifacts(temp)
            self.assertEqual(sorted(p.name for p in emitter.iterdir()), ['a64emit.cpp'])
            self.assertEqual(sorted(p.name for p in cache.iterdir()), ['source.cpp'])

    def test_trim_removes_only_other_target_sysroots(self):
        with tempfile.TemporaryDirectory() as temp:
            mingw = Path(temp) / "llvm-mingw"
            for name in (*package.UNUSED_MINGW_TARGETS, "x86_64-w64-mingw32", "bin"):
                (mingw / name).mkdir(parents=True)
                (mingw / name / "file").write_text(name)
            package.trim_mingw(temp)
            for name in package.UNUSED_MINGW_TARGETS:
                self.assertFalse((mingw / name).exists())
            self.assertTrue((mingw / "x86_64-w64-mingw32" / "file").is_file())
            self.assertTrue((mingw / "bin" / "file").is_file())

    def test_zip_refuses_legacy_limit_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "Builder"
            folder.mkdir()
            (folder / "data").write_bytes(b"abcd")
            output = Path(temp) / "builder.zip"
            with patch.object(package, "LEGACY_EXPANDED_LIMIT", 3):
                with self.assertRaisesRegex(ValueError, "alpha.44"):
                    package.make_zip(str(folder), str(output))
            self.assertFalse(output.exists())
            with patch.object(package, "LEGACY_EXPANDED_LIMIT", 4):
                package.make_zip(str(folder), str(output))
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.read("Builder/data"), b"abcd")
            with patch.object(package, "LEGACY_ZIP_LIMIT", 1):
                with self.assertRaisesRegex(ValueError, "download size"):
                    package.make_zip(str(folder), str(output))
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
