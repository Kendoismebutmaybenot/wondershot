"""Builder opt-in and offline SDK cache checks, without game or NVIDIA files."""
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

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


class FrameGenerationFiles(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root, self.out = root, root / "game"
        self.out.mkdir()
        cache = str(root / "cache")
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=cache, XDG_CACHE_HOME=cache))
        self.stamp = self.out / "wondershot_version.txt"
        self.stamp.write_bytes(b"version=v1\nfiles=copy\ndlss=1\nfsr4=1\nxess=1\n")

    def lines(self):
        return self.stamp.read_text().splitlines()

    def fake(self, sdk, data):
        """sdk's table with each file's SHA-256 that of data[path]"""
        return [(p, hashlib.sha256(data[p]).hexdigest(), rel) for p, _, rel in sdk.files]

    def test_tables_are_pinned(self):
        self.assertEqual(fetch.STREAMLINE.commit, "v2.14.16")
        self.assertEqual(fetch.STREAMLINE_SHA256, "32041e51db0cab709a271b72a352281b690c2abbd669a827809401a5dd23956b")
        names = {name for _, name in fetch.STREAMLINE.runtime_files()}
        self.assertGreaterEqual(names, {"sl.interposer.dll", "sl.common.dll", "sl.dlss_g.dll", "sl.reflex.dll", "sl.pcl.dll",
                                        "NvLowLatencyVk.dll", "nvngx_dlssg.dll", "LICENSE-NVIDIA-STREAMLINE.txt",
                                        "LICENSE-NVIDIA-REFLEX.txt", "LICENSE-NVIDIA-DLSS-G.txt"})
        for _, digest, rel in fetch.STREAMLINE.files + fetch.FSR_FG.files:
            self.assertRegex(digest, r"^[0-9a-f]{64}$", rel)
        # (Streamline's copy of DLSS Frame Generation is the one the DLSS repository pins)
        dlssg = next(d for _, d, rel in fetch.STREAMLINE.files if rel == "bin/nvngx_dlssg.dll")
        self.assertEqual(dlssg, fetch.DLSS.platforms["windows"]["framegen"][1])
        self.assertIn(fetch.FSR_COMMIT, fetch.FSR_FG.base)
        # (the renderer loads these names from the game folder)
        source = (ROOT / "gpu/vk/vk_streamline.cpp").read_text(encoding="utf-8")
        for name in names:
            if name.endswith(".dll"):
                self.assertIn(name, source)
        self.assertIn(fetch.FSR_FG.files[0][2], (ROOT / "gpu/vk/vk_ffx_fg.cpp").read_text(encoding="utf-8"))

    def archive(self):
        data = {member: member.encode() for member, _, _ in fetch.STREAMLINE.files}
        whole = io.BytesIO()
        with zipfile.ZipFile(whole, "w") as z:
            for member, content in data.items():
                z.writestr(member, content)
        return data, whole.getvalue()

    def server(self, content, ranges):
        asked = []

        class Answer(io.BytesIO):
            status, headers = 200, {"Content-Length": str(len(content))}

            def geturl(self):
                return "https://example.invalid/streamline.zip"

        def opener(request, timeout=None):
            span = request.get_header("Range")
            asked.append((request.get_method(), span))
            if request.get_method() == "HEAD":
                return Answer()
            answer = Answer(content)
            if span and ranges:
                start, end = (int(v) for v in span.split("=")[1].split("-"))
                answer = Answer(content[start:end + 1])
                answer.status = 206
            return answer
        return opener, asked

    def test_only_the_members_are_fetched_where_the_server_sends_parts(self):
        data, content = self.archive()
        opener, asked = self.server(content, ranges=True)
        with patch.object(fetch.STREAMLINE, "files", self.fake(fetch.STREAMLINE, data)):
            fetch.STREAMLINE.fetch(str(self.root / "sl"), opener=opener, say=lambda _: None)
            self.assertTrue(fetch.STREAMLINE.complete(str(self.root / "sl")))
            self.assertTrue(all(span for method, span in asked if method == "GET"))
            count = len(asked)
            fetch.STREAMLINE.fetch(str(self.root / "sl"), opener=opener, say=lambda _: None)   # (there already)
            self.assertEqual(len(asked), count)

    def test_else_the_whole_archive_checked_and_removed(self):
        data, content = self.archive()
        opener, _ = self.server(content, ranges=False)
        with patch.object(fetch.STREAMLINE, "files", self.fake(fetch.STREAMLINE, data)), \
                patch.object(fetch, "STREAMLINE_SHA256", hashlib.sha256(content).hexdigest()), \
                patch.object(fetch, "STREAMLINE_SIZE", len(content)):
            fetch.STREAMLINE.fetch(str(self.root / "sl"), opener=opener, say=lambda _: None)
            self.assertTrue(fetch.STREAMLINE.complete(str(self.root / "sl")))
            self.assertFalse((self.root / "sl/streamline-sdk.zip").exists())

    def test_an_altered_archive_is_not_used(self):
        data, content = self.archive()
        opener, _ = self.server(content, ranges=False)
        with patch.object(fetch.STREAMLINE, "files", self.fake(fetch.STREAMLINE, data)), \
                patch.object(fetch, "STREAMLINE_SIZE", len(content)):
            with self.assertRaises(ValueError):
                fetch.STREAMLINE.fetch(str(self.root / "sl"), opener=opener, say=lambda _: None)
        self.assertEqual([p for p in (self.root / "sl").rglob("*") if p.is_file()], [])

    def test_a_failed_download_changes_nothing(self):
        before = self.stamp.read_bytes()
        with patch.object(wonder, "LINUX", False), patch.object(fetch.STREAMLINE, "fetch", side_effect=OSError("offline")), \
                patch.object(fetch.FSR_FG, "fetch", side_effect=OSError("offline")):
            self.assertEqual(wonder.provision_frame_generation(str(ROOT)), "")
            self.assertEqual(wonder.provision_fsr_frame_generation(str(ROOT)), "")
            self.assertFalse(wonder.set_option(str(ROOT), str(self.out), "fsrfg=1", True))
        self.assertEqual(self.stamp.read_bytes(), before)
        self.assertFalse((self.out / "ngx").exists())

    def test_placed_and_removed_with_the_stamp_after_its_owner(self):
        data, _ = self.archive()
        amd = {p: p.encode() for p, _, _ in fetch.FSR_FG.files}

        def download(folder, opener=None, say=print, sdk=None, content=None):
            for member, _, rel in sdk.files:
                Path(folder, rel).parent.mkdir(parents=True, exist_ok=True)
                Path(folder, rel).write_bytes(content[member])
        with patch.object(wonder, "LINUX", False), \
                patch.object(fetch.STREAMLINE, "files", self.fake(fetch.STREAMLINE, data)), \
                patch.object(fetch.FSR_FG, "files", self.fake(fetch.FSR_FG, amd)), \
                patch.object(fetch.STREAMLINE, "fetch",
                             side_effect=lambda f, **k: download(f, sdk=fetch.STREAMLINE, content=data)), \
                patch.object(fetch.FSR_FG, "fetch", side_effect=lambda f, **k: download(f, sdk=fetch.FSR_FG, content=amd)):
            self.assertTrue(wonder.set_option(str(ROOT), str(self.out), "dlssg=1", True))
            self.assertTrue(wonder.set_option(str(ROOT), str(self.out), "fsrfg=1", True))
            self.assertEqual(self.lines(), ["version=v1", "files=copy", "dlss=1", "dlssg=1", "fsr4=1", "fsrfg=1", "xess=1"])
            self.assertTrue(wonder.frame_generation_installed(str(ROOT), str(self.out)))
            self.assertTrue(wonder.fsr_frame_generation_installed(str(ROOT), str(self.out)))
            self.assertFalse((self.out / "ngx/streamline/include").exists())
            (self.out / "ngx/streamline/sl.common.dll").write_text("altered")
            self.assertFalse(wonder.frame_generation_installed(str(ROOT), str(self.out)))
            (self.out / "ngx/streamline/players.ini").write_text("mine")
            self.assertTrue(wonder.set_option(str(ROOT), str(self.out), "dlssg=1", False))
            self.assertTrue(wonder.set_option(str(ROOT), str(self.out), "fsrfg=1", False))
        self.assertEqual(self.lines(), ["version=v1", "files=copy", "dlss=1", "fsr4=1", "xess=1"])
        self.assertEqual([p.name for p in (self.out / "ngx/streamline").iterdir()], ["players.ini"])
        self.assertFalse((self.out / "ngx/fsr").exists())

    def test_linux_takes_the_dlss_repository_runtime(self):
        with patch.object(wonder, "LINUX", True), patch.object(fetch.DLSS, "download", side_effect=fake_download) as download:
            cache = wonder.provision_frame_generation(str(ROOT))
            self.assertEqual({rel for _, _, rel in download.call_args.args[0]},
                             {"LICENSE.txt", "runtime/" + wonder.dlssg_name()})
            wonder.place_frame_generation(str(ROOT), str(self.out), cache)
            self.assertTrue((self.out / "ngx" / wonder.dlssg_name()).is_file())
            wonder.place_frame_generation(str(ROOT), str(self.out), "")   # (not downloaded: left as it is)
            self.assertTrue((self.out / "ngx" / wonder.dlssg_name()).is_file())
            wonder.place_frame_generation(str(ROOT), str(self.out), None)
            self.assertFalse((self.out / "ngx" / wonder.dlssg_name()).exists())

    def test_nothing_is_fetched_unless_chosen(self):
        with patch.object(wonder, "ensure_tools"), patch.object(wonder, "provision_dlss", return_value="sdk"), \
                patch.object(wonder, "provision_frame_generation") as dlssg, \
                patch.object(wonder, "provision_fsr_frame_generation") as amd, \
                patch.object(wonder, "progress", side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                wonder.build("game", "out", "work", "tools", 1, dlss=True)
            dlssg.assert_not_called()
            amd.assert_not_called()

    def test_command_line_needs_each_licence(self):
        def main(*args):
            with patch("sys.argv", ["make_wonder.py", "--prepare", "--out", str(self.out), "--tools", str(ROOT), *args]), \
                    patch.object(wonder, "LINUX", False), patch.object(wonder, "prepare") as prepare, \
                    patch.object(wonder, "recover_install"), patch("sys.stdout"):
                wonder.main()
            return (prepare.call_args.kwargs["frame_generation"], prepare.call_args.kwargs["fsr_frame_generation"])
        self.assertEqual(main("--frame-generation", "--fsr-frame-generation"), (False, False))
        self.assertEqual(main("--accept-nvidia-license", "--frame-generation"), (True, False))
        self.assertEqual(main("--accept-amd-license", "--fsr-frame-generation"), (False, True))


if __name__ == "__main__":
    unittest.main()
