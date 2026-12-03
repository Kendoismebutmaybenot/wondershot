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

    def test_replace_and_restart_once(self):
        env = {"APPIMAGE": str(self.image), "APPDIR": "old", "WONDERSHOT_UPDATED_TO": ""}
        with patch.dict(os.environ, env), patch.object(os, "getuid", return_value=self.image.stat().st_uid, create=True), \
             patch.object(app.urllib.request, "urlopen", side_effect=[io.BytesIO(json.dumps([release()]).encode()),
                                                                    io.BytesIO(DATA)]) as fetch, \
             patch.object(os, "execve") as restart, patch.object(sys, "argv", ["app", "--play"]):
            app.auto_update(OLD)
            self.assertEqual(self.image.read_bytes(), DATA)
            path, args, new_env = restart.call_args.args
            self.assertEqual((path, args), (self.image, [str(self.image), "--play"]))
            self.assertNotIn("APPDIR", new_env)
            with patch.dict(os.environ, {"WONDERSHOT_UPDATED_TO": new_env["WONDERSHOT_UPDATED_TO"]}):
                app.auto_update(NEW)
            self.assertEqual(fetch.call_count, 2)

    def test_offline_and_opt_out(self):
        with patch.dict(os.environ, {"APPIMAGE": str(self.image)}), \
             patch.object(os, "getuid", return_value=self.image.stat().st_uid, create=True), \
             patch.object(app.urllib.request, "urlopen", side_effect=OSError("offline")) as fetch:
            app.auto_update(OLD)
            self.assertEqual(self.image.read_bytes(), HEADER + b"old")
            with patch.object(app.builder, "installed_version", return_value=NEW), \
                 patch.object(sys, "argv", ["app", "--no-update", "--play"]), \
                 patch.object(app, "play", side_effect=SystemExit(0)), self.assertRaises(SystemExit):
                app.main()
            fetch.assert_called_once()

    def test_rebuild_before_play(self):
        dump = self.folder / "Game = folder"
        dump.mkdir()
        output = self.folder / "Build"
        output.mkdir()
        stamp = output / "wondershot_version.txt"
        stamp.write_text(f"version={OLD}\ngame={dump}\nfiles=copy\n", encoding="utf-8")
        self.assertIsNone(app.rebuild_args(output, OLD))
        with patch.object(app.builder, "installed_version", return_value=NEW), patch.object(app, "auto_update"), \
             patch.object(sys, "argv", ["app", "--play", "--out", str(output)]), \
             patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}), \
             patch.object(app.subprocess, "call", return_value=0) as build, patch.object(app, "play") as play:
            app.main()
            cmd = build.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--game")+1], str(dump.resolve()))
            self.assertEqual(cmd[cmd.index("--game-files")+1], "copy")
            play.assert_called_once_with(output.resolve())
        dump.rmdir()
        self.assertIsNone(app.rebuild_args(output, NEW))


if __name__ == "__main__":
    unittest.main()
