"""A dump unpacked title by title: the Switch 2 Edition's files are in the add-on, and the build puts them over the romfs."""
import contextlib
import importlib.util
import io
import os
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("make_wonder", Path(__file__).resolve().parents[1] / "nx2" / "make_wonder.py")
wonder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wonder)

HEAP = "System/HeapSize/Product.Nin_Ounce_NVN2.HeapDef.byml.zs"


def write(root, rel, data):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class RomfsLayerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base, self.addon, self.dst = self.tmp / "romfs", self.tmp / "dlc" / "romfs", self.tmp / "game" / "romfs"
        write(self.base, "Pack/Shared.pack.zs", b"switch 1")
        write(self.base, "Stage/Only1.byml.zs", b"base only")
        write(self.addon, HEAP, b"heap")
        write(self.addon, "System/AocUpgradeVersion.txt", b"3")
        write(self.addon, "Pack/Shared.pack.zs", b"switch 2 copy")
        self.quiet = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_layout_is_recognised_and_not_an_error(self):
        self.assertTrue(wonder.needs_layering(str(self.base), str(self.addon)))
        self.assertIsNone(wonder.romfs_boot_error(str(self.base), str(self.addon)))
        self.assertIsNotNone(wonder.romfs_boot_error(str(self.base)))

    def test_no_layering_without_the_upgrade_marker_or_with_a_complete_romfs(self):
        (self.addon / "System" / "AocUpgradeVersion.txt").unlink()
        self.assertFalse(wonder.needs_layering(str(self.base), str(self.addon)))
        self.assertIsNotNone(wonder.romfs_boot_error(str(self.base), str(self.addon)))
        write(self.addon, "System/AocUpgradeVersion.txt", b"3")
        write(self.base, HEAP, b"heap")
        self.assertFalse(wonder.needs_layering(str(self.base), str(self.addon)))

    def test_a_newer_add_on_goes_over_a_complete_romfs(self):
        write(self.base, HEAP, b"old heap")
        for have, addon, layered in ((b"1", b"3", True), (b"1\r\n", b"3\n", True), (b"3", b"3", False), (b"3", b"1", False),
                                     (b"", b"3", False), (b"1", b"x", False), (b"9", b"10", True)):
            with self.subTest(have=have, addon=addon):
                write(self.base, "System/AocUpgradeVersion.txt", have)
                write(self.addon, "System/AocUpgradeVersion.txt", addon)
                self.assertEqual(wonder.needs_layering(str(self.base), str(self.addon)), layered)
        self.assertFalse(wonder.needs_layering(str(self.base), None))

    def test_addon_wins_and_the_dump_is_untouched(self):
        for link in (True, False):
            with self.subTest(link=link):
                wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=link)
                self.assertEqual((self.dst / "Pack/Shared.pack.zs").read_bytes(), b"switch 2 copy")
                self.assertEqual((self.dst / "Stage/Only1.byml.zs").read_bytes(), b"base only")
                self.assertTrue((self.dst / HEAP).is_file())
                self.assertEqual((self.base / "Pack/Shared.pack.zs").read_bytes(), b"switch 1")
                self.assertEqual(os.path.samefile(self.dst / HEAP, self.addon / HEAP), link)
                if link:
                    import shutil
                    shutil.rmtree(self.dst)

    def test_again_keeps_files_and_drops_leftovers(self):
        write(self.base, "Old/Leftover.bin", b"x")
        wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=False)
        (self.base / "Old/Leftover.bin").unlink()
        before = (self.dst / "Stage/Only1.byml.zs").stat().st_mtime_ns
        wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=False)
        self.assertFalse((self.dst / "Old/Leftover.bin").exists())
        self.assertEqual((self.dst / "Stage/Only1.byml.zs").stat().st_mtime_ns, before)

    def test_space_is_zero_when_hard_linking_on_one_drive(self):
        self.assertEqual(wonder.layer_space(str(self.dst), str(self.base), str(self.addon), "link"), 0)
        self.assertEqual(wonder.layer_space(str(self.dst), str(self.base), str(self.addon), "copy"),
                         len(b"switch 2 copy") + len(b"base only") + len(b"heap") + len(b"3"))


class PrivateCopyTests(unittest.TestCase):
    setUp = RomfsLayerTests.setUp
    def test_private_copy_shares_base_and_dlc_and_survives_cache_removal(self):
        out = self.dst.parent
        pairs = [(str(self.base), str(self.dst)), (str(self.addon), str(out / "dlc"))]
        self.assertTrue(wonder.hard_links_available(str(out), str(self.base)))
        wonder.copy_game_files(str(out), pairs, share_private=True)
        for src, dst in ((self.base / "Stage/Only1.byml.zs", self.dst / "Stage/Only1.byml.zs"),
                         (self.addon / HEAP, out / "dlc" / HEAP)):
            self.assertTrue(os.path.samefile(src, dst))
            self.assertGreaterEqual(src.stat().st_nlink, 2)
        shutil.rmtree(self.base)
        shutil.rmtree(self.addon)
        self.assertEqual((self.dst / "Stage/Only1.byml.zs").read_bytes(), b"base only")
        self.assertEqual((out / "dlc" / HEAP).read_bytes(), b"heap")

    def test_legacy_copy_consolidates_only_identical_bytes(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs)
        same = self.dst / "Stage/Only1.byml.zs"
        different = self.dst / "Pack/Shared.pack.zs"
        different.write_bytes(b"modded!!")
        os.utime(different, ns=(different.stat().st_atime_ns, (self.base / "Pack/Shared.pack.zs").stat().st_mtime_ns))
        self.assertFalse(os.path.samefile(same, self.base / "Stage/Only1.byml.zs"))
        with self.assertRaises(SystemExit):
            wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertFalse(os.path.samefile(same, self.base / "Stage/Only1.byml.zs"))
        self.assertFalse(os.path.samefile(different, self.base / "Pack/Shared.pack.zs"))
        self.assertEqual(different.read_bytes(), b"modded!!")
        self.assertEqual((self.base / "Pack/Shared.pack.zs").read_bytes(), b"switch 1")

    def test_layered_copy_shares_each_asset_with_its_correct_title(self):
        wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=False)
        wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=False, share_private=True)
        self.assertTrue(os.path.samefile(self.dst / "Pack/Shared.pack.zs", self.addon / "Pack/Shared.pack.zs"))
        self.assertTrue(os.path.samefile(self.dst / "Stage/Only1.byml.zs", self.base / "Stage/Only1.byml.zs"))
        self.assertTrue(os.path.samefile(self.dst / HEAP, self.addon / HEAP))
        self.assertEqual((self.base / "Pack/Shared.pack.zs").read_bytes(), b"switch 1")

    def test_external_copy_is_independent_even_when_hardlinks_available(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs)
        self.assertFalse(os.path.samefile(self.dst / "Stage/Only1.byml.zs", self.base / "Stage/Only1.byml.zs"))
        (self.dst / "Stage/Only1.byml.zs").write_bytes(b"my local edit")
        self.assertEqual((self.base / "Stage/Only1.byml.zs").read_bytes(), b"base only")

    def test_link_failure_falls_back_to_regular_copy(self):
        pairs = [(str(self.base), str(self.dst))]
        with patch.object(os, "link", side_effect=OSError("not supported")):
            self.assertFalse(wonder.hard_links_available(str(self.dst.parent), str(self.base)))
            wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertEqual((self.dst / "Stage/Only1.byml.zs").read_bytes(), b"base only")
        self.assertFalse(os.path.samefile(self.dst / "Stage/Only1.byml.zs", self.base / "Stage/Only1.byml.zs"))
        self.assertFalse(list(self.dst.rglob("*.part")))

    def test_atomic_link_failure_preserves_original_destination(self):
        src = self.base / "Stage/Only1.byml.zs"
        write(self.dst, "Stage/Only1.byml.zs", b"old bytes")
        dst = self.dst / "Stage/Only1.byml.zs"
        with patch.object(os, "replace", side_effect=OSError("interrupted")):
            self.assertFalse(wonder.atomic_hardlink(str(src), str(dst)))
        self.assertEqual(dst.read_bytes(), b"old bytes")
        self.assertEqual(src.read_bytes(), b"base only")
        self.assertFalse(list(self.dst.rglob("*.part")))

    def test_rebuild_of_reporters_junction_keeps_cache_and_real_install(self):
        self.dst.parent.mkdir(parents=True)
        self.assertTrue(wonder.junction(str(self.dst), str(self.base)))
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertFalse(wonder.is_link(str(self.dst)))
        self.assertTrue(os.path.samefile(self.dst / "Stage/Only1.byml.zs", self.base / "Stage/Only1.byml.zs"))
        self.assertEqual((self.base / "Pack/Shared.pack.zs").read_bytes(), b"switch 1")

    def test_migration_does_not_need_room_for_another_copy(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs)
        with patch.object(wonder, "free_bytes", return_value=0), patch.object(shutil, "copyfile", side_effect=AssertionError("no copy needed")):
            wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertTrue(os.path.samefile(self.dst / "Stage/Only1.byml.zs", self.base / "Stage/Only1.byml.zs"))

    def test_changed_private_source_replaces_link_without_writing_old_source(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        src = self.base / "Stage/Only1.byml.zs"
        dst = self.dst / "Stage/Only1.byml.zs"
        old_link = self.tmp / "previous"
        os.link(src, old_link)
        replacement = src.with_suffix(".part")
        replacement.write_bytes(b"a new source")
        os.replace(replacement, src)
        wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertTrue(os.path.samefile(src, dst))
        self.assertEqual(dst.read_bytes(), b"a new source")
        self.assertEqual(old_link.read_bytes(), b"base only")

    def test_same_sized_revision_with_old_timestamp_is_not_skipped(self):
        other = self.tmp / "replacement"
        self.src = self.base / "Stage/Only1.byml.zs"
        self.tar = self.dst / "Stage/Only1.byml.zs"
        write(other, "Stage/Only1.byml.zs", b"new bytes")
        replacement = other / "Stage/Only1.byml.zs"
        os.utime(replacement, ns=(self.src.stat().st_atime_ns, self.src.stat().st_mtime_ns))
        for layered in (False, True):
            with self.subTest(layered=layered):
                case = self.dst.parent / ("layered" if layered else "copy")
                if layered:
                    wonder.layer_romfs(str(case), str(self.base), str(self.addon), link=False, share_private=True)
                    wonder.layer_romfs(str(case), str(other), str(self.addon), link=False, share_private=True)
                else:
                    wonder.copy_game_files(str(self.dst.parent), [(str(self.base), str(case))], share_private=True)
                    wonder.copy_game_files(str(self.dst.parent), [(str(other), str(case))], share_private=True)
                dest = case / "Stage/Only1.byml.zs"
                self.assertEqual(dest.read_bytes(), b"new bytes")
                self.assertTrue(os.path.samefile(dest, replacement))
                self.assertEqual(self.src.read_bytes(), b"base only")

    def test_switching_to_independent_copy_detaches_previous_link(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        wonder.copy_game_files(str(self.dst.parent), pairs)
        f = self.dst / "Stage/Only1.byml.zs"
        self.assertFalse(os.path.samefile(f, self.base / "Stage/Only1.byml.zs"))
        f.write_bytes(b"changed")
        self.assertEqual((self.base / "Stage/Only1.byml.zs").read_bytes(), b"base only")

    def test_modified_private_source_refuses_reuse_without_original(self):
        source = self.base.parent
        hashes = wonder.private_asset_hashes(None, str(self.base), str(self.addon))
        wonder.validate_private_assets(str(source), hashes)
        wonder.copy_game_files(str(self.dst.parent), [(str(self.base), str(self.dst))], share_private=True)
        dest = self.dst / "Stage/Only1.byml.zs"
        dest.write_bytes(b"modified!")
        with self.assertRaises(SystemExit):
            wonder.validate_private_assets(str(source), wonder.private_asset_hashes(None, str(self.base), str(self.addon)))
        self.assertEqual(dest.read_bytes(), b"modified!")

    def test_clean_legacy_copy_migrates_at_zero_copy_space(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs)
        (self.dst.parent / wonder.ASSET_MANIFEST).unlink()
        with patch.object(wonder, "free_bytes", return_value=0):
            wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertTrue(os.path.samefile(self.dst / "Stage/Only1.byml.zs", self.base / "Stage/Only1.byml.zs"))

    def test_unknown_leftovers_are_preserved(self):
        wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=False)
        write(self.dst, "Other/Local.bin", b"private")
        with self.assertRaises(SystemExit):
            wonder.layer_romfs(str(self.dst), str(self.base), str(self.addon), link=False)
        self.assertEqual((self.dst / "Other/Local.bin").read_bytes(), b"private")

    def test_interrupted_generation_accepts_verified_pending_files(self):
        pairs = [(str(self.base), str(self.dst))]
        wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        a = self.base / "Stage/Only1.byml.zs"
        b = self.base / "Pack/Shared.pack.zs"
        old = b.read_bytes()
        for f, data in ((a, b"one"), (b, b"two")):
            pending = f.with_suffix(".replacement")
            pending.write_bytes(data)
            os.replace(pending, f)
        # Simulate actual first file publication, then a process-ending error.
        link = wonder.atomic_hardlink
        calls = 0
        def interrupt(src, dst, staging=None):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("cancelled")
            return link(src, dst, staging)
        with patch.object(wonder, "atomic_hardlink", side_effect=interrupt):
            with self.assertRaisesRegex(OSError, "cancelled"):
                wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        wonder.copy_game_files(str(self.dst.parent), pairs, share_private=True)
        self.assertEqual((self.dst / "Stage/Only1.byml.zs").read_bytes(), b"one")
        self.assertEqual((self.dst / "Pack/Shared.pack.zs").read_bytes(), b"two")
        self.assertNotEqual(old, b"two")

    def test_preflight_rejects_changed_asset_before_assembly(self):
        assets = wonder.copy_sources(str(self.base), str(self.dst))
        plan = wonder.plan_assets(str(self.dst.parent), assets, [str(self.dst)], True)
        (self.base / "Stage/Only1.byml.zs").write_bytes(b"changed after validation")
        with self.assertRaises(SystemExit):
            wonder.apply_assets(plan)
        self.assertFalse(self.dst.exists())

    def test_nested_junction_is_rejected_before_copy_fallback(self):
        self.dst.mkdir(parents=True)
        separate = self.tmp / "separate"
        write(separate, "Only1.byml.zs", b"unchanged separate data")
        self.assertTrue(wonder.junction(str(self.dst / "Stage"), str(separate)))
        with self.assertRaises(SystemExit):
            wonder.copy_game_files(str(self.dst.parent), [(str(self.base), str(self.dst))], share_private=True)
        self.assertEqual((separate / "Only1.byml.zs").read_bytes(), b"unchanged separate data")
        self.assertTrue(wonder.is_link(str(self.dst / "Stage")))

    @unittest.skipIf(wonder.LINUX, "Windows readonly attributes")
    def test_hardlink_probe_does_not_change_readonly_source(self):
        import stat
        f = self.base / "Stage/Only1.byml.zs"
        f.chmod(stat.S_IREAD)
        try:
            self.assertTrue(wonder.hard_links_available(str(self.dst.parent), str(self.base / "Stage")))
            self.assertTrue(f.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
        finally:
            f.chmod(stat.S_IREAD | stat.S_IWRITE)


class NupCacheTests(unittest.TestCase):
    def test_interrupted_extraction_is_retried_without_removing_legacy_dump(self):
        with tempfile.TemporaryDirectory() as temp:
            nup, work = Path(temp) / "game.nup", Path(temp) / "work"
            nup.touch()
            write(work, "dump/exefs/main", b"legacy")

            def extract(game, dest):
                write(dest, "exefs/main", b"new")
                if interrupted:
                    raise SystemExit(1)
                write(dest, "romfs/" + HEAP, b"heap")

            interrupted = True
            with (patch.object(wonder, "nup_addon_title", return_value=None),
                  patch.object(wonder, "extract_nup", side_effect=extract) as extractor):
                with self.assertRaises(SystemExit):
                    wonder.nup_dump(str(nup), str(work))
                self.assertEqual(list(work.iterdir()), [work / "dump"])
                interrupted = False
                result = wonder.nup_dump(str(nup), str(work))
                self.assertEqual(wonder.nup_dump(str(nup), str(work)), result)
                self.assertEqual(extractor.call_count, 2)
            self.assertEqual((Path(result) / "romfs" / HEAP).read_bytes(), b"heap")
            self.assertEqual((work / "dump/exefs/main").read_bytes(), b"legacy")


if __name__ == "__main__":
    unittest.main()
