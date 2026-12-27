"""Wonder's own pipeline state list (assets/pipeline_states/wondershot/): checked, kept apart from Longshot's, staged beside the game
before the Builder's shader preparation, shipped by both Builders and every updater, and warmed by the game's start. No game, no GPU:
the list is hashes and draw state, and the runtime's parts are checked in its source."""
import contextlib
import io
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import make_wonder as wonder  # noqa: E402
import pipeline_states as ps  # noqa: E402


def fnv(data):
    h = 0xCBF29CE484222325
    for b in data:
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def record(i):
    r = bytearray(ps.SIZE2)
    struct.pack_into("<QQ", r, 0, i + 1, i + 7)
    struct.pack_into("<I", r, 48, 1)   # (one target, one sample: a pipeline record's shape)
    return bytes(r)


class SeedTests(unittest.TestCase):
    def test_seed_is_whole_version_2_and_unique(self):
        recs = ps.wonder_records(ps.wonder_seed_path())
        self.assertGreaterEqual(len(recs), 17266)  # Keep the v0.5.6 coverage floor as new states are added.
        self.assertTrue(all(len(r) == ps.SIZE2 for r in recs))
        self.assertGreaterEqual(len(ps.compute_keys(recs)), 34)
        self.assertLessEqual(len(ps.compute_keys(recs)), ps.COMPUTE_MOST)

    def test_seed_is_not_longshots_and_longshot_does_not_merge_it(self):
        seed = set(ps.wonder_records(ps.wonder_seed_path()))
        sources = ps.sources(ps.sources_dir())
        seed_dir = Path(ps.wonder_seed_path()).parent
        self.assertFalse([s for s in sources if Path(s).parent == seed_dir])
        self.assertTrue(sources)
        self.assertLess(len(seed & set(ps.merged(ps.sources_dir()))), 100)   # (13 of 11,973 when it was first made)

    def test_folder_holds_only_the_list_and_its_note(self):
        d = Path(ps.wonder_seed_path()).parent
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["README.md", ps.WONDER_SEED])

    def test_make_takes_v2_lists_once_each_in_order(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t, "a.bin"), Path(t, "b.bin")
            a.write_bytes(ps.pack([record(0), record(1)]))
            b.write_bytes(ps.pack([record(1), record(2)]))
            out = str(Path(t, "seed.bin.xz"))
            with contextlib.redirect_stdout(io.StringIO()):
                ps.wonder_make([str(a), str(b)], out)
            self.assertEqual(ps.wonder_records(out), [record(0), record(1), record(2)])
            first = Path(out).read_bytes()
            with contextlib.redirect_stdout(io.StringIO()):
                ps.wonder_make([str(a), str(b)], out)
            self.assertEqual(Path(out).read_bytes(), first, "the same lists did not give the same bytes")
            # a damaged list or a report is refused, and nothing is written
            Path(t, "cut.bin").write_bytes(ps.pack([record(0)])[:-3])
            Path(t, "report.txt").write_text("- Pipelines: 3\n", encoding="utf-8")
            for bad in ("cut.bin", "report.txt"):
                with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
                    ps.wonder_make([str(Path(t, bad))], str(Path(t, "no.bin.xz")))
            self.assertFalse(Path(t, "no.bin.xz").exists())

    def test_seed_with_a_repeated_record_is_refused(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t, "dup.bin")
            p.write_bytes(ps.pack([record(0), record(0)]))
            with self.assertRaises(SystemExit):
                ps.wonder_records(str(p))


class ZipTests(unittest.TestCase):
    """(Wondershot) Save my pipeline list's zips taken as lists: this build's names, and an older Wondershot's under Longshot's
    names; never Longshot's own (another game's list under the same names)"""
    def zipped(self, t, name, members):
        import zipfile
        path = Path(t, name)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, data in members.items():
                z.writestr(n, data)
        return str(path)

    def test_zips_of_both_names_and_never_longshots(self):
        lst = ps.pack([record(0), record(1)])
        with tempfile.TemporaryDirectory() as t:
            new = self.zipped(t, "wondershot-pipelines-2026-12-14.zip",
                              {"wondershot_pipeline_states.bin": lst, "wondershot_pipeline_report.txt": "- Wondershot version: v0.1.1-alpha.99\n"})
            self.assertEqual(ps.read_sent(new, zips=True), [record(0), record(1)])
            with self.assertRaises(SystemExit):   # (only wonder's lists may be zips: add and --check take a list, never a zip)
                ps.read_sent(new)
            older = self.zipped(t, "longshot-pipelines-2026-12-01.zip",
                                {"longshot_pipeline_states.bin": ps.pack([record(1), record(2)]),
                                 "longshot_pipeline_report.txt": "Attach this zip ...\n- Longshot version: v0.1.1-alpha.98 (source 0123abcd)\n"})
            self.assertEqual(ps.read_sent(older, zips=True), [record(1), record(2)])
            oldest = self.zipped(t, "oldest.zip", {"longshot_pipeline_states.bin": lst,
                                                   "longshot_pipeline_report.txt": "- Longshot version: v0.1.0-alpha12\n"})
            self.assertEqual(ps.read_sent(oldest, zips=True), [record(0), record(1)])
            out = str(Path(t, "seed.bin.xz"))
            with contextlib.redirect_stdout(io.StringIO()):
                ps.wonder_make([new, older], out)
            self.assertEqual(ps.wonder_records(out), [record(0), record(1), record(2)])
            refused = {
                "Longshot's own (Ocarina of Time)": {"longshot_pipeline_states.bin": lst,
                                                     "longshot_pipeline_report.txt": "- Longshot version: v3.0.0 (source 1)\n"},
                "a nightly of Longshot's": {"longshot_pipeline_states.bin": lst,
                                            "longshot_pipeline_report.txt": "- Longshot version: nightly-622-abcdef01\n"},
                "old names, no report": {"longshot_pipeline_states.bin": lst},
                "no list": {"wondershot_pipeline_report.txt": "x"},
                "a damaged list": {"wondershot_pipeline_states.bin": lst[:-3]},
            }
            for why, members in refused.items():
                with self.subTest(why), self.assertRaises(SystemExit):
                    ps.read_sent(self.zipped(t, "bad.zip", members), zips=True)
            Path(t, "damaged.zip").write_bytes(b"PK\x03\x04" + bytes(40))
            with self.assertRaises(SystemExit):
                ps.read_sent(str(Path(t, "damaged.zip")), zips=True)
            with mock.patch.object(ps, "SENT_MOST", 100), self.assertRaises(SystemExit):   # (a list bigger than one can be)
                ps.read_sent(new, zips=True)


class StageTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.messages = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.seed_count = len(ps.wonder_records(ps.wonder_seed_path()))
        self.built = self.out / wonder.PIPELINES_BUILT
        self.built.parent.mkdir()
        self.built.write_bytes(b"old marker")

    def test_stages_unpacked_beside_the_game_and_drops_a_stale_marker(self):
        self.assertEqual(wonder.stage_pipeline_list(str(self.out)), self.seed_count)
        shipped = self.out / ps.WONDER_SHIPPED
        self.assertEqual(shipped.read_bytes()[:8], ps.MAGIC2)
        self.assertEqual(ps.read(str(shipped), strict=True), ps.wonder_records(ps.wonder_seed_path()))
        self.assertFalse(self.built.exists(), "a marker of the old notes still says they cover the new list")
        self.assertFalse(list(self.out.glob("*.part")))

    def test_the_same_list_again_keeps_the_marker(self):
        wonder.stage_pipeline_list(str(self.out))
        self.built.write_bytes(b"built by the warm of this list")
        self.assertEqual(wonder.stage_pipeline_list(str(self.out)), self.seed_count)
        self.assertTrue(self.built.exists())

    def test_missing_or_damaged_seed_leaves_the_folder_and_says_so(self):
        for content in (None, b"not a list"):
            with tempfile.TemporaryDirectory() as root:
                seed = Path(root, *ps.WONDER_SOURCES, ps.WONDER_SEED)
                seed.parent.mkdir(parents=True)
                if content is not None:
                    seed.write_bytes(content)
                with mock.patch.object(wonder, "ROOT", root):
                    self.assertIsNone(wonder.stage_pipeline_list(str(self.out)))
            self.assertFalse((self.out / ps.WONDER_SHIPPED).exists())
            self.assertTrue(self.built.exists())
        self.assertIn("left out", self.messages.getvalue())

    def test_import_stamp_is_the_runtimes(self):
        wonder.stage_pipeline_list(str(self.out))
        data = (self.out / ps.WONDER_SHIPPED).read_bytes()
        stamp = self.out / "cache" / "wondershot_pipeline_states_shipped.imported"
        self.assertFalse(wonder.pipeline_list_imported(str(self.out)))
        stamp.write_bytes(struct.pack("<QQ", len(data), fnv(data)))
        self.assertTrue(wonder.pipeline_list_imported(str(self.out)))
        stamp.write_bytes(struct.pack("<QQ", len(data), fnv(data) ^ 1))
        self.assertFalse(wonder.pipeline_list_imported(str(self.out)))


class ShippingTests(unittest.TestCase):
    def test_every_updater_and_both_builders_carry_it(self):
        seed = Path(ps.wonder_seed_path()).relative_to(ROOT).as_posix()
        # (alpha.98's updater, like this one, unpacks only UPDATE_DIRS: the seed must be under one of them)
        self.assertTrue(any(seed.startswith(d + "/") for d in wonder.UPDATE_DIRS))
        self.assertIn("assets/pipeline_states", wonder.UPDATE_DIRS)
        pkg = (ROOT / "scripts" / "wonder_builder_package.py").read_text(encoding="utf-8")
        self.assertRegex(pkg, r'SOURCES = \([^)]*"assets/pipeline_states"')
        appimage = (ROOT / "scripts" / "linux" / "wonder_appimage.py").read_text(encoding="utf-8")
        self.assertIn('"assets/pipeline_states/wondershot"', appimage)

    def test_staged_before_the_preparation(self):
        src = (ROOT / "nx2" / "make_wonder.py").read_text(encoding="utf-8")
        body = src[src.index("def make_shaders("):src.index("def default_tools(")]
        self.assertLess(body.index("stage_pipeline_list(out)"), body.index('"--prepare-shaders"'))


class RuntimeSourceTests(unittest.TestCase):
    """The game's side, read from its source (it needs a GPU to run)"""
    draw = (ROOT / "gpu" / "vk" / "vk_draw.cpp").read_text(encoding="utf-8")
    main = (ROOT / "gpu" / "vk" / "vk_main.cpp").read_text(encoding="utf-8")

    def test_wondershot_name_first_then_longshots(self):
        body = self.draw[self.draw.index("std::string shipped_list_path()"):self.draw.index("std::string state_list_path(")]
        self.assertLess(body.index('"wondershot_pipeline_states_shipped.bin"'), body.index('"longshot_pipeline_states_shipped.bin"'))
        self.assertIn('return strstr(name, "_shipped") ? shipped_list_path() : cache_path(name);', self.draw)

    def test_stamp_written_after_the_notes_and_the_marker(self):
        body = self.draw[self.draw.index("void state_list_prepare("):]
        body = body[:body.index("\n}\n")]
        self.assertLess(body.index("remove(precompile_built_path().c_str());"), body.index("fwrite(id, sizeof id, 1, f);"))
        self.assertLess(body.index("pipeline_note(pipeline_key("), body.index("fwrite(id, sizeof id, 1, f);"))

    def test_start_warm_runs_without_a_release_build_and_is_bounded(self):
        started = self.main[self.main.index("bool started_up() {"):]
        self.assertLess(started.index("!precompile_wanted() && start_warm_wanted()"), started.index("if (precompile_wanted()) {"))
        ready = self.main[self.main.index("static void start_warm_ready() {"):]
        ready = ready[:ready.index("\n}\n")]
        self.assertIn("if (!shipped_list_imported())", ready)
        self.assertIn('getenv("RX_VK_START_WARM_S")', ready)
        self.assertIn("start_warm_budget(secs)", ready)
        # (the warm stops at the bound, and a stop for it is not counted as a crash)
        warm = self.draw[self.draw.index("void precompile_warm("):]
        warm = warm[:warm.index("\n}\n")]
        self.assertEqual(warm.count("}, stop, [&](size_t) {"), 2)
        cut = warm[warm.index("if (!all && !prepare_stopped() && start_warm_cut()) {"):]
        self.assertIn("crash_markers::end(warming);", cut[:cut.index("\n    }\n")])
        # (no seed translation at a warm-only start: the Builder prepared it)
        self.assertIn("const bool prepared = !update && !warm_only && prepare_run(prep_progress, false);", self.main)
        # (a noted pipeline a draw meets first: from the cache at once, never compiled in the draw, and only once every note is
        # in the cache; not in the preparation's own process)
        gp = self.draw[self.draw.index("PipeEntry* graphics_pipeline("):]
        gp = gp[:gp.index("use_counters.pipes_new++, census.play_pipes_new++;")]
        self.assertIn("notes_in_cache.load(", gp)
        self.assertIn("noted.count(key)", gp)
        self.assertIn("build_graphics(p, s, at, topo, -1, &cold)", gp)
        self.assertIn('notes_in_cache.store(!env_on("LONGSHOT_PREPARE_ONLY")', self.draw)
        # (the HDR capture run turns it off)
        self.assertRegex(self.main, re.compile(r'getenv\("RX_VK_PRECOMPILE"\)\) if \(atoi\(e\) == 0\) return false;'))


if __name__ == "__main__":
    unittest.main()
