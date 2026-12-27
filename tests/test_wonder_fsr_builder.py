"""FSR 4 Builder integration with synthetic files: no AMD binaries, GPU, network or game needed."""
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_wonder_fsr_test", ROOT / "nx2/make_wonder.py")
wonder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wonder)
sys.path.insert(0, str(ROOT / "scripts"))
import fetch


class BuilderFsr(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out, self.game, self.work = base / "game output", base / "source", base / "work"
        self.out.mkdir()
        for entry in ("exefs", "romfs"):
            (self.game / entry).mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(base / "cache"), LONGSHOT_FSR="1"))
        self.enterContext(patch.object(wonder, "LINUX", False))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.sdk = fetch.FSR
        self.contents = {path: ("fictional / " + name).encode() for path, _, name in self.sdk.files}
        table = [(path, hashlib.sha256(self.contents[path]).hexdigest(), name) for path, _, name in self.sdk.files]
        self.enterContext(patch.object(self.sdk, "files", table))
        self.requests = []
        def fake_open(url, timeout):
            self.assertTrue(url.startswith(self.sdk.base + "/"), url)
            path = url[len(self.sdk.base) + 1:]
            self.requests.append(path)
            return io.BytesIO(self.contents[path])
        self.enterContext(patch.object(fetch.helpers, "urlopen", side_effect=fake_open))
        for method in ("ensure_tools", "check_modules", "assemble", "make_wide_ui", "make_hdr", "make_shaders"):
            self.enterContext(patch.object(wonder, method))
        self.enterContext(patch.object(wonder, "module_id", return_value=wonder.SUPPORTED_BUILD))
        self.enterContext(patch.object(wonder, "romfs_boot_error", return_value=None))
        self.enterContext(patch.object(wonder, "needs_layering", return_value=False))
        self.enterContext(patch.object(wonder, "installed_version", return_value="v1.0.0"))
        self.compile = self.enterContext(patch.object(wonder, "run"))

    def build(self, opt):
        self.compile.reset_mock()
        wonder.build(str(self.game), str(self.out), str(self.work), str(ROOT), 1, fsr4=opt)
        calls = [c for c in self.compile.call_args_list if any(str(a).endswith("build.py") for a in c.args[0])]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs["env"]["LONGSHOT_FSR"], "1" if opt else "0")
        stamp = (self.out / "wondershot_version.txt").read_text().splitlines()
        self.assertEqual("fsr4=1" in stamp, opt)

    def test_xess_windows_cli_verifies_files_and_reuses_cache(self):
        sdk = fetch.XESS
        contents = {path: ("synthetic Intel file " + name).encode() for path, _, name in sdk.files}
        table = [(p, hashlib.sha256(contents[p]).hexdigest(), name) for p, _, name in sdk.files]
        prefix = sdk.base + "/"
        def read(url, timeout):
            self.assertTrue(url.startswith(prefix), url)
            name = url[len(prefix):]
            self.requests.append(name)
            return io.BytesIO(contents[name])
        def run(opt):
            argv = ["make_wonder.py", "--game", str(self.game), "--out", str(self.out),
                    "--tools", str(ROOT), "--work", str(self.work), "--jobs", "1"]
            with patch.object(sys, "argv", argv + (["--accept-intel-license"] if opt else [])):
                self.assertEqual(wonder.main(), 0)
            stamp = (self.out / "wondershot_version.txt").read_text().splitlines()
            self.assertEqual("xess=1" in stamp, opt)
            self.assertNotIn("fsr4=1", stamp)
            self.assertNotIn("dlss=1", stamp)
        with patch.object(sdk, "files", table), patch.object(fetch.helpers, "urlopen", side_effect=read):
            run(False)
            self.assertEqual(self.requests, [])
            run(True)
            self.assertTrue(sdk.complete(self.out))
            (self.out / table[-1][-1]).unlink()
            run(True)
            self.assertTrue(sdk.complete(self.out))
            run(False)
            self.assertTrue(sdk.complete(self.out))  # Install checkbox must not delete a local DLL.
            self.assertEqual(self.requests, list(contents))

    def test_xess_rejects_unaccepted_revision_linux_and_foreign_dll(self):
        with patch.object(fetch.XESS, "commit", "unaccepted"):
            with self.assertRaises(SystemExit):
                wonder.provision_xess(str(ROOT), str(self.out))
        with patch.object(wonder, "LINUX", True), patch.object(sys, "argv", ["builder", "--prepare", "--accept-intel-license"]):
            with self.assertRaises(SystemExit):
                wonder.main()
        dll = self.out / "libxess.dll"
        dll.write_bytes(b"user installed runtime")
        with self.assertRaises(SystemExit):
            wonder.provision_xess(str(ROOT), str(self.out))
        self.assertEqual(dll.read_bytes(), b"user installed runtime")
        self.assertEqual(self.requests, [])
        self.assertFalse((self.out / "wondershot_version.txt").exists())

    def test_on_off_and_offline_reenable_in_one_workspace(self):
        save = self.out / "keep.me"
        save.write_bytes(b"user data")
        self.build(False)
        self.assertEqual(self.requests, [])
        self.assertFalse(wonder.fsr4_installed(str(ROOT), str(self.out)))
        self.build(True)
        self.assertEqual(self.requests, list(self.contents))
        self.assertTrue(wonder.fsr4_installed(str(ROOT), str(self.out)))
        self.build(False)
        # Opting out compiles the non-loading stub, not a destructive DLL cleanup.
        self.assertEqual(save.read_bytes(), b"user data")
        self.build(True)
        self.assertEqual(self.requests, list(self.contents))
        (self.out / self.sdk.dlls()[0]).unlink()
        self.assertFalse(wonder.fsr4_installed(str(ROOT), str(self.out)))
        self.build(True)
        self.assertTrue(wonder.fsr4_installed(str(ROOT), str(self.out)))
        self.assertEqual(self.requests, list(self.contents))

    def test_existing_nonmatching_dll_not_replaced_or_mixed(self):
        custom = self.out / self.sdk.dlls()[0]
        custom.write_bytes(b"manually installed version")
        with self.assertRaises(SystemExit):
            self.build(True)
        self.assertEqual(custom.read_bytes(), b"manually installed version")
        self.assertFalse((self.out / self.sdk.dlls()[1]).exists())
        self.assertFalse((self.out / "wondershot_version.txt").exists())
        self.assertEqual(self.requests, [])

    def test_no_download_on_license_version_change_or_linux(self):
        with patch.object(self.sdk, "commit", "unaccepted-revision"):
            with self.assertRaises(SystemExit):
                wonder.provision_fsr4(str(ROOT), str(self.out))
        with patch.object(wonder, "LINUX", True), patch.object(sys, "argv", ["builder", "--prepare", "--accept-amd-license"]):
            with self.assertRaises(SystemExit):
                wonder.main()
        self.assertEqual(self.requests, [])

    def test_linux_opt_in_installs_without_network_and_opts_out_cleanly(self):
        import json
        from wonder_linux_fsr4 import FILES, LIBRARY, checksum
        kit = self.work.parent / "tools"
        (kit / "scripts").mkdir(parents=True)
        bundle = kit / "fsr4-linux"
        bundle.mkdir()
        header = bytearray(64)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[16:20] = b"\x03\x00\x3e\x00"
        for name in FILES:
            (bundle / name).write_bytes(header if name == LIBRARY else b"fixture notices")
        (bundle / "manifest.json").write_text(json.dumps({name: checksum(bundle / name) for name in FILES}))
        with patch.object(wonder, "LINUX", True):
            for enabled in (False, True, False):
                self.compile.reset_mock()
                wonder.build(str(self.game), str(self.out), str(self.work), str(kit), 1, fsr4=enabled)
                calls = [c for c in self.compile.call_args_list
                         if any(str(a).endswith("build.py") for a in c.args[0])]
                self.assertEqual(calls[0].kwargs["env"]["LONGSHOT_FSR"], str(int(enabled)))
                self.assertEqual("fsr4=1" in (self.out / "wondershot_version.txt").read_text(), enabled)
            self.assertEqual((self.out / LIBRARY).read_bytes(), header)
            self.assertTrue(wonder.fsr4_installed(str(kit), self.out))
            (bundle / LIBRARY).write_bytes(b"MZ tampered")
            with self.assertRaises(SystemExit):
                wonder.provision_fsr4(str(kit), self.out)
            self.assertEqual((self.out / LIBRARY).read_bytes(), header)
        self.assertEqual(self.requests, [])

    def test_bad_download_does_not_install_or_stamp(self):
        first = self.sdk.files[0][0]
        self.contents[first] = b"does not match the pinned checksum"
        with self.assertRaises(SystemExit):
            self.build(True)
        self.assertFalse(any(self.out.iterdir()))
        self.assertEqual(self.requests, [first])


if __name__ == "__main__":
    unittest.main()
