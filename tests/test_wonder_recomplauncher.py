"""Game-free coverage of RecompLauncher setup, retries and updates."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_wonder", ROOT / "nx2/make_wonder.py")
wonder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wonder)
sdk_spec = importlib.util.spec_from_file_location("fetch", ROOT / "scripts/fetch.py")
fetch = importlib.util.module_from_spec(sdk_spec)
sdk_spec.loader.exec_module(fetch)


class LauncherFixture(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = root / "My Game"
        self.data = root / "Launcher Data"
        self.tools = root / "tools"
        self.tools.mkdir()
        self.manifest = json.loads((ROOT / "recomplauncher.json").read_text(encoding="utf-8"))
        self.marker = Path(self.manifest["prepare"]["done"][0].replace("{data}", str(self.data)))
        for location in ("exefs/main", "romfs/base", "dlc/romfs/addon"):
            file = self.game / location
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(location)
        self.stdout = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def prepare(self, version, with_input=False, dlss=False, fsr4=False):
        (self.tools / "version.txt").write_text(version)
        args = [a.replace("{input:game}", str(self.game)).replace("{data}", str(self.data))
                for a in self.manifest["prepare"]["args"][1:]
                if with_input or "{input:game}" not in a]
        for option in self.manifest["prepare"]["options"]:
            if {"dlss": dlss, "fsr4": fsr4}.get(option["id"]):
                args.extend(option["args"])
        with patch("sys.argv", ["make_wonder.py", *args, "--tools", str(self.tools)]):
            return wonder.main()

    def fake_build(self, game, out, work, tools, jobs, *, files, dlss, fsr4=False, private_copy=False):
        self.assertEqual(files, "copy")
        self.assertTrue(private_copy)
        self.assertEqual(Path(game, "exefs/main").read_text(), "exefs/main")
        self.assertEqual(Path(game, "dlc/romfs/addon").read_text(), "dlc/romfs/addon")
        self.assertFalse(self.marker.exists())
        out = Path(out)
        (out / "romfs").mkdir(parents=True, exist_ok=True)
        (out / "wondershot_version.txt").write_text(
            "files=copy\n" + ("dlss=1\n" if dlss else "") + ("fsr4=1\n" if fsr4 else ""))
        binaries = ("wonder", "wonder_vk.so", "libSDL2-2.0.so.0") if wonder.LINUX else (wonder.EXE, wonder.VK)
        for name in (*binaries, "image.bin"):
            (out / name).touch()


class LauncherSetupTests(LauncherFixture):
    def test_license_is_only_on_the_optional_rtx_checkbox(self):
        setup = self.manifest["prepare"]
        option = next(opt for opt in setup["options"] if opt["id"] == "dlss")
        self.assertEqual(option["gpu"], "nvidia")
        self.assertEqual(set(option["os"]), {"windows", "linux"})
        self.assertFalse(option["default"])
        self.assertFalse(option.get("required"))
        self.assertIn("github.com/NVIDIA/DLSS/", option["license"]["url"])
        self.assertEqual(option["args"], ["--accept-nvidia-license"])
        for action in (setup, self.manifest["start"]):
            self.assertNotIn("--accept-nvidia-license", action["args"])

    def test_fsr4_license_only_on_optional_windows_checkbox(self):
        setup = self.manifest["prepare"]
        option, = (opt for opt in setup["options"] if opt["id"] == "fsr4")
        self.assertEqual(option["os"], ["windows"])
        self.assertIs(option["default"], False)
        self.assertFalse(option.get("required"))
        self.assertEqual(option["license"]["url"], fetch.FSR.license_url)
        self.assertEqual(option["args"], [fetch.FSR.flag])
        for other in [setup, self.manifest["start"], *(opt for opt in setup["options"] if opt is not option)]:
            self.assertNotIn(fetch.FSR.flag, other["args"])
        self.assertFalse(any(opt["id"] == "fsr3" for opt in setup["options"]))  # Built in, no AMD download.

    def test_linux_fsr4_is_optional_and_does_not_accept_the_windows_licence(self):
        option, = (o for o in self.manifest["prepare"]["options"] if o["id"] == "fsr4_linux")
        self.assertEqual(option["os"], ["linux"])
        self.assertIs(option["default"], False)
        self.assertEqual(option["args"], ["--enable-linux-fsr4"])
        self.assertNotIn("license", option)
        with patch.object(wonder, "LINUX", True), patch.object(wonder, "build", side_effect=self.fake_build) as build:
            self.prepare("v1.0.0", with_input=True)
            args = ["make_wonder.py", "--prepare", "--out", str(self.data / "Wondershot"),
                    "--work", str(self.data / "cache/build"), "--tools", str(self.tools), *option["args"]]
            with patch("sys.argv", args):
                self.assertEqual(wonder.main(), 0)
            self.prepare("v1.0.0")  # Deselecting it recompiles without the bridge.
            self.assertEqual([c.kwargs["fsr4"] for c in build.call_args_list], [False, True, False])

    def test_windows_dlss_and_fsr4_toggles_are_independent_at_the_same_version(self):
        with patch.object(wonder, "LINUX", False), patch.object(wonder, "fsr4_installed", return_value=True), \
                patch.object(wonder, "build", side_effect=self.fake_build) as build:
            cases = [(False, False), (False, True), (True, True), (True, False), (False, False)]
            for i, (dlss, fsr4) in enumerate(cases):
                self.assertEqual(self.prepare("v1.0", with_input=i == 0, dlss=dlss, fsr4=fsr4), 0)
                self.assertEqual(self.prepare("v1.0", dlss=dlss, fsr4=fsr4), 0)
            self.assertEqual([(c.kwargs["dlss"], c.kwargs.get("fsr4", False)) for c in build.call_args_list], cases)

    def test_opt_in_updates_and_same_version_changes_with_cached_game(self):
        with patch.object(wonder, "build", side_effect=self.fake_build) as build:
            self.prepare("v1.0.0", with_input=True, dlss=True)
            self.game.rename(self.game.with_name("Removed Game"))
            self.prepare("v1.0.1", dlss=True)
            self.prepare("v1.0.1", dlss=True)
            self.prepare("v1.0.1", dlss=False)
            self.prepare("v1.0.1", dlss=True)
        self.assertEqual([call.kwargs["dlss"] for call in build.call_args_list], [True, True, False, True])

    def test_upgrade_from_plain_build_to_dlss(self):
        with patch.object(wonder, "build", side_effect=self.fake_build) as build:
            self.prepare("v0.1.1-alpha.92", with_input=True)
            self.prepare("v0.1.1-alpha.93", dlss=True)
        self.assertEqual([call.kwargs["dlss"] for call in build.call_args_list], [False, True])

    def test_update_reuses_dump_and_same_version_skips_the_build(self):
        with patch.object(wonder, "build", side_effect=self.fake_build) as build:
            self.assertEqual(self.prepare("v1.0.0", with_input=True), 0)
            self.game.rename(self.game.with_name("Removed Game"))
            self.assertEqual(self.prepare("v1.0.0"), 0)
            self.assertIn("progress 1 Already built", self.stdout.getvalue())
            self.assertEqual(self.prepare("v1.0.1"), 0)
        self.assertEqual(self.marker.read_text().strip(), "v1.0.1")
        self.assertEqual(build.call_count, 2)

    def test_failed_update_clears_completion_marker_and_can_retry(self):
        with patch.object(wonder, "build", side_effect=self.fake_build):
            self.prepare("v1.0.0", with_input=True)
        with patch.object(wonder, "build", side_effect=OSError("build stopped")):
            with self.assertRaisesRegex(OSError, "build stopped"):
                self.prepare("v1.0.1")
        self.assertFalse(self.marker.exists())
        with patch.object(wonder, "build", side_effect=self.fake_build):
            self.assertEqual(self.prepare("v1.0.1"), 0)


if __name__ == "__main__":
    unittest.main()
