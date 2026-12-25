"""Exercise the packaged Wondershot Builder update without GitHub or game files."""
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SPEC = importlib.util.spec_from_file_location("make_wonder", Path(__file__).resolve().parents[1] / "nx2" / "make_wonder.py")
wonder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wonder)
OLD, NEW = "v0.1.1-alpha.14", "v0.1.1-alpha.15"


def package():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name in ("WondershotBuilder.exe", "WondershotBuilder.dll", "WondershotBuilder.runtimeconfig.json",
                     "tools/python/python.exe", "tools/nx2/make_wonder.py"):
            archive.writestr("Builder/" + name, "fixture")
        for stamp in ("builder_version.txt", "tools/version.txt"):
            archive.writestr("Builder/" + stamp, NEW + "\n")
    return output.getvalue()


CANONICAL = "WondershotBuilder-Windows-x64-%s.zip" % NEW
LEGACY = "WondershotBuilder-%s.zip" % NEW


def release(payload, *names):
    return {"tag_name": NEW, "zipball_url": "https://api.github.com/repos/%s/zipball/%s" % (wonder.REPO, NEW),
            "assets": [{"name": name, "state": "uploaded", "size": len(payload),
                        "digest": "sha256:" + hashlib.sha256(payload).hexdigest(),
                        "browser_download_url": "https://github.com/%s/releases/download/%s/%s" % (wonder.REPO, NEW, name)}
                       for name in names or (LEGACY,)]}


class Download(io.BytesIO):
    def geturl(self):
        return "https://release-assets.githubusercontent.com/fixture"


class BuilderUpdateTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = self.base / "Current Builder"
        self.tools = self.app / "tools"
        self.tools.mkdir(parents=True)
        (self.app / "WondershotBuilder.exe").write_bytes(b"old Builder")
        (self.app / "builder_version.txt").write_text(OLD, encoding="utf-8")
        (self.tools / "version.txt").write_text(NEW, encoding="utf-8")

    def test_full_zip_prefers_exact_platform_name_independently_of_asset_order(self):
        for names, want in [((CANONICAL,), CANONICAL), ((LEGACY,), LEGACY), ((LEGACY, CANONICAL), CANONICAL),
                            ((CANONICAL, LEGACY), CANONICAL)]:
            with self.subTest(names=names):
                r = release(b"zip", *names)
                self.assertEqual(wonder.builder_asset(r), wonder.builder_asset(r, want))
                self.assertTrue(wonder.builder_asset(r)[0].endswith("/" + want))
                self.assertIsNone(wonder.builder_asset(r, "absent.wsdelta"))

    def test_full_zip_does_not_accept_near_matches_or_unverified_metadata(self):
        wrong_names = (CANONICAL.replace("Windows-x64", "Linux-x86_64"), CANONICAL.replace(NEW, OLD),
                       CANONICAL + ".bak", CANONICAL.lower())
        self.assertIsNone(wonder.builder_asset(release(b"zip", *wrong_names)))
        for name in (CANONICAL, LEGACY):
            url = release(b"zip", name)["assets"][0]["browser_download_url"]
            for changed in ({"state": "new"}, {"browser_download_url": url.replace("github.com", "example.org")},
                            {"browser_download_url": url.replace("/" + NEW + "/", "/" + OLD + "/")},
                            {"digest": "sha256:xyz"}, {"digest": None}, {"size": 0}, {"size": True},
                            {"size": wonder.BUILDER_MAX + 1}):
                with self.subTest(name=name, changed=changed):
                    r = release(b"zip", name)
                    r["assets"][0].update(changed)
                    self.assertIsNone(wonder.builder_asset(r))
        for change in ({"draft": True}, {"tag_name": "v1.0.0/other"}):
            self.assertIsNone(wonder.builder_asset(dict(release(b"zip", CANONICAL), **change)))
        r = release(b"zip", CANONICAL, LEGACY)
        r["assets"][0]["digest"] = "not verified"
        self.assertEqual(wonder.builder_asset(r), wonder.builder_asset(r, LEGACY))

    def test_platform_only_release_is_discovered_and_staged_without_legacy_alias(self):
        payload = package()
        r = release(payload, CANONICAL)
        with (patch.object(wonder, "github_json", side_effect=[[r], r]),
              patch.object(wonder.urllib.request, "urlopen", return_value=Download(payload)) as get,
              contextlib.redirect_stdout(io.StringIO()) as out):
            wonder.check_update(str(self.tools))
            wonder.install_builder(str(self.tools), NEW)
        self.assertIn("@@builder-update " + NEW, out.getvalue().splitlines())
        self.assertEqual(get.call_args.args[0].full_url, r["assets"][0]["browser_download_url"])
        staged = Path(out.getvalue().splitlines()[-1].removeprefix("@@builder-ready "))
        self.assertEqual(wonder.builder_release(staged.parent), NEW)
        self.assertEqual(wonder.builder_release(self.app), OLD)

    def test_install_rejects_response_for_different_release_tag(self):
        r = release(package(), CANONICAL)
        with (patch.object(wonder, "github_json", return_value=r),
              patch.object(wonder.urllib.request, "urlopen") as get,
              self.assertRaisesRegex(ValueError, "no verified Builder ZIP")):
            wonder.install_builder(str(self.tools), "v2.0.0")
        get.assert_not_called()

    def test_update_is_available_when_only_game_sources_are_current(self):
        with patch.object(wonder, "github_json", return_value=[release(package())]), contextlib.redirect_stdout(io.StringIO()) as out:
            wonder.check_update(str(self.tools))
        self.assertEqual(out.getvalue().splitlines(), ["@@builder-update " + NEW, "@@update current " + NEW])

    def test_verified_package_is_installed_alongside_previous_builder(self):
        payload = package()
        with (patch.object(wonder, "github_json", return_value=release(payload)),
              patch.object(wonder.urllib.request, "urlopen", return_value=Download(payload)),
              contextlib.redirect_stdout(io.StringIO()) as out):
            wonder.install_builder(str(self.tools), NEW)
        prefix = "@@builder-ready "
        lines = out.getvalue().splitlines()
        self.assertIn("@@builder-progress Downloading 100%", lines)
        self.assertTrue(any(line.startswith("@@builder-progress Unpacking ") for line in lines))
        self.assertTrue(lines[-1].startswith(prefix))
        installed = Path(lines[-1][len(prefix):])
        self.assertEqual(installed.read_bytes(), b"fixture")
        self.assertEqual(installed.parent.parent, self.base / "WondershotBuilder-updates")
        self.assertEqual(wonder.builder_release(installed.parent), NEW)
        self.assertEqual((self.app / "WondershotBuilder.exe").read_bytes(), b"old Builder")
        self.assertEqual(list(installed.parent.parent.iterdir()), [installed.parent])

    def test_download_retries_if_another_update_removes_empty_staging_root(self):
        payload = package()
        temporary = tempfile.TemporaryDirectory
        calls = []

        def racing_directory(*args, **kw):
            root = Path(kw["dir"])
            calls.append(root)
            if len(calls) == 1:
                root.rmdir()
            return temporary(*args, **kw)

        with (patch.object(wonder, "github_json", return_value=release(payload)),
              patch.object(wonder.urllib.request, "urlopen", return_value=Download(payload)),
              patch.object(tempfile, "TemporaryDirectory", side_effect=racing_directory),
              contextlib.redirect_stdout(io.StringIO()) as out):
            wonder.install_builder(str(self.tools), NEW)
        self.assertEqual(calls, [self.base / "WondershotBuilder-updates"] * 2)
        self.assertTrue(Path(out.getvalue().splitlines()[-1].removeprefix("@@builder-ready ")).is_file())

    def test_short_path_to_the_builder_is_not_a_redirected_staging_folder(self):
        if os.name != "nt":
            self.skipTest("8.3 short names are Windows paths")
        import ctypes
        buffer = ctypes.create_unicode_buffer(1024)
        short = Path(buffer.value) if ctypes.windll.kernel32.GetShortPathNameW(str(self.tools), buffer, 1024) else None
        if not short or str(short) == str(self.tools):
            self.skipTest("this volume has no 8.3 short names")
        payload = package()
        with (patch.object(wonder, "github_json", return_value=release(payload)),
              patch.object(wonder.urllib.request, "urlopen", return_value=Download(payload)),
              contextlib.redirect_stdout(io.StringIO()) as out):
            wonder.install_builder(str(short), NEW)
        self.assertTrue(Path(out.getvalue().splitlines()[-1].removeprefix("@@builder-ready ")).is_file())

    def test_linked_staging_folder_is_refused(self):
        elsewhere = self.base / "Elsewhere"
        elsewhere.mkdir()
        root = self.base / "WondershotBuilder-updates"
        if os.name == "nt":
            if subprocess.run(["cmd", "/c", "mklink", "/J", str(root), str(elsewhere)], capture_output=True).returncode:
                self.skipTest("could not make a junction")
        else:
            root.symlink_to(elsewhere, target_is_directory=True)
        payload = package()
        with (patch.object(wonder, "github_json", return_value=release(payload)),
              patch.object(wonder.urllib.request, "urlopen", return_value=Download(payload)),
              self.assertRaisesRegex(ValueError, "redirected")):
            wonder.install_builder(str(self.tools), NEW)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_checksum_failure_keeps_previous_builder(self):
        payload = package()
        damaged = bytes([payload[0] ^ 1]) + payload[1:]
        with (patch.object(wonder, "github_json", return_value=release(payload)),
              patch.object(wonder.urllib.request, "urlopen", return_value=Download(damaged)),
              self.assertRaisesRegex(ValueError, "SHA-256")):
            wonder.install_builder(str(self.tools), NEW)
        self.assertEqual((self.app / "WondershotBuilder.exe").read_bytes(), b"old Builder")
        self.assertEqual(list((self.base / "WondershotBuilder-updates").iterdir()), [])

    def test_archive_rejects_a_path_outside_staging(self):
        zip_path = self.base / "malformed.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr("Builder/../outside", b"fixture")
        with self.assertRaisesRegex(ValueError, "invalid file path"):
            wonder.extract_builder(zip_path, self.base / "staging")
        self.assertFalse((self.base / "outside").exists())

    def test_windows_reserved_names_are_rejected_on_older_python(self):
        import ntpath
        for name in ("CON.txt", "LPT\u00b2", "cache ", "invalid:name", "bad\x1f"):
            with self.subTest(name=name), patch.object(ntpath, "isreserved", new=None, create=True):
                self.assertTrue(wonder._reserved_builder_name(name))
        self.assertFalse(wonder._reserved_builder_name("console.txt"))


if __name__ == "__main__":
    unittest.main()
