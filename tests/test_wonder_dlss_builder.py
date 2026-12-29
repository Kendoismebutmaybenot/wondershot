"""Builder opt-in and offline SDK cache checks, without game or NVIDIA files."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_wonder", ROOT / "nx2/make_wonder.py")
wonder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wonder)
sys.path.insert(0, str(ROOT / "scripts"))
import fetch


class BuilderDlss(unittest.TestCase):
    def test_plain_build_never_fetches_sdk(self):
        with patch.object(wonder, "ensure_tools"), patch.object(wonder, "provision_dlss") as sdk, \
                patch.object(wonder, "progress", side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                wonder.build("game", "out", "work", "tools", 1)
            sdk.assert_not_called()

    def test_opt_in_requests_only_super_resolution(self):
        for linux, platform in ((False, "windows"), (True, "linux")):
            with tempfile.TemporaryDirectory() as cache, patch.dict(os.environ, LOCALAPPDATA=cache, XDG_CACHE_HOME=cache), \
                    patch.object(wonder, "LINUX", linux), patch.object(fetch.DLSS, "download") as download:
                folder = wonder.provision_dlss(str(ROOT))
                self.assertTrue(Path(folder).is_relative_to(cache))
                files, destination = download.call_args.args
                self.assertEqual(destination, folder)
                names = {path for _, _, path in files}
                self.assertIn("LICENSE.txt", names)
                self.assertIn("include/nvsdk_ngx_vk.h", names)
                self.assertEqual({name for name in names if name.startswith("runtime/")},
                                 {"runtime/" + fetch.DLSS.runtime_name(platform)})

    def test_ray_reconstruction_table_is_pinned_and_opt_in(self):
        self.assertEqual(fetch.DLSS.commit, "9981c6350dc58c0ce21f024fd65e31e851c31689")
        for platform, path, digest in (
                ("windows", "lib/Windows_x86_64/rel/nvngx_dlssd.dll",
                 "b49435ae346f227feafe7bbe937d88277ea0ee7323975ec06488f377fdb46cee"),
                ("linux", "lib/Linux_x86_64/rel/libnvidia-ngx-dlssd.so.310.9.16",
                 "a5d59de18841f15779039dda567a15dd723ba737915f489271fdb5f109fbfb96")):
            self.assertEqual(fetch.DLSS.platforms[platform]["dlssd"], (path, digest))
            self.assertEqual(len(digest), 64)
            # (never part of a plain SDK fetch)
            self.assertNotIn(path, [p for p, _, _ in fetch.DLSS.files(platform)])


def fake_download(table, folder, opener=None, say=print):
    for _, _, rel in table:
        Path(folder, rel).parent.mkdir(parents=True, exist_ok=True)
        Path(folder, rel).write_text(rel)


class RayReconstruction(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = root / "game"
        self.out.mkdir()
        cache = str(root / "cache")
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=cache, XDG_CACHE_HOME=cache))
        self.stamp = self.out / "wondershot_version.txt"
        self.stamp.write_bytes(b"version=v1\nfiles=copy\ndlss=1\nxess=1\n")
        self.runtime = self.out / "ngx" / wonder.ray_reconstruction_name()

    def test_added_and_removed_without_building(self):
        with patch.object(fetch.DLSS, "download", side_effect=fake_download) as download, \
                patch.object(wonder, "run") as run:
            self.assertTrue(wonder.set_ray_reconstruction(str(ROOT), str(self.out), True))
            self.assertTrue(wonder.set_ray_reconstruction(str(ROOT), str(self.out), True))
            run.assert_not_called()
        self.assertEqual({rel for _, _, rel in download.call_args.args[0]},
                         {"LICENSE.txt", "runtime/" + wonder.ray_reconstruction_name()})
        self.assertTrue(self.runtime.is_file())
        self.assertTrue((self.out / "ngx/LICENSE.txt").is_file())
        self.assertEqual(self.stamp.read_bytes(), b"version=v1\nfiles=copy\ndlss=1\ndlssd=1\nxess=1\n")
        self.assertTrue(wonder.set_ray_reconstruction(str(ROOT), str(self.out), False))
        self.assertFalse(self.runtime.exists())
        self.assertEqual(self.stamp.read_bytes(), b"version=v1\nfiles=copy\ndlss=1\nxess=1\n")

    def test_a_failed_download_changes_nothing_and_breaks_nothing(self):
        before = self.stamp.read_bytes()
        with patch.object(fetch.DLSS, "download", side_effect=OSError("offline")):
            self.assertEqual(wonder.provision_ray_reconstruction(str(ROOT)), "")
            self.assertFalse(wonder.set_ray_reconstruction(str(ROOT), str(self.out), True))
        self.assertEqual(self.stamp.read_bytes(), before)
        self.assertFalse(self.runtime.exists())

    def test_a_build_keeps_a_file_it_could_not_refresh_and_removes_one_not_chosen(self):
        self.runtime.parent.mkdir()
        self.runtime.write_text("old")
        wonder.place_ray_reconstruction(str(self.out), "")
        self.assertEqual(self.runtime.read_text(), "old")
        wonder.place_ray_reconstruction(str(self.out), None)
        self.assertFalse(self.runtime.exists())

    def test_the_stamp_names_it_only_when_installed(self):
        for installed in (False, True):
            with patch.object(wonder, "installed_version", return_value="v1"), \
                    patch.dict(sys.modules, wonder_title_version=type(sys)("wonder_title_version")):
                sys.modules["wonder_title_version"].generate = lambda out, release: 0
                wonder.write_stamp(str(self.out), str(ROOT), "copy", False, None, "sdk", ray_reconstruction=installed)
            self.assertEqual("dlssd=1" in self.stamp.read_text().splitlines(), installed)

    def test_command_line_needs_a_dlss_build_and_the_licence(self):
        for name in (wonder.EXE, wonder.VK, "wonder", "wonder_vk.so", "libSDL2-2.0.so.0", "image.bin"):
            (self.out / name).touch()
        (self.out / "romfs").mkdir()
        def main(*args):
            with patch("sys.argv", ["make_wonder.py", "--ray-reconstruction-only", "--out", str(self.out),
                                    "--tools", str(ROOT), *args]), \
                    patch.object(wonder, "set_ray_reconstruction", return_value=True) as change, \
                    patch.object(wonder, "recover_install"), patch("sys.stdout"):
                return wonder.main(), change.call_args.args[2]
        self.assertEqual(main("--accept-nvidia-license", "--ray-reconstruction"), (0, True))
        self.assertEqual(main("--ray-reconstruction"), (0, False))   # (without the licence nothing is added)
        self.stamp.write_text("version=v1\n")
        with self.assertRaises(SystemExit):
            main("--accept-nvidia-license", "--ray-reconstruction")


if __name__ == "__main__":
    unittest.main()
