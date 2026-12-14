"""Wonder extracts a seed only from the local dump and warms it without changing HDR."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
sys.path.insert(0, str(ROOT / "tests"))
import make_game
import make_wonder as wonder
import shader_census as census


class ShaderPrepareTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hdr = self.out / "shader_overrides" / "hdr" / "existing.frag.spv"
        self.hdr.parent.mkdir(parents=True)
        self.hdr.write_bytes(b"existing HDR")
        self.messages = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def run_prepare(self, *, result=0, seed_exists=True, renderer_done=True, renderer_stamp=True):
        def run(cmd, **kwargs):
            self.assertEqual(kwargs["cwd"], str(self.out))
            self.assertFalse(kwargs["check"])
            self.assertIsNone(kwargs["show"]("@@progress 0.5"))
            if "--wonder-game" in cmd:
                if seed_exists:
                    self.assertEqual(kwargs["show"]("@@done shaders"), "done shaders")
                    Path(cmd[-1]).write_bytes(b"synthetic shader seed")
                return 0
            self.assertEqual(cmd[1:], ["--prepare-shaders", "--compile-shaders", "most"])
            # (Wonder's own pipeline list is beside the game before the preparation reads it)
            self.assertEqual((self.out / "wondershot_pipeline_states_shipped.bin").read_bytes()[:8], b"HKSTATE2")
            self.assertEqual(kwargs["env"]["LONGSHOT_NO_UPDATE_CHECK"], "1")
            if renderer_stamp:
                stamp = self.out / "cache/wondershot_prepared.bin"
                stamp.parent.mkdir(exist_ok=True)
                stamp.write_bytes(b"stamp")
            if renderer_done:
                self.assertEqual(kwargs["show"]("@@done shaders"), "done shaders")
            return result

        with mock.patch.object(make_game, "run", side_effect=run) as child:
            ready = wonder.make_shaders(str(self.out))
        self.assertEqual(self.hdr.read_bytes(), b"existing HDR")
        self.assertFalse(list(self.out.glob(".shader-census-*")))
        self.assertNotIn("@@done", self.messages.getvalue())
        return ready, child.call_count

    def test_build_warms_seed_and_does_not_forward_runtime_finish(self):
        self.assertEqual(self.run_prepare(), (True, 2))
        self.assertIn("@@progress 0.9875", self.messages.getvalue())

    def test_failed_scan_clears_old_seed_and_does_not_launch_renderer(self):
        seed = self.out / "wondershot_shaders.bin"
        seed.write_bytes(b"old seed")
        self.assertEqual(self.run_prepare(seed_exists=False), (False, 1))
        self.assertFalse(seed.exists())

    def test_failed_scan_keeps_an_older_builds_seed_and_sets_it_aside(self):
        # (an older Wondershot's seed is never removed or written: an empty new seed stands before it, read as no seed)
        old = self.out / "longshot_shaders.bin"
        old.write_bytes(b"HKSEED01 an older build's seed")
        self.assertEqual(self.run_prepare(seed_exists=False), (False, 1))
        self.assertEqual(old.read_bytes(), b"HKSEED01 an older build's seed")
        self.assertEqual((self.out / "wondershot_shaders.bin").read_bytes(), b"HKSEED01" + bytes(8))

    def test_seed_and_stamp_under_wondershot_names(self):
        old = self.out / "longshot_shaders.bin"
        old.write_bytes(b"HKSEED01 an older build's seed")
        self.assertEqual(self.run_prepare(), (True, 2))
        self.assertEqual((self.out / "wondershot_shaders.bin").read_bytes(), b"synthetic shader seed")
        self.assertEqual(old.read_bytes(), b"HKSEED01 an older build's seed")

    def test_vulkan_failure_leaves_seed_for_normal_play(self):
        self.assertEqual(self.run_prepare(result=3, renderer_done=False), (False, 2))
        self.assertTrue((self.out / "wondershot_shaders.bin").is_file())

    def test_zero_exit_is_not_enough_without_a_seed_stamp(self):
        self.assertEqual(self.run_prepare(renderer_stamp=False), (False, 2))

    def test_old_seed_stamp_is_not_a_success(self):
        import os
        stamp = self.out / "cache/wondershot_prepared.bin"
        stamp.parent.mkdir()
        stamp.write_bytes(b"stale")
        os.utime(stamp, (100, 100))
        self.assertEqual(self.run_prepare(renderer_stamp=False), (False, 2))

    def test_wonder_network_layout(self):
        import struct
        from test_shader_census import control, code

        network = bytearray(0x600)
        struct.pack_into("<4sIII", network, 0, b"NDSR", 0x400, 0x86feff, 0xC0000)
        struct.pack_into("<IIII", network, 0x10, 0x100, 0xD86, 0x200, 0x1007)
        network[0x100:0x1D8] = control(5)
        network[0x200:0x300] = code(7)
        [found] = list(census.ndsr_programs(network, 0))
        self.assertEqual(found[0][0], 5)
        self.assertEqual(found[0][2], code(7))

    def test_directory_source_checks_wonder_files_not_switch_1(self):
        fixtures = [
            "Shader/Nin.Nin_Ounce_NVN2.bfsha.zs", "Shader/Nin.Nin_NX_NVN.bfsha.zs",
            "Pack/Bootup.Nin_Ounce_NVN2.pack.zs", "Effect/burst.byml.zs",
            "Pack/NoShaderHere.pack.zs",
        ]
        for fixture in fixtures:
            path = self.out / "romfs" / fixture
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(fixture.encode())
        with contextlib.ExitStack() as stack:
            [(read, paths)] = census.wonder_sources(str(self.out), stack)
            self.assertEqual(paths, [fixtures[i] for i in (3, 2, 0)])
            self.assertEqual(read(paths[0]), fixtures[3].encode())

    def test_direct_index_paths_take_precedence_over_extracted_folders(self):
        from unittest.mock import MagicMock
        self.out.joinpath("romfs").mkdir()
        self.out.joinpath("wondershot_romfs.idx").touch()
        self.out.joinpath("wondershot_dlc.idx").touch()
        main = MagicMock()
        main.__enter__.return_value = main
        main.entries = {"Shader/Nin.Nin_Ounce_NVN2.bfsha.zs": None,
                        "Shader/Nin.Nin_NX_NVN.bfsha.zs": None}
        dlc = MagicMock()
        dlc.__enter__.return_value = dlc
        dlc.entries = {"Effect/a.byml.zs": None}
        with mock.patch("nup.IndexedRomfs", side_effect=(main, dlc)), contextlib.ExitStack() as stack:
            sources = list(census.wonder_sources(str(self.out), stack))
            self.assertEqual(sources, [(main.read, ["Shader/Nin.Nin_Ounce_NVN2.bfsha.zs"]),
                                       (dlc.read, ["Effect/a.byml.zs"])])


if __name__ == "__main__":
    unittest.main()
