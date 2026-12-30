"""Game-free coverage of RecompLauncher setup, retries and updates."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import tarfile
import zipfile
from types import SimpleNamespace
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
        # Use the canonical spelling of the real fixture root. A runner can put TEMP under
        # a junction/8.3 alias; production correctly refuses private hard links through aliases.
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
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

    def prepare(self, version, with_input=False, dlss=False, fsr4=False, xess=False, dlssd=False, dlssg=False, fsrfg=False):
        (self.tools / "version.txt").write_text(version)
        args = [a.replace("{input:game}", str(self.game)).replace("{data}", str(self.data))
                for a in self.manifest["prepare"]["args"][1:]
                if with_input or "{input:game}" not in a]
        for option in self.manifest["prepare"]["options"]:
            if {"dlss": dlss, "fsr4": fsr4, "xess": xess, "dlssd": dlssd, "dlssg": dlssg, "fsrfg": fsrfg}.get(option["id"]):
                args.extend(option["args"])
        with patch("sys.argv", ["make_wonder.py", *args, "--tools", str(self.tools)]):
            return wonder.main()

    def fake_build(self, game, out, work, tools, jobs, *, files, dlss, fsr4=False, xess=False, private_copy=False,
                   ray_reconstruction=False, frame_generation=False, fsr_frame_generation=False):
        self.assertEqual(files, "copy")
        self.assertTrue(private_copy)
        self.assertEqual(Path(game, "exefs/main").read_text(), "exefs/main")
        self.assertEqual(Path(game, "dlc/romfs/addon").read_text(), "dlc/romfs/addon")
        self.assertFalse(self.marker.exists())
        out = Path(out)
        (out / "romfs").mkdir(parents=True, exist_ok=True)
        (out / "wondershot_version.txt").write_text(
            "files=copy\n" + ("dlss=1\n" if dlss else "") + ("fsr4=1\n" if fsr4 else "") + ("xess=1\n" if xess else ""))
        binaries = ("wonder", "wonder_vk.so", "libSDL2-2.0.so.0") if wonder.LINUX else (wonder.EXE, wonder.VK)
        for name in (*binaries, "image.bin"):
            (out / name).touch()


class ShippedManifestTests(unittest.TestCase):
    """The root manifest is what the Windows Builder and Linux AppImage package."""

    def setUp(self):
        self.manifest = json.loads((ROOT / "recomplauncher.json").read_text(encoding="utf-8"))

    def test_profile_appended_to_manifest_start(self):
        # RecompLauncher appends the player's launch options after the manifest args.
        with tempfile.TemporaryDirectory() as folder:
            args = [a.replace("{data}", folder) for a in self.manifest["start"]["args"][1:]]
            for profile in ("default", "0123456789abcdef", "../default", "", "unregistered name"):
                with self.subTest(profile=profile), patch.object(wonder, "LINUX", False), \
                        patch.object(wonder, "playable", return_value=True), \
                        patch("sys.argv", ["make_wonder.py", *args, "--profile", profile]), \
                        patch.object(wonder.subprocess, "call", return_value=0) as play:
                    if profile in ("default", "0123456789abcdef"):
                        self.assertEqual(wonder.main(), 0)
                        self.assertEqual(play.call_args.kwargs["env"]["WONDERSHOT_PROFILE"], profile)
                    else:
                        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                            wonder.main()
                        play.assert_not_called()

    def test_settings_write_wondershot_ini_choices_and_defaults(self):
        manifest = self.manifest
        self.assertEqual(manifest["repo"], "Kendoismebutmaybenot/wondershot")
        out = "{data}/Wondershot"
        config, = [cfg for cfg in manifest["config"] if cfg["id"] == "main"]
        self.assertEqual(config["format"], "ini")
        self.assertEqual(config["file"][0]["path"], out + "/wonder_options.ini")

        # These are the values the game reads, not frame rates in Hz or UI row numbers.
        settings = {
            "vsync": ("0", ("Auto", "On", "Off")),
            "frame_rate_cap": ("0", ("60 FPS", "90 FPS", "120 FPS", "144 FPS",
                                     "165 FPS", "240 FPS", "Uncapped")),
            "wonder_fog": ("1", ("Off", "On")),
            "wonder_bloom": ("1", ("Off", "On")),
        }
        for key, (default, labels) in settings.items():
            with self.subTest(key=key):
                row, = [r for r in manifest["settings"] if r["id"] == key]
                self.assertEqual(row["defaults"], {key: default})
                self.assertCountEqual([(choice["label"], choice["set"]) for choice in row["choices"]],
                                      [(label, {key: str(index)}) for index, label in enumerate(labels)])

    def test_mods_action_and_game_owned_discord(self):
        manifest = self.manifest
        self.assertIs(manifest["handles_discord_presence"], True)
        action, = [a for a in manifest["actions"] if a["id"] == "mods"]
        folders = manifest["folders"]
        self.assertEqual(folders[action["open"]][0]["path"], folders["game"][0]["path"] + "/mods")

    def test_runtime_requirements(self):
        system = self.manifest["system"]
        self.assertEqual(system["linux"]["glibc"], "2.35")
        self.assertIn("Vulkan 1.3", system["minimum"]["gpu"])

    def test_builders_package_the_root_manifest(self):
        # Exercise the real archive writers without fetching or bundling either toolchain.
        def load_script(path):
            spec = importlib.util.spec_from_file_location(path.stem, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        windows = load_script(ROOT / "scripts/wonder_builder_package.py")
        linux = load_script(ROOT / "scripts/linux/wonder_appimage.py")
        manifest = (ROOT / "recomplauncher.json").read_bytes()

        class ToolchainStage(Exception):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            publish, folder = root / "publish", root / "WondershotBuilder"
            publish.mkdir()
            # Stop at the external toolchain step, after staging the Builder itself.
            with patch.object(windows, "SOURCES", ()), patch.object(windows, "FILES", ()), \
                    patch.object(windows.tools, "load", side_effect=ToolchainStage):
                with self.assertRaises(ToolchainStage):
                    windows.package(SimpleNamespace(out=folder, publish=publish))
            archive = root / "windows.zip"
            windows.make_zip(str(folder), str(archive))
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.read(folder.name + "/recomplauncher.json"), manifest)

            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w") as tar, \
                    patch.object(linux, "verify", side_effect=ToolchainStage):
                with self.assertRaises(ToolchainStage):
                    linux.pack(tar, root, "test")
            buffer.seek(0)
            with tarfile.open(fileobj=buffer) as tar:
                self.assertEqual(tar.extractfile("recomplauncher.json").read(), manifest)

    def test_play_hands_off_to_the_game_on_both_platforms(self):
        # Run the real CLI parser and playable() check with placeholders. Intercept only
        # process handoff so this works without game data or either platform's executable.
        start = self.manifest["start"]
        self.assertEqual(start["opens"], "game")
        self.assertEqual(start["args"][0], "--cli")
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve()
            folder = self.manifest["folders"]["game"][0]["path"].replace("{data}", str(data))
            out = Path(folder)
            (out / "romfs").mkdir(parents=True)
            for name in ("image.bin", "wonder.exe", "wonder_vk.dll", "wonder", "wonder_vk.so", "libSDL2-2.0.so.0"):
                (out / name).touch()
            args = [arg.replace("{data}", str(data)) for arg in start["args"][1:]]
            for linux in (False, True):
                exe = str(out / ("wonder" if linux else "wonder.exe"))
                with self.subTest(linux=linux), patch.object(wonder, "LINUX", linux), \
                        patch.object(wonder, "EXE", "wonder.exe"), patch.object(wonder, "VK", "wonder_vk.dll"), \
                        patch("sys.argv", ["make_wonder.py", *args]), patch.object(wonder.os, "chdir") as chdir, \
                        patch.object(wonder.os, "execve", side_effect=SystemExit(0)) as execve, \
                        patch.object(wonder.subprocess, "call", return_value=0) as call:
                    if linux:
                        with self.assertRaises(SystemExit):
                            wonder.main()
                        chdir.assert_called_once_with(str(out))
                        self.assertEqual(execve.call_args.args[:2], (exe, [exe]))
                        self.assertEqual(execve.call_args.args[2]["RECOMPLAUNCHER"], "1")
                        call.assert_not_called()
                    else:
                        self.assertEqual(wonder.main(), 0)
                        self.assertEqual(call.call_args.args, ([exe],))
                        self.assertEqual(call.call_args.kwargs["cwd"], str(out))
                        self.assertEqual(call.call_args.kwargs["env"]["RECOMPLAUNCHER"], "1")
                        execve.assert_not_called()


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

    def test_ray_reconstruction_brings_dlss_and_toggles_without_a_build(self):
        option, = (o for o in self.manifest["prepare"]["options"] if o["id"] == "dlssd")
        self.assertEqual((option["gpu"], option["default"]), ("nvidia", False))
        self.assertEqual(option["args"], ["--accept-nvidia-license", "--ray-reconstruction"])
        self.assertEqual(option["license"]["url"], fetch.DLSS.license_url)
        ids = [o["id"] for o in self.manifest["prepare"]["options"]]
        self.assertEqual(ids.index("dlssd"), ids.index("dlss") + 1)
        def change(tools, out, want):
            stamp = Path(out, "wondershot_version.txt")
            lines = [l for l in stamp.read_text().splitlines() if l != "dlssd=1"]
            stamp.write_text("\n".join(lines + ["dlssd=1"] * want) + "\n")
            if want:
                Path(out, "ngx").mkdir(exist_ok=True)
                Path(out, "ngx", wonder.ray_reconstruction_name()).touch()
        with patch.object(wonder, "build", side_effect=self.fake_build) as build, \
                patch.object(wonder, "set_ray_reconstruction", side_effect=change) as runtime:
            self.prepare("v1.0", with_input=True, dlss=True)
            self.prepare("v1.0", dlss=True, dlssd=True)
            self.prepare("v1.0", dlss=True, dlssd=True)   # Installed already: nothing to do.
            self.prepare("v1.0", dlss=True)
            self.assertEqual(build.call_count, 1)
            self.assertEqual([c.args[2] for c in runtime.call_args_list], [True, False])

    def test_frame_generation_options_bring_what_they_need(self):
        options = {o["id"]: o for o in self.manifest["prepare"]["options"]}
        self.assertEqual(options["dlssg"]["args"], ["--accept-nvidia-license", "--frame-generation"])
        self.assertEqual((options["dlssg"]["gpu"], options["dlssg"]["default"]), ("nvidia", False))
        self.assertEqual(options["dlssg"]["license"]["url"], fetch.STREAMLINE.license_url)
        self.assertEqual(options["fsrfg"]["args"], ["--accept-amd-license", "--fsr-frame-generation"])
        self.assertEqual((options["fsrfg"]["os"], options["fsrfg"]["default"]), (["windows"], False))
        self.assertEqual(options["fsrfg"]["license"]["url"], fetch.FSR_FG.license_url)

    def test_fsr4_license_only_on_optional_windows_checkbox(self):
        setup = self.manifest["prepare"]
        option, = (opt for opt in setup["options"] if opt["id"] == "fsr4")
        self.assertEqual(option["os"], ["windows"])
        self.assertIs(option["default"], False)
        self.assertFalse(option.get("required"))
        self.assertEqual(option["license"]["url"], fetch.FSR.license_url)
        self.assertEqual(option["args"], [fetch.FSR.flag])
        for other in [setup, self.manifest["start"], *(opt for opt in setup["options"] if opt is not option)]:
            self.assertEqual(fetch.FSR.flag in other.get("args", []), other.get("id") == "fsrfg")
        self.assertFalse(any(opt["id"] == "fsr3" for opt in setup["options"]))  # Built in, no AMD download.

    def test_windows_xess_checkout_and_cached_setup(self):
        setup = self.manifest["prepare"]
        opt, = (o for o in setup["options"] if o["id"] == "xess")
        self.assertEqual(opt["os"], ["windows"])
        self.assertIs(opt["default"], False)
        self.assertNotIn("gpu", opt)  # Cross-vendor: the runtime probes the user's GPU.
        self.assertEqual(opt["license"]["url"], fetch.XESS.license_url)
        self.assertEqual(opt["args"], [fetch.XESS.flag])
        for other in [setup, self.manifest["start"], *(o for o in setup["options"] if o is not opt)]:
            self.assertNotIn(fetch.XESS.flag, other["args"])
        with patch.object(wonder, "LINUX", False), patch.object(wonder, "xess_sdk") as sdk, \
                patch.object(wonder, "build", side_effect=self.fake_build) as build:
            sdk.return_value.complete.return_value = True
            self.prepare("v1.0", with_input=True)
            self.prepare("v1.0", xess=True)
            self.prepare("v1.0", xess=True)  # Verified bundle: no rebuild.
            sdk.return_value.complete.return_value = False
            self.prepare("v1.0", xess=True)  # Runtime or a notice missing.
            self.prepare("v1.0", dlss=True)
            self.assertEqual([(c.kwargs["dlss"], c.kwargs["xess"]) for c in build.call_args_list],
                             [(False, False), (False, True), (False, True), (True, False)])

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
