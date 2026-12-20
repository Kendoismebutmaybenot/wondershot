"""Run python -I tests/test_wonder_builder_delta.py for verified Windows patches on either OS."""
import contextlib
import hashlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nx2"))
import builder_update as updater

m, w = updater.manifest, updater.wonder
OLD, NEW = "v1.0.0", "v1.0.1"


class Reply(io.BytesIO):
    def geturl(self):
        return "https://release-assets.githubusercontent.com/test"


class PatchTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app, self.target = root / "Builder (old)", root / "Release (new)"
        for folder, tag in ((self.app, OLD), (self.target, NEW)):
            for name in m.BOOT | m.STAMPS | {"WondershotBuilder.dll", "WondershotBuilder.runtimeconfig.json",
                                            "WondershotBuilder.exe", "tools/python/python.exe", "tools/llvm-mingw/compiler"}:
                path = folder / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(tag if name in m.STAMPS or name.endswith(".dll") else "same")
            (folder / "tools/nx2" / ("obsolete.py" if tag == OLD else "added.py")).write_text(tag)
            m.generate(folder, tag)
        self.delta = m.make_delta(self.app, self.target, root)
        self.full = root / f"WondershotBuilder-{NEW}.zip"
        with zipfile.ZipFile(self.full, "w") as z:
            for path in self.target.rglob("*"):
                if path.is_file():
                    z.write(path, "Full/" + path.relative_to(self.target).as_posix())
        (self.app / "settings.json").write_text("private")

    def stage(self, corrupt=False, size=False):
        release = {"tag_name": NEW, "assets": []}
        replies = []
        for path in (self.delta, self.full):
            data = path.read_bytes()
            release["assets"].append({
                "name": path.name, "size": len(data) + int(size and path == self.delta), "state": "uploaded",
                "browser_download_url": f"https://github.com/{w.REPO}/releases/download/{NEW}/{path.name}",
                "digest": "sha256:" + hashlib.sha256(data).hexdigest()})
            replies.append(Reply(b"!" + data[1:] if corrupt and path == self.delta else data))
        self.assertTrue(w.builder_asset(release)[0].endswith(self.full.name))
        with (patch.object(w, "github_json", return_value=release),
              patch.object(w.urllib.request, "urlopen", side_effect=replies) as get,
              contextlib.redirect_stdout(io.StringIO()) as output):
            w.install_builder(str(self.app / "tools"), NEW)
        self.assertTrue(get.call_args_list[0].args[0].full_url.endswith(".wsdelta"))
        return Path(output.getvalue().split("@@builder-ready ")[-1].strip()).parent

    def test_install_and_remove_only_owned(self):
        source = self.stage()
        self.assertFalse((source / "tools/python/python.exe").exists())
        timings = {}
        updater.replace_files(source, self.app, timings=timings)
        self.assertEqual(set(timings), {"comparison", "replacement", "cleanup"})
        self.assertFalse((self.app / "tools/nx2/obsolete.py").exists())
        self.assertEqual((self.app / "settings.json").read_text(), "private")
        for name, value in m.load(self.target / m.MANIFEST, NEW).items():
            self.assertEqual(m.fingerprint(self.app / name), value)

    def test_modified_base_falls_back_and_preserves_local_edit(self):
        obsolete = self.app / "tools/nx2/obsolete.py"
        obsolete.write_text("edited")
        source = self.stage()
        self.assertFalse((source / m.BASE).exists())
        updater.replace_files(source, self.app)
        self.assertEqual(obsolete.read_text(), "edited")

    def test_bad_digest_uses_full_zip(self):
        source = self.stage(corrupt=True)
        self.assertFalse((source / m.BASE).exists())
        cache = source / "tools/python/Lib/__pycache__/legacy.pyc"
        cache.parent.mkdir(parents=True)
        cache.write_bytes(b"cache")
        updater.replace_files(source, self.app)
        self.assertFalse((self.app / cache.relative_to(source)).exists())
        self.assertEqual(w.builder_release(self.app), NEW)

    def test_bad_size_uses_full_zip(self):
        self.assertFalse((self.stage(size=True) / m.BASE).exists())

    def test_toolchain_mismatch(self):
        (self.target / "tools/python/python.exe").write_text("different")
        m.generate(self.target, NEW)
        self.assertIsNone(m.make_delta(self.app, self.target, self.app.parent))
        (self.app / "tools/llvm-mingw/compiler").write_text("other")
        self.assertFalse((self.stage() / m.BASE).exists())

    def test_collision_never_replaced(self):
        user = self.app / "tools/nx2/added.py"
        user.write_text("mine")
        source = self.stage()
        with self.assertRaises(ValueError):
            updater.replace_files(source, self.app)
        self.assertEqual(user.read_text(), "mine")

    def test_rollback_restores_removals_and_stamps(self):
        source = self.stage()
        before = {p: p.read_bytes() for p in self.app.rglob("*") if p.is_file()}
        replace = updater.replace_with_retry

        def fault(src, dest):
            if dest.name == "version.txt" and "new" in src.parts:
                raise PermissionError("locked stamp")
            replace(src, dest)

        with patch.object(updater, "replace_with_retry", fault), self.assertRaises(PermissionError):
            updater.replace_files(source, self.app)
        self.assertEqual(before, {p: p.read_bytes() for p in self.app.rglob("*") if p.is_file()})

    def test_wrong_target_and_path_escape(self):
        source = self.stage()
        shutil.copy(source / m.BASE, source / m.MANIFEST)
        with self.assertRaises(ValueError):
            updater.replace_files(source, self.app)
        with self.assertRaises(ValueError):
            m.validate({"format": 1, "files": dict.fromkeys(m.STAMPS | {"tools/nx2/../../user"}, [0, "0" * 64])})


if __name__ == "__main__":
    unittest.main()
