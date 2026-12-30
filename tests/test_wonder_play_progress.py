"""--play --update's progress: what the build's lines mean, when cancelling is safe, that a failed or skipped update still
starts the installed game, and --profile. Synthetic: no game, no network. The Windows Builder's part needs DOTNET (a .NET 8 SDK):
it is built and run headless against a stand-in make_wonder.py."""
import argparse
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


app = load("linux_builder_play", "builder/linux/wondershot.py")
ui = load("wonder_update_ui", "builder/linux/wonder_update_ui.py")
OLD, NEW = "v0.1.1-alpha.52", "v0.1.1-alpha.53"
KID = "0123456789abcdef"


class ModelTests(unittest.TestCase):
    def test_stages_figures_and_the_install_boundary(self):
        model = ui.Model()
        self.assertIsNone(model.percent)
        model.feed("@@stage compile Compiling the game for your PC")
        model.feed("@@progress 0.5")
        model.feed("@@files 12 300")
        model.feed("@@eta 300")
        self.assertEqual((model.title, model.percent, model.installing), ("Compiling the game for your PC", 50, False))
        self.assertEqual(model.detail, "12 of 300 files · about 5 minutes left")
        model.feed("@@phase install")
        self.assertTrue(model.installing)
        model.feed("@@stage tools Getting the build tools")   # (the sources went in: the game's rebuild can be cancelled)
        self.assertFalse(model.installing)
        model.feed("@@stage assemble Putting your game folder together")
        self.assertTrue(model.installing)
        model.feed("@@phase restored")
        model.feed("@@error no space left")
        self.assertEqual((model.restored, model.error), (True, "no space left"))
        for bad in ("@@progress nan", "@@progress x", "@@files 1", "@@bytes a b", "@@eta"):
            model.feed(bad)

    def test_download_speed_and_time_left(self):
        now = [0.0]
        model = ui.Model(lambda: now[0])
        model.feed("@@bytes 0 100000000")
        now[0] = 10
        model.feed("@@bytes 50000000 100000000")
        self.assertEqual(model.percent, 50)
        self.assertEqual(model.detail, "50 of 100 MB · 5.0 MB/s · less than a minute left")
        model.download(7000000, 0)
        self.assertIsNone(model.percent)


class FlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "install"
        self.folder.mkdir()
        self.game = Path(temp.name) / "game.nup"
        self.game.write_bytes(b"synthetic")
        (self.folder / "wondershot_version.txt").write_text(f"version={OLD}\ngame={self.game}\nfiles=direct\n",
                                                            encoding="utf-8")
        self.args = argparse.Namespace(update=False, jobs=1, enable_linux_fsr4=False, accept_nvidia_license=False, work=None,
                                       ray_reconstruction=False, frame_generation=False)

    def flow(self, script):
        flow = ui.Flow(app, self.args, self.folder, NEW, True)
        with patch.object(app, "build_command", return_value=[sys.executable, "-c", script]), \
             patch("sys.stdout", new_callable=io.StringIO):
            flow.run()
        return flow

    def test_an_update_keeps_the_nvidia_choices(self):
        (self.folder / "wondershot_version.txt").write_text(
            f"version={OLD}\ngame={self.game}\nfiles=direct\ndlss=1\ndlssd=1\ndlssg=1\n", encoding="utf-8")
        self.flow("print('@@done x')")
        self.assertEqual((self.args.accept_nvidia_license, self.args.ray_reconstruction), (True, True))
        command = app.build_command(self.args, self.folder, self.game, "direct")
        self.assertIn("--accept-nvidia-license", command)
        self.assertIn("--ray-reconstruction", command)
        self.assertIn("--frame-generation", command)

    def test_ray_reconstruction_alone_is_never_a_build(self):
        argv = ["wondershot.py", "--ray-reconstruction-only", "--out", str(self.folder), "--accept-nvidia-license",
                "--ray-reconstruction"]
        with patch("sys.argv", argv), patch.object(app.subprocess, "call", return_value=0) as call:
            self.assertEqual(app.main(), 0)
        command = call.call_args.args[0]
        self.assertEqual(command[-5:], ["--ray-reconstruction-only", "--out", str(self.folder.resolve()),
                                        "--accept-nvidia-license", "--ray-reconstruction"])
        self.assertNotIn("--game", command)

    def test_rebuild_then_play(self):
        flow = self.flow("print('@@stage compile Compiling'); print('@@done x')")
        self.assertEqual((flow.outcome, flow.problem, flow.intact), ("play", "", True))

    def test_failure_before_the_install_keeps_the_game(self):
        flow = self.flow("import sys; print('@@stage lift Translating'); print('@@error bad dump'); sys.exit(1)")
        self.assertIn("bad dump", flow.problem)
        self.assertTrue(flow.intact)

    def test_failure_while_installing_is_intact_only_when_restored(self):
        script = "import sys; print('@@stage assemble A'); %sprint('@@error disk'); sys.exit(1)"
        self.assertFalse(self.flow(script % "").intact)
        self.assertTrue(self.flow(script % "print('@@phase restored'); ").intact)

    def test_cancel_stops_the_build_and_plays(self):
        flow = ui.Flow(app, self.args, self.folder, NEW, True)
        feed = flow.model.feed

        def press(line):
            feed(line)
            threading.Thread(target=flow.cancel).start()

        flow.model.feed = press
        with patch.object(app, "build_command", return_value=[
                sys.executable, "-u", "-c", "import time; print('@@stage compile C'); time.sleep(60)"]), \
             patch("sys.stdout", new_callable=io.StringIO):
            flow.run()
        self.assertEqual((flow.outcome, flow.problem), ("play", ""))
        self.assertIsNotNone(flow.process.poll())

    def test_no_cancel_while_installing(self):
        flow = ui.Flow(app, self.args, self.folder, NEW, True)
        flow.model.feed("@@phase install")
        self.assertFalse(flow.cancel())

    def test_builder_update_restarts_or_reports_and_continues(self):
        self.args.update = True
        found = (self.folder / "Renamed.AppImage", (NEW, "url", 1000, "0" * 64))
        with patch.object(app, "find_update", return_value=found), patch.object(app, "install"):
            flow = ui.Flow(app, self.args, self.folder, OLD, True)
            flow.run()
        self.assertEqual((flow.outcome, flow.image), ("restart", found[0]))
        with patch.object(app, "find_update", return_value=found), \
             patch.object(app, "install", side_effect=ValueError("failed verification")), \
             patch("sys.stderr", new_callable=io.StringIO):
            flow = ui.Flow(app, self.args, self.folder, OLD, True)
            flow.run()
        self.assertEqual(flow.outcome, "play")
        self.assertIn("failed verification", flow.problem)

    def test_a_skipped_download_changes_nothing(self):
        image = self.folder / "Renamed.AppImage"
        image.write_bytes(b"old image")
        before = image.read_bytes()
        self.args.update = True
        flow = ui.Flow(app, self.args, self.folder, OLD, True)

        def reply(*args, **kwargs):
            flow.cancelled = True
            return io.BytesIO(b"x" * 10)

        with patch.object(app, "find_update", return_value=(image, (NEW, "https://example.invalid", 10, "0" * 64))), \
             patch.object(app.urllib.request, "urlopen", side_effect=reply), patch("sys.stdout", new_callable=io.StringIO):
            flow.run()
        self.assertEqual((flow.outcome, image.read_bytes()), ("play", before))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [image.name, "wondershot_version.txt"])

    def main(self, argv, environment):
        calls = []
        fake = argparse.Namespace(available=lambda: True, run=lambda *a: calls.append("window") or 0)
        with patch.dict(os.environ, environment), patch.object(app.builder, "installed_version", return_value=NEW), \
             patch.object(app, "update_now"), patch.object(app, "rebuild_args", return_value=None), \
             patch.object(app, "play", side_effect=lambda folder: (_ for _ in ()).throw(SystemExit(0))), \
             patch("importlib.import_module", return_value=fake), patch.object(sys, "argv", ["app", *argv]):
            try:
                app.main()
            except SystemExit as stopped:
                if stopped.code:
                    raise
            return calls, os.environ.get("WONDERSHOT_PROFILE")

    def test_an_interrupted_install_is_restored_before_play(self):
        backup = self.folder / ".wondershot-game.rollback"
        with patch.object(app.builder, "recover_install") as restore:
            self.assertTrue(app.recover(self.folder))
            restore.assert_not_called()
            backup.mkdir()
            self.assertTrue(app.recover(self.folder))
            restore.assert_called_once_with(str(self.folder), app.builder.GAME_OUTPUTS, "game")

    def test_window_only_with_a_desktop_and_profile_is_passed_on(self):
        argv = ["--play", "--update", "--out", str(self.folder), "--profile", KID]
        desktop = {"DISPLAY": ":0", "WAYLAND_DISPLAY": "", "QT_QPA_PLATFORM": "", "RECOMPLAUNCHER": ""}
        self.assertEqual(self.main(argv, desktop), (["window"], KID))
        self.assertEqual(self.main(argv, dict(desktop, DISPLAY="")), ([], KID))
        self.assertEqual(self.main(argv, dict(desktop, RECOMPLAUNCHER="1"))[0], [])
        with patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            self.main(["--play", "--profile", "a b"], desktop)


FAKE = r'''
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps([args, os.environ.get("WONDERSHOT_PROFILE")]) + "\n")
if "--recover-install" in args:
    os.rmdir(os.path.join(args[args.index("--out") + 1], ".wondershot-game.rollback"))
elif "--check-update" in args:
    print("@@update current v1.0.0")
elif "--play" in args:
    print("playing")
    sys.exit(7)
else:
    out = args[args.index("--out") + 1]
    mode = os.environ.get("FAKE_BUILD", "")
    print("@@stage compile Compiling", flush=True)
    if mode:
        if mode == "install":
            print("@@phase install")
        print("@@error synthetic failure")
        sys.exit(1)
    with open(os.path.join(out, "wondershot_version.txt"), "r+") as f:
        text = f.read().replace("v1.0.0", "v1.0.1")
        f.seek(0)
        f.write(text)
    print("@@done", out)
'''


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("DOTNET"), "needs Windows and DOTNET (a .NET 8 SDK)")
class WindowsPlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        for name in ("art", "setup", "WondershotBuilder"):
            shutil.copytree(ROOT / "builder" / name, cls.base / "builder" / name, ignore=shutil.ignore_patterns("bin", "obj"))
        cls.app = cls.base / "app"
        subprocess.run([os.environ["DOTNET"], "build", cls.base / "builder/WondershotBuilder", "-o", cls.app,
                        "-p:NuGetAudit=false", "-nologo", "-v", "q"], check=True)
        (cls.app / "tools/nx2").mkdir(parents=True)
        (cls.app / "tools/nx2/make_wonder.py").write_text(FAKE, encoding="utf-8")
        (cls.app / "tools/version.txt").write_text("v1.0.1\n")

    def play(self, mode="", *extra, interrupted=False):
        game = Path(tempfile.mkdtemp(prefix="game ", dir=self.base))
        source = game / "dump.nup"
        source.write_bytes(b"synthetic")
        (game / "wonder.exe").write_bytes(b"")
        (game / "wondershot_version.txt").write_text(f"version=v1.0.0\ngame={source}\nfiles=direct\ndlss=1\n")
        if interrupted:
            (game / ".wondershot-game.rollback").mkdir()
        calls = game / "calls"
        env = dict(os.environ, FAKE_CALLS=str(calls), FAKE_BUILD=mode, WONDERSHOT_HEADLESS="1")
        env.pop("RECOMPLAUNCHER", None)
        result = subprocess.run([self.app / "WondershotBuilder.exe", "--cli", "--play", "--update", "--out", str(game), *extra],
                                env=env, capture_output=True, text=True, timeout=60)
        said = [json.loads(line) for line in calls.read_text().splitlines()] if calls.is_file() else []
        return result, said

    def test_update_rebuild_play_with_a_profile(self):
        result, said = self.play("", "--profile", KID)
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertEqual([args[0] for args, _ in said], ["--check-update", "--game", "--play"])
        self.assertIn("--accept-nvidia-license", said[1][0])
        self.assertEqual({profile for _, profile in said}, {KID})
        self.assertIn("@@stage compile Compiling", result.stdout)

    def test_an_interrupted_install_is_restored_first(self):
        result, said = self.play("", interrupted=True)
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertEqual(said[0][0][0], "--recover-install")

    def test_failed_rebuild_still_plays_the_installed_game(self):
        result, said = self.play("early")
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("synthetic failure", result.stderr)

    def test_failure_while_installing_does_not_start_the_game_unasked(self):
        result, said = self.play("install")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("--play", [args[0] for args, _ in said])

    def test_bad_profile(self):
        result, said = self.play("", "--profile", "a b")
        self.assertEqual((result.returncode, said), (1, []))


if __name__ == "__main__":
    unittest.main()
