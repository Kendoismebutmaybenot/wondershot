"""Exercise the optional Wondershot HDR build on Windows-style install paths."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile


SPEC = importlib.util.spec_from_file_location("make_wonder", Path(__file__).resolve().parents[1] / "nx2" / "make_wonder.py")
wonder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wonder)


class HdrSetupTests(unittest.TestCase):
    def test_spirv_cross_stages_only_the_files_needed_for_the_cli(self):
        windows = patch.object(wonder, "LINUX", False)
        self.enterContext(windows)
        tools = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tools"
        cache = tools / "shader-tools"
        cache.mkdir(parents=True)
        (cache / "glslang.exe").touch()
        sources = {name + ".cpp" for name in wonder.SPIRV_CROSS_SOURCES}
        required = sources | {"spirv_cross.hpp", "LICENSE"}

        def download(urls, checksum, size, target, progress):
            with zipfile.ZipFile(target, "w") as archive:
                for name in required:
                    archive.writestr("SPIRV-Cross-vulkan-sdk-tag/" + name, name)
                archive.writestr("SPIRV-Cross-vulkan-sdk-tag/reference/opt/shaders-msl/" + "x" * 170 + ".comp", "fixture")

        def compile_cli(args, *, cwd, **kwargs):
            staging = Path(cwd)
            self.assertTrue(staging.name.startswith("sc-"))
            self.assertEqual({p.name for p in staging.iterdir()}, required)
            self.assertEqual(set(args[6:]), sources)
            (staging / "spirv-cross.exe").write_bytes(b"compiled CLI")
            return subprocess.CompletedProcess(args, 0)

        with (patch.object(wonder, "download", side_effect=download),
              patch.object(wonder.subprocess, "run", side_effect=compile_cli),
              contextlib.redirect_stdout(io.StringIO())):
            wonder.ensure_shader_tools(str(tools))

        self.assertEqual((cache / "spirv-cross.exe").read_bytes(), b"compiled CLI")
        self.assertEqual((cache / "SPIRV-Cross-LICENSE.txt").read_text(), "LICENSE")
        self.assertFalse(list(cache.glob("sc-*")))

    def test_linux_capture_failure_keeps_cache_and_removes_partial_dump(self):
        game = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (game / "cache").mkdir()
        saved = game / "cache/original"
        saved.write_bytes(b"keep")
        partial = game / (wonder.HDR_PROGRAMS[0] + ".frag.spv")

        def start(command, *, env, cwd, **kwargs):
            self.assertEqual(command, [str(game / "wonder")])
            self.assertEqual(env["RX_VK_NO_PROGRAM_CACHE"], "1")
            self.assertTrue(saved.exists())
            partial.write_bytes(b"partial")
            raise OSError("no display")

        with (patch.object(wonder, "LINUX", True),
              patch.object(wonder, "ensure_shader_tools", return_value="shader-tools"),
              patch.object(wonder.subprocess, "Popen", side_effect=start),
              contextlib.redirect_stdout(io.StringIO()) as output):
            wonder.make_hdr(str(game), "tools")
        self.assertIn("@@warn", output.getvalue())
        self.assertEqual(saved.read_bytes(), b"keep")
        self.assertFalse(partial.exists())

    def test_windows_hdr_retry_uses_fresh_translation_without_replacing_either_cache(self):
        # Both folders held shader files in #93. Exercise the same HDR stage Build calls, through --hdr-only.
        game = Path(self.enterContext(tempfile.TemporaryDirectory())) / "My Game + HDR"
        game.mkdir()
        (game / "wonder.exe").touch()
        active, backup = game / "cache", game / "cache.hdr-aside"
        for folder in (active, backup):
            folder.mkdir()
            (folder / "wondershot_programs.bin").write_bytes(folder.name.encode())

        def check_caches():
            for folder in (active, backup):
                self.assertEqual((folder / "wondershot_programs.bin").read_bytes(), folder.name.encode())

        tries = []
        def start(cmd, *, env, cwd, **kwargs):
            self.assertEqual(cmd, [str(game / "wonder.exe")])
            self.assertEqual(cwd, str(game))
            check_caches()
            self.assertEqual(env["RX_VK_NO_PROGRAM_CACHE"], "1")
            self.assertEqual(env["RX_VK_PCACHE_LOAD"], "0")
            self.assertEqual(env["RX_VK_PRECOMPILE"], "0")
            tries.append(1)
            keys = env["RX_VK_DUMP_FRAG"].split(",")
            for key in keys[:1] if len(tries) == 1 else keys:
                (game / (key + ".frag.spv")).write_bytes(b"new capture")
            return Mock(returncode=1, poll=lambda: 1)  # partial first capture, then a complete one

        def edit(args, **kwargs):
            stage = Path(args[args.index("--game") + 1]) / "shader_overrides/hdr"
            stage.mkdir(parents=True)
            for key in wonder.HDR_PROGRAMS:
                name = key + ".frag.spv"
                self.assertEqual((game / name).read_bytes(), b"new capture")
                (stage / name).write_bytes(b"edited")
            return subprocess.CompletedProcess(args, 0)

        with (patch.object(wonder, "LINUX", False), patch.object(wonder, "EXE", "wonder.exe"),
              patch.object(wonder, "prepare_title", None),
              patch.object(sys, "argv", ["make_wonder.py", "--hdr-only", "--out", str(game), "--tools", str(game / "tools")]),
              patch.dict(os.environ, {"RX_VK_NO_PROGRAM_CACHE": "0", "RX_VK_PCACHE_LOAD": "1"}),
              patch.object(wonder, "ensure_shader_tools", return_value="shader-tools"),
              patch.object(wonder.subprocess, "Popen", side_effect=start),
              patch.object(wonder.subprocess, "run", side_effect=edit) as convert,
              patch.object(wonder.time, "sleep")):
            for expect_success in (False, True, True):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(wonder.main(), 0)
                self.assertEqual("@@warn" not in output.getvalue(), expect_success)
                self.assertEqual("HDR shaders made" in output.getvalue(), expect_success)
                check_caches()
                self.assertFalse(list(game.glob("*.frag.spv")))
                self.assertEqual(os.environ["RX_VK_NO_PROGRAM_CACHE"], "0")
                self.assertEqual(os.environ["RX_VK_PCACHE_LOAD"], "1")
            self.assertEqual(convert.call_count, 2)
        for key in wonder.HDR_PROGRAMS:
            self.assertEqual((game / "shader_overrides/hdr" / (key + ".frag.spv")).read_bytes(), b"edited")

    def test_legacy_aside_restored_only_into_missing_or_empty_cache(self):
        for empty_created_by_assemble in (False, True):
            with self.subTest(empty_created_by_assemble=empty_created_by_assemble), tempfile.TemporaryDirectory() as tmp:
                cache, aside = Path(tmp) / "cache", Path(tmp) / "cache.hdr-aside"
                aside.mkdir()
                (aside / "wondershot_programs.bin").write_bytes(b"saved")
                if empty_created_by_assemble:
                    cache.mkdir()
                with contextlib.redirect_stdout(io.StringIO()):
                    wonder.recover_legacy_hdr_cache(tmp)
                    wonder.recover_legacy_hdr_cache(tmp)
                self.assertEqual((cache / "wondershot_programs.bin").read_bytes(), b"saved")
                self.assertFalse(aside.exists())

    def test_legacy_recovery_refuses_redirected_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "game"
            external = Path(tmp) / "other"
            game.mkdir()
            external.mkdir()
            aside = game / "cache.hdr-aside"
            try:
                aside.symlink_to(external, target_is_directory=True)
            except OSError as err:
                self.skipTest("directory symlinks not available: " + str(err))
            with contextlib.redirect_stdout(io.StringIO()):
                wonder.recover_legacy_hdr_cache(str(game))
                self.assertTrue(aside.is_symlink())
                self.assertFalse((game / "cache").exists())
                aside.unlink()
                aside.mkdir()
                (game / "cache").symlink_to(external, target_is_directory=True)
                wonder.recover_legacy_hdr_cache(str(game))
                self.assertTrue((game / "cache").is_symlink())
                self.assertTrue(aside.is_dir())

    def test_windows_capture_stops_when_taskkill_times_out(self):
        game = Path(self.enterContext(tempfile.TemporaryDirectory()))
        dumps = {key: str(game / (key + ".frag.spv")) for key in wonder.HDR_PROGRAMS}
        capture = Mock(pid=1234)
        capture.poll.return_value = None

        def start(*args, **kwargs):
            for path in dumps.values():
                Path(path).touch()
            return capture

        def taskkill(command, *, timeout, **kwargs):
            self.assertEqual(command, ["taskkill", "/T", "/F", "/PID", "1234"])
            self.assertGreater(timeout, 0)
            raise subprocess.TimeoutExpired(command, timeout)

        with (patch.object(wonder, "LINUX", False),
              patch.object(wonder.subprocess, "Popen", side_effect=start),
              patch.object(wonder.subprocess, "run", side_effect=taskkill) as stop,
              patch.object(wonder.time, "sleep"),
              contextlib.redirect_stdout(io.StringIO())):
            wonder.dump_hdr_programs(str(game), dumps)
        stop.assert_called_once()
        capture.kill.assert_called_once()
        capture.wait.assert_called_once_with(30)

    def test_failed_second_edit_preserves_both_previous_shaders(self):
        game = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = game / "shader_overrides/hdr"
        old.mkdir(parents=True)
        for key in wonder.HDR_PROGRAMS:
            (old / (key + ".frag.spv")).write_bytes(b"original")

        def edit(cmd, **kwargs):
            stage = Path(cmd[cmd.index("--game") + 1]) / "shader_overrides/hdr"
            stage.mkdir(parents=True)
            (stage / (wonder.HDR_PROGRAMS[0] + ".frag.spv")).write_bytes(b"new")
            return subprocess.CompletedProcess(cmd, 1, "", "second conversion failed")

        with (patch.object(wonder, "ensure_shader_tools", return_value="shader-tools"),
              patch.object(wonder, "dump_hdr_programs"),
              patch.object(wonder.subprocess, "run", side_effect=edit),
              contextlib.redirect_stdout(io.StringIO()) as output):
            wonder.make_hdr(str(game), "tools")
        self.assertIn("second conversion failed", output.getvalue())
        self.assertEqual([p.read_bytes() for p in old.iterdir()], [b"original", b"original"])
        self.assertFalse(list(game.glob(".hdr-*")))

    def test_hdr_tool_setup_failure_is_a_warning(self):
        for error in (FileNotFoundError("path too long"), zipfile.BadZipFile("unreadable archive")):
            with (self.subTest(error=error),
                  patch.object(wonder, "ensure_shader_tools", side_effect=error),
                  patch.object(wonder, "dump_hdr_programs") as dump,
                  contextlib.redirect_stdout(io.StringIO()) as output):
                wonder.make_hdr("installed-game", "tools")
                dump.assert_not_called()
                self.assertIn("@@warn The game build is complete.", output.getvalue())
                self.assertNotIn("@@error", output.getvalue())


if __name__ == "__main__":
    unittest.main()
