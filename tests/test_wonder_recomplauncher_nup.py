"""Easy Setup with synthetic archives. Run python -I -B tests/run_all.py wonder_recomplauncher."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_wonder_nup_index as fixture
from test_wonder_recomplauncher import LauncherFixture, wonder

RUN_ALL_MODULES = ["zstandard"]


class ArchiveTests(LauncherFixture):
    def setUp(self):
        super().setUp()
        self.game = self.game.with_suffix(".nup")
        fixture.standard(self.game)
        self.out = self.marker.parent
        # Keep real executable extraction, build dispatch, index writing and version stamps.
        run = wonder.run

        def run_tool(cmd, **kwargs):
            if any(str(arg).endswith("nup.py") for arg in cmd):
                return run(cmd, **kwargs)

        for name in ("ensure_tools", "make_hdr", "make_wide_ui"):
            self.enterContext(patch.object(wonder, name))
        self.enterContext(patch.object(wonder, "run", side_effect=run_tool))
        self.enterContext(patch.object(wonder, "provision_dlss", return_value="sdk"))
        self.enterContext(patch.object(wonder, "assemble", side_effect=self.assemble))
        self.shaders = self.enterContext(patch.object(wonder, "make_shaders"))

    def assemble(self, out, work, tools, dlc, romfs, exefs, files, layered, direct, sdk):
        self.assertEqual(files, "direct")
        self.assertEqual(Path(exefs, "main").read_bytes(), fixture.module())
        self.out.mkdir(parents=True, exist_ok=True)
        direct.write(out)
        binaries = ("wonder", "wonder_vk.so", "libSDL2-2.0.so.0") if wonder.LINUX else (wonder.EXE, wonder.VK)
        for name in (*binaries, "image.bin"):
            (self.out / name).touch()

    def check_files(self):
        for name in (fixture.nup.ROMFS_INDEX, fixture.nup.DLC_INDEX):
            index = self.out / name
            stored, size, toc = fixture.nup.read_index_head(index)
            self.assertEqual(Path(fixture.nup.index_nup_file(str(index), stored)), self.game)
            self.assertTrue(fixture.nup.nup_matches(str(self.game), size, toc))
        self.assertEqual([p for p in self.data.rglob("*")
                          if p.name.lower() in ("romfs", "dlc") or p.suffix.lower() == ".nup"], [])

    def play(self):
        args = [a.replace("{data}", str(self.data)) for a in self.manifest["start"]["args"][1:]]
        with patch.object(sys, "argv", ["make_wonder.py", *args]), patch.object(os, "chdir"), \
                patch.object(os, "execve", side_effect=SystemExit(0)) as execute, \
                patch.object(wonder.subprocess, "call", return_value=0) as call:
            if wonder.LINUX:
                with self.assertRaises(SystemExit) as result:
                    wonder.main()
                self.assertEqual(result.exception.code, 0)
            else:
                self.assertEqual(wonder.main(), 0)
            launch = execute if wonder.LINUX else call
            self.assertEqual(launch.call_count, 1)

    def test_setup_play_update_and_relink(self):
        self.prepare("v1", with_input=True)
        self.check_files()
        self.play()
        self.prepare("v2")
        self.prepare("v2", with_input=True, dlss=True)
        self.assertEqual(self.shaders.call_count, 3)
        self.check_files()
        moved = self.game.rename(self.game.with_name("Moved ü.nup"))
        with self.assertRaises(SystemExit):
            self.prepare("v2", dlss=True)
        self.assertIn("wrong-input game", self.stdout.getvalue())
        fixture.standard(self.game, seed=42)
        with self.assertRaises(SystemExit):
            self.prepare("v3", with_input=True)
        self.game = moved
        self.prepare("v2", with_input=True, dlss=True)
        self.assertEqual(self.shaders.call_count, 3)
        self.check_files()
        self.play()
        self.prepare("v3")
        self.check_files()
        self.assertEqual(self.shaders.call_count, 4)

    def test_manifest_requires_original(self):
        self.assertFalse(self.manifest["prepare"]["keeps_copy"])


if __name__ == "__main__":
    unittest.main()
