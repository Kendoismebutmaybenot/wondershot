"""Exercise the optional Wondershot HDR build on Windows-style install paths."""
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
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
