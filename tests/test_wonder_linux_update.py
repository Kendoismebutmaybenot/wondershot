"""Offline checks for release selection, atomic installation and rebuild behavior."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

RUN_ALL_MODULES = ["zstandard"]  # the synthetic NUP fixtures used by the relink tests

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("linux_builder", ROOT / "builder/linux/wondershot.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
HEADER = b"\x7fELF\x02\x01\x01\x00AI\x02"
DATA = HEADER + b"new"
OLD = "v0.1.1-alpha.52"
NEW = "v0.1.1-alpha.53"


def release(tag=NEW, name=app.ASSET, data=DATA):
    url = f"https://github.com/{app.builder.REPO}/releases/download/{tag}/{name}"
    return dict(tag_name=tag, assets=[dict(name=name, state="uploaded", browser_download_url=url,
                                          size=len(data), digest="sha256:" + hashlib.sha256(data).hexdigest())])


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.image = self.folder / "My Builder.AppImage"
        self.image.write_bytes(HEADER + b"old")

    def test_platform_and_order(self):
        windows = release(name=f"WondershotBuilder-{NEW}.zip")
        linux = release()
        self.assertTrue(app.builder.builder_asset(windows))
        self.assertIsNone(app.builder.builder_asset(linux))
        self.assertIsNone(app.latest([windows, release(name="Wondershot-Linux.zip")], OLD))
        self.assertIsNone(app.latest([linux, release(OLD)], NEW))
        self.assertEqual(app.latest([release(), release("v0.1.1-alpha.100"), release("v0.1.1-alpha.99")], OLD)[0],
                         "v0.1.1-alpha.100")

    def test_image_patch_and_full_fallback(self):
        spec = importlib.util.spec_from_file_location("pack", ROOT / "scripts/linux/wonder_appimage.py")
        pack = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pack)
        common = HEADER + b"x" * 16000 + bytes.fromhex("379a")
        self.image.write_bytes(common + b"old")
        target = self.folder / "release.AppImage"
        data = common + b"new"
        target.write_bytes(data)
        pack.image_manifest(self.image, OLD, "tools")
        self.assertIsNone(pack.image_manifest(target, NEW, "changed", self.image))
        delta = pack.image_manifest(target, NEW, "tools", self.image)
        assets = release(data=data)
        assets["assets"].extend(release(name=delta.name, data=delta.read_bytes())["assets"])
        selected = app.latest([assets], OLD)
        self.assertEqual(len(selected), 5)
        for base, payload, calls in ((common + b"old", delta.read_bytes(), 1),
                                     (common + b"bad", delta.read_bytes(), 2),
                                     (common + b"old", b"corrupt", 2)):
            self.image.write_bytes(base)
            with patch.object(app.urllib.request, "urlopen", side_effect=[io.BytesIO(payload), io.BytesIO(data)]) as get:
                app.install(self.image, selected)
                self.assertEqual(get.call_count, calls)
                self.assertEqual(self.image.read_bytes(), data)

    def test_draft_foreign_or_no_digest(self):
        foreign, missing = release(), release()
        foreign["assets"][0]["browser_download_url"] = "https://example.org/" + app.ASSET
        del missing["assets"][0]["digest"]
        self.assertIsNone(app.latest([foreign, missing, dict(release(), draft=True)], OLD))

    def test_bad_download_keeps_old_file(self):
        for data in (DATA[:-1], DATA + b"!", HEADER + b"bad", b"not an image"):
            with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(data)):
                with self.assertRaises(ValueError):
                    app.install(self.image, app.latest([release(data=data if data == b"not an image" else DATA)], OLD))
            self.assertEqual(self.image.read_bytes(), HEADER + b"old")
            self.assertEqual(list(self.folder.iterdir()), [self.image])

    def test_success_removes_an_empty_legacy_staging_folder(self):
        staging = self.folder / "WondershotBuilder-updates"
        staging.mkdir()
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(DATA)):
            app.install(self.image, app.latest([release()], OLD))
        self.assertEqual(self.image.read_bytes(), DATA)
        self.assertEqual(list(self.folder.iterdir()), [self.image])

    def test_success_leaves_nonempty_staging_alone(self):
        staging = self.folder / "WondershotBuilder-updates"
        staging.mkdir()
        other = staging / "other download"
        other.write_bytes(b"keep")
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(DATA)):
            app.install(self.image, app.latest([release()], OLD))
        self.assertEqual(other.read_bytes(), b"keep")
        self.assertEqual(self.image.read_bytes(), DATA)
        self.assertEqual(set(self.folder.iterdir()), {self.image, staging})

    def test_invalid_update_does_not_remove_legacy_staging(self):
        staging = self.folder / "WondershotBuilder-updates"
        staging.mkdir()
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(DATA[:-1])):
            with self.assertRaisesRegex(ValueError, "verification"):
                app.install(self.image, app.latest([release()], OLD))
        self.assertEqual(self.image.read_bytes(), HEADER + b"old")
        self.assertEqual(set(self.folder.iterdir()), {self.image, staging})

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux symlink behavior")
    def test_success_does_not_follow_a_staging_symlink(self):
        actual = self.folder / "unrelated"
        actual.mkdir()
        staging = self.folder / "WondershotBuilder-updates"
        staging.symlink_to(actual, target_is_directory=True)
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(DATA)):
            app.install(self.image, app.latest([release()], OLD))
        self.assertTrue(staging.is_symlink() and actual.is_dir())
        self.assertEqual(self.image.read_bytes(), DATA)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux orphans and uid checks")
    def test_success_prunes_old_linux_downloads_but_not_recent_or_unknown_files(self):
        def download(suffix, stale=True, extra=False):
            stage = self.folder / (".wondershot-" + suffix)
            stage.mkdir()
            file = stage / app.ASSET
            file.write_bytes(DATA)
            if extra:
                (stage / "notes.txt").write_text("keep")
            if stale:
                os.utime(file, (1, 1))
                os.utime(stage, (1, 1))
            return stage

        old = download("oldcopy_")
        recent = download("newcopy_", stale=False)
        with_notes = download("keepnote", extra=True)
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(DATA)):
            app.install(self.image, app.latest([release()], OLD))
        self.assertFalse(old.exists())
        self.assertTrue(recent.is_dir() and (with_notes / "notes.txt").is_file())
        self.assertEqual(self.image.read_bytes(), DATA)

    def test_replace_and_restart_once(self):
        env = {"APPIMAGE": str(self.image), "APPDIR": "old"}
        with patch.dict(os.environ, env), patch.object(os, "getuid", return_value=self.image.stat().st_uid, create=True), \
             patch.object(app.urllib.request, "urlopen", side_effect=[io.BytesIO(json.dumps([release()]).encode()),
                                                                    io.BytesIO(DATA)]) as fetch, \
             patch.object(os, "execve") as restart, patch.object(sys, "argv", ["app", "--update", "--play"]):
            app.update_now(OLD)
            self.assertEqual(self.image.read_bytes(), DATA)
            path, args, new_env = restart.call_args.args
            self.assertEqual((path, args), (self.image, [str(self.image), "--play"]))
            self.assertNotIn("APPDIR", new_env)
            self.assertEqual(fetch.call_count, 2)

    def test_only_an_explicit_update_downloads(self):
        listing = io.BytesIO(json.dumps([release()]).encode())
        with patch.dict(os.environ, {"APPIMAGE": str(self.image), "DISPLAY": "", "WAYLAND_DISPLAY": "", "QT_QPA_PLATFORM": ""}), \
             patch.object(os, "getuid", return_value=self.image.stat().st_uid, create=True), \
             patch.object(app.urllib.request, "urlopen", return_value=listing) as fetch:
            self.assertEqual(app.find_update(OLD), (self.image, app.latest([release()], OLD)))
            self.assertEqual(self.image.read_bytes(), HEADER + b"old")
            fetch.reset_mock()
            with patch.object(app.builder, "installed_version", return_value=OLD), \
                 patch.object(app, "play", side_effect=SystemExit(0)), \
                 patch.object(sys, "argv", ["app", "--play", "--out", str(self.folder)]), self.assertRaises(SystemExit):
                app.main()
            fetch.assert_not_called()

    def test_progress_and_cancel(self):
        data = HEADER + bytes(3 << 20)
        update = app.latest([release(data=data)], OLD)
        seen = []
        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(data)):
            app.install(self.image, update, seen.append)
        self.assertEqual((seen, seen[-1]), (sorted(set(seen)), 100))
        self.image.write_bytes(HEADER + b"old")

        def cancel(percent):
            raise KeyboardInterrupt

        with patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(data)), self.assertRaises(KeyboardInterrupt):
            app.install(self.image, update, cancel)
        self.assertEqual(self.image.read_bytes(), HEADER + b"old")
        self.assertEqual(list(self.folder.iterdir()), [self.image])

    def test_offline_and_opt_out(self):
        with patch.dict(os.environ, {"APPIMAGE": str(self.image)}), \
             patch.object(os, "getuid", return_value=self.image.stat().st_uid, create=True), \
             patch.object(app.urllib.request, "urlopen", side_effect=OSError("offline")) as fetch:
            self.assertIsNone(app.find_update(OLD))
            self.assertEqual(self.image.read_bytes(), HEADER + b"old")
            with patch.object(app.builder, "installed_version", return_value=NEW), \
                 patch.object(sys, "argv", ["app", "--no-update", "--play"]), \
                 patch.object(app, "play", side_effect=SystemExit(0)), self.assertRaises(SystemExit):
                app.main()
            fetch.assert_called_once()

    def test_a_direct_install_rebuilds_from_its_own_nup_after_a_move(self):
        output = self.folder / "Moved build"
        (output / "dump").mkdir(parents=True)
        (output / "dump/game.nup").write_bytes(b"NUP")
        (output / "wondershot_version.txt").write_text(f"version={OLD}\ngame=dump/game.nup\nfiles=direct\n", encoding="utf-8")
        self.assertEqual(app.rebuild_args(output, NEW), (output / "dump/game.nup", "direct"))
        with patch.object(app.builder, "installed_version", return_value=NEW),              patch.object(sys, "argv", ["app", "--play", "--out", str(output)]),              patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}),              patch.object(app.subprocess, "call", return_value=0) as build, patch.object(app, "play") as play:
            app.main()
            cmd = build.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--game")+1], str((output / "dump/game.nup").resolve()))
            self.assertEqual(cmd[cmd.index("--game-files")+1], "direct")
            play.assert_called_once_with(output.resolve())
        (output / "dump/game.nup").unlink()
        self.assertIsNone(app.rebuild_args(output, NEW))

    def test_a_direct_install_that_lost_its_nup_finds_the_one_inside_it_before_a_rebuild(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_wonder_nup_index as made
        original = self.folder / "roms" / "game.nup"
        original.parent.mkdir()
        made.standard(original)
        output = self.folder / "Lost nup"
        output.mkdir()
        source = app.builder.DirectSource(str(original), str(output))
        source.write(str(output))
        source.nup.f.close()
        (output / "wondershot_version.txt").write_text(f"version={OLD}\ngame={source.stored_path(str(output))}\nfiles=direct\n", encoding="utf-8")
        (output / "my games").mkdir()
        original.replace(output / "my games" / "game.nup")
        with patch.object(app.builder, "installed_version", return_value=NEW):
            self.assertEqual(app.rebuild_args(output, NEW), (output / "my games" / "game.nup", "direct"))
        self.assertIn("game=my games/game.nup\n", (output / "wondershot_version.txt").read_text(encoding="utf-8"))

    def test_relink_from_the_command_line(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_wonder_nup_index as made
        original = self.folder / "cli roms" / "game.nup"
        original.parent.mkdir()
        made.standard(original)
        output = self.folder / "Cli build"
        output.mkdir()
        source = app.builder.DirectSource(str(original), str(output))
        source.write(str(output))
        source.nup.f.close()
        (output / "wondershot_version.txt").write_text(f"version={OLD}\ngame={source.stored_path(str(output))}\nfiles=direct\n", encoding="utf-8")
        moved = original.replace(self.folder / "cli roms" / "moved.nup")
        other = self.folder / "other.nup"
        made.standard(other, seed=5)
        with patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            def run(*args):
                with patch.object(sys, "argv", ["app", "--out", str(output), *args]):
                    return app.main()
            self.assertEqual(run("--check-relink", "--game", str(moved)), 0)
            self.assertEqual(run("--check-relink", "--game", str(other)), 1)   # (another version: Rebuild)
            self.assertEqual(run("--relink"), 1)   # (not inside the folder)
            self.assertEqual(run("--relink", "--game", str(other)), 1)
            self.assertEqual(Path((output / "wondershot_version.txt").read_text(encoding="utf-8").split("game=")[1].splitlines()[0]),
                             self.folder / "cli roms" / "game.nup")   # (nothing changed yet)
            self.assertEqual(run("--relink", "--game", str(moved)), 0)
        self.assertIn(f"game={moved}\n", (output / "wondershot_version.txt").read_text(encoding="utf-8"))

    def test_only_a_direct_build_takes_a_nup_inside_its_folder(self):
        output = self.folder / "Build"
        output.mkdir()
        (output / "game.nup").write_bytes(b"NUP")
        argv = ["app", "--game", str(output / "game.nup"), "--out", str(output)]
        with patch.object(app.builder, "installed_version", return_value=NEW),              patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}),              patch.object(app.subprocess, "call", return_value=0) as build:
            for mode in ("link", "copy"):
                with patch.object(sys, "argv", argv + ["--game-files", mode]), self.assertRaises(SystemExit):
                    app.main()
            build.assert_not_called()
            with patch.object(sys, "argv", argv + ["--game-files", "direct"]):
                self.assertEqual(app.main(), 0)
            build.assert_called_once()

    def test_rebuild_before_play(self):
        dump = self.folder / "Game = folder"
        dump.mkdir()
        output = self.folder / "Build"
        output.mkdir()
        stamp = output / "wondershot_version.txt"
        stamp.write_text(f"version={OLD}\ngame={dump}\nfiles=copy\nfsr4=1\n", encoding="utf-8")
        self.assertIsNone(app.rebuild_args(output, OLD))
        with patch.object(app.builder, "installed_version", return_value=NEW), patch.object(app, "update_now") as update, \
             patch.object(sys, "argv", ["app", "--play", "--out", str(output)]), \
             patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}), \
             patch.object(app.subprocess, "call", return_value=0) as build, patch.object(app, "play") as play:
            app.main()
            cmd = build.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--game")+1], str(dump.resolve()))
            self.assertEqual(cmd[cmd.index("--game-files")+1], "copy")
            self.assertIn("--enable-linux-fsr4", cmd)
            play.assert_called_once_with(output.resolve())
            update.assert_not_called()
        dump.rmdir()
        self.assertIsNone(app.rebuild_args(output, NEW))


if __name__ == "__main__":
    unittest.main()
