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
        self.shaders = self.enterContext(patch.object(wonder, "make_shaders"))
        # Stand in for compiler output so the real assembly step handles both modes.
        for name in ("build/" + wonder.EXE, "build/" + wonder.VK, "build/libSDL2-2.0.so.0", "image/image.bin"):
            binary = self.data / "cache/build/sa" / name
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.touch()

    def check_files(self):
        for name in (fixture.nup.ROMFS_INDEX, fixture.nup.DLC_INDEX):
            index = self.out / name
            stored, size, toc = fixture.nup.read_index_head(index)
            self.assertEqual(Path(fixture.nup.index_nup_file(str(index), stored)), self.game)
            self.assertTrue(fixture.nup.nup_matches(str(self.game), size, toc))
        self.assertEqual([p for p in self.data.rglob("*")
                          if p.name.lower() in ("romfs", "dlc") or p.suffix.lower() == ".nup"], [])

    def play(self, missing=False):
        args = [a.replace("{data}", str(self.data)) for a in self.manifest["start"]["args"][1:]]
        with patch.object(sys, "argv", ["make_wonder.py", *args]), patch.object(os, "chdir"), \
                patch.object(os, "execve", side_effect=SystemExit(0)) as execute, \
                patch.object(wonder.subprocess, "call", return_value=0) as call:
            if missing:
                with self.assertRaises(SystemExit) as result:
                    wonder.main()
                self.assertIn("Easy Setup", self.manifest["exit_codes"][str(result.exception.code)])
                execute.assert_not_called()
                call.assert_not_called()
                return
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
        save = self.out / "user/save/profile"
        save.parent.mkdir()
        settings = self.out / "wonder_options.ini"
        for path in (save, settings):
            path.write_bytes(b"fixture")
        self.play()
        self.prepare("v2")
        self.prepare("v2", with_input=True, dlss=True)
        self.assertEqual(self.shaders.call_count, 3)
        self.check_files()
        moved = self.game.rename(self.game.with_name("Moved ü.nup"))
        self.play(missing=True)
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
        for path in (save, settings):
            self.assertEqual(path.read_bytes(), b"fixture")

    def test_folder_and_legacy_cached_update(self):
        self.game = self.game.with_suffix("")
        (self.game / "exefs/main").write_bytes(fixture.module())
        heap = self.game / "romfs" / fixture.HEAP
        heap.parent.mkdir(parents=True)
        heap.touch()
        self.prepare("v1", with_input=True)
        work = self.data / "cache/build"
        self.assertTrue(os.path.samefile(self.out / "romfs/base", work / "launcher-source/romfs/base"))
        self.assertTrue(os.path.samefile(self.out / "dlc/addon", work / "launcher-source/dlc/romfs/addon"))
        self.assertFalse(os.path.samefile(self.out / "romfs/base", self.game / "romfs/base"))
        self.play()
        self.game.rename(self.game.with_name("Removed"))
        self.prepare("v2")
        work = self.data / "cache/build"
        legacy = "dump-" + "a" * 24
        (work / "launcher-source").rename(work / legacy)
        (work / "launcher-dump.txt").write_text(legacy)
        self.prepare("v3")
        self.assertFalse((self.out / fixture.nup.ROMFS_INDEX).exists())
        self.assertEqual((self.out / "romfs/base").read_text(), "romfs/base")
        self.assertEqual((self.out / "dlc/addon").read_text(), "dlc/romfs/addon")
        self.play()

    def test_standalone_extracted_nup_copy_shares_private_cache(self):
        import shutil
        work = self.out / "build-workspace"
        shutil.copytree(self.data / "cache/build/sa", work / "sa")
        wonder.build(str(self.game), str(self.out), str(work), str(self.tools), 1, files="copy")
        dump, = work.glob("dump-*")
        self.assertTrue(os.path.samefile(self.out / "romfs" / fixture.HEAP, dump / "romfs" / fixture.HEAP))
        # The original archive is unaffected and both paths remain readable.
        self.assertTrue(self.game.is_file())
        self.assertEqual((self.out / "romfs" / fixture.HEAP).read_bytes(),
                         (dump / "romfs" / fixture.HEAP).read_bytes())

    def test_standalone_shared_workspace_keeps_independent_copies(self):
        work = self.data / "cache/build"
        wonder.build(str(self.game), str(self.out), str(work), str(self.tools), 1, files="copy")
        dump, = work.glob("dump-*")
        self.assertFalse(os.path.samefile(self.out / "romfs" / fixture.HEAP, dump / "romfs" / fixture.HEAP))
        self.assertEqual((self.out / "romfs" / fixture.HEAP).read_bytes(),
                         (dump / "romfs" / fixture.HEAP).read_bytes())

    def test_selected_extracted_source_junction_works_independently(self):
        self.game = self.game.with_suffix("")
        (self.game / "exefs/main").write_bytes(fixture.module())
        heap = self.game / "romfs" / fixture.HEAP
        heap.parent.mkdir(parents=True)
        heap.touch()
        selected = self.game.with_name("Selected Source")
        self.assertTrue(wonder.junction(str(selected), str(self.game)))
        wonder.build(str(selected), str(self.out), str(self.data / "cache/build"), str(self.tools), 1, files="copy")
        self.assertFalse(os.path.samefile(self.out / "romfs/base", self.game / "romfs/base"))
        self.assertEqual((self.out / "romfs/base").read_bytes(), (self.game / "romfs/base").read_bytes())

    def test_redirected_external_workspace_falls_back_to_independent_copy(self):
        actual = self.data / "cache/build"
        selected = self.data / "redirected-work"
        self.assertTrue(wonder.junction(str(selected), str(actual)))
        wonder.build(str(self.game), str(self.out), str(selected), str(self.tools), 1, files="copy")
        dump, = actual.glob("dump-*")
        self.assertFalse(os.path.samefile(self.out / "romfs" / fixture.HEAP, dump / "romfs" / fixture.HEAP))

    def test_manifest_requires_original(self):
        self.assertFalse(self.manifest["prepare"]["keeps_copy"])


if __name__ == "__main__":
    unittest.main()
