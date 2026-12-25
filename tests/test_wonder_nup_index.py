"""Direct .nup reads (--game-files direct): the index nx2/nup.py writes, read by IndexedRomfs (the builder's later steps)
and by the game's own reader (host/romfs.c and romfs_index.c with zs.c's frame decoding, built here with tests/romfs_test.c).
Game-free: the .nup is made here. Also what a direct build writes into a game folder: the indexes and nothing of the romfs.

    python -I -B tests/test_wonder_nup_index.py [--cc clang]
"""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))

RUN_ALL_ARGS = ["--cc", "{cc}"]
RUN_ALL_MODULES = ["zstandard"]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "nx2" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


nup = load("nup")
wonder = load("make_wonder")
CC = os.environ.get("CC") or "clang"
HEAP = "System/HeapSize/Product.Nin_Ounce_NVN2.HeapDef.byml.zs"
BUILD_ID = bytes.fromhex("ec47e6f8") + bytes(28)


def frame(data):
    import zstandard
    return zstandard.ZstdCompressor().compress(data)


def module(build_id=BUILD_ID):
    return b"NSO0" + bytes(0x3c) + build_id + bytes(0x100)


def write_nup(path, titles, seed=0):
    """A .nup of [(title id, version, exefs {name: bytes} or None, romfs {path: (bytes, stored as zstd)})]"""
    dirs, files, strings, blobs = [], [], bytearray(), []

    def name(text):
        raw = text.encode("utf-8")
        strings.extend(raw)
        return len(strings) - len(raw), len(raw)

    def tree(entries, label):
        nested = {}
        for rel, value in entries.items():
            head, _, rest = rel.partition("/")
            if rest:
                nested.setdefault(head, {})[rest] = value
            else:
                nested[head] = value
        at = len(dirs)
        dirs.append(None)
        kids = []
        for key in sorted(nested):
            value = nested[key]
            if isinstance(value, dict):
                kids.append(("dir", tree(value, key)))
            else:
                data, packed = value
                kids.append(("file", len(files)))
                files.append((name(key), data, packed))
        dirs[at] = (name(label), kids)
        return at

    table = []
    for tid, version, exefs, romfs in titles:
        ex = tree({k: (v, False) for k, v in exefs.items()}, "exefs") if exefs else None
        ro = tree(romfs, "romfs")
        root = len(dirs)
        dirs.append((name("title"), [("dir", d) for d in (ex, ro) if d is not None]))
        table.append((tid, root, 0xffffffff if ex is None else ex, ro, version))

    kids = []
    dir_rows = []
    for (no, nl), children in dirs:
        first = len(kids)
        kids += [i if kind == "dir" else len(dirs) + i for kind, i in children]
        dir_rows.append(struct.pack("<4I8x", no, nl, first, len(children)))
    head_size = 0x30 + 0x40 * len(table) + 24 * len(dirs) + 80 * len(files) + 4 * len(kids)
    toc_size = head_size + len(strings)
    blob_at = (0x80 + toc_size + 15) // 16 * 16
    file_rows, at = [], blob_at
    for (no, nl), data, packed in files:
        stored = frame(data) if packed else data
        row = struct.pack("<IIQQQ", no, nl, len(data), at, len(stored)) + hashlib.sha256(data).digest()
        row += bytes([1 if packed else 0]) + bytes(15)
        file_rows.append(row)
        blobs.append(stored + bytes(-len(stored) % 16))
        at += len(blobs[-1])
    toc = struct.pack("<4sIQQQQ", b"TOC\x01", len(table), len(dirs), len(files), head_size, len(strings)).ljust(0x30, b"\0")
    toc += b"".join(struct.pack("<QIIII", *t).ljust(0x40, b"\0") for t in table)
    toc += b"".join(dir_rows) + b"".join(file_rows) + struct.pack("<%dI" % len(kids), *kids) + bytes(strings)
    header = bytearray(0x80)
    header[:4] = b"NUP\x01"
    struct.pack_into("<QQ", header, 8, 0x80, len(toc))
    header[24:56] = hashlib.sha256(toc + bytes([seed])).digest() if seed else hashlib.sha256(toc).digest()
    struct.pack_into("<QQ", header, 0x38, blob_at, at)
    Path(path).write_bytes(bytes(header) + toc + bytes(blob_at - 0x80 - len(toc)) + b"".join(blobs))


def sample(i, n):
    return (hashlib.sha256(b"%d" % i).digest() * (n // 32 + 1))[:n]


GAME = {HEAP: (b"heap sizes", False), "Pack/Raw.pack": (sample(1, 70000), False), "Pack/Packed.pack.zs": (sample(2, 300000), True),
        "Pack/Shared.pack.zs": (b"the game's", False), "Empty.txt": (b"", False),
        "Voice/Resource/EUpt/line.bfwav": (sample(3, 999), True), "Mals/EUpt.Product.120.sarc.zs": (b"text", False),
        "System/Resource/ResourceSizeTable.Product.120.Nin_Ounce_NVN2.rsizetable.zs": (b"sizes", True)}
ADDON = {"Pack/Shared.pack.zs": (b"the add-on's", False), "Stage/Bellabel.byml.zs": (sample(4, 5000), True)}


def standard(path, seed=0, build_id=BUILD_ID):
    write_nup(path, [(0x040015100B514001, 0, {"main": module(build_id), "main.npdm": b"npdm"}, GAME),
                     (0x010015100B515001, 0, None, ADDON)], seed)


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.quiet = self.enterContext(contextlib.redirect_stdout(io.StringIO()))


class TitleTests(Folder):
    def test_the_switch_2_program_is_chosen_whatever_else_the_package_holds(self):
        path = self.tmp / "g.nup"
        write_nup(path, [(0x010015100B514000, 9 << 16, {"main": module(bytes(32))}, {"a": (b"1", False)}),
                         (0x040015100B514001, 0, {"main": module()}, GAME),
                         (0x040015100B514001, 1 << 16, {"main": module()}, GAME),
                         (0x010015100B515001, 0, None, ADDON)])
        n = nup.Nup(str(path))
        try:
            game, addon = nup.wonder_titles(n)
            self.assertEqual((game["id"], game["version"], addon["id"]), (0x040015100B514001, 1 << 16, 0x010015100B515001))
            self.assertEqual(wonder.nup_build_id(n, game), BUILD_ID.hex())
        finally:
            n.f.close()

    def test_check_refuses_another_build(self):
        path = self.tmp / "g.nup"
        standard(path, build_id=bytes.fromhex("01020304") + bytes(28))
        wonder.check(str(path), None, None)
        self.assertIn("@@check bad This is build 01020304", self.quiet.getvalue())

    def test_check_accepts_the_supported_build(self):
        path = self.tmp / "g.nup"
        standard(path)
        wonder.check(str(path), None, None)
        self.assertIn("@@check ok", self.quiet.getvalue())


class DirectBuildTests(Folder):
    def source(self, nup_path, out):
        source = wonder.DirectSource(str(nup_path), str(out))
        self.addCleanup(source.nup.f.close)
        return source

    def test_switching_removes_only_the_build_s_own_copy(self):
        path = self.tmp / "g.nup"
        standard(path)
        work = self.tmp / "work"
        for name in ("build/" + wonder.EXE, "build/" + wonder.VK, "build/libSDL2-2.0.so.0", "image/image.bin"):
            made = work / "sa" / name
            made.parent.mkdir(parents=True, exist_ok=True)
            made.write_bytes(b"built")
        for stamp, kept in (("files=copy", False), ("files=link", True)):
            out = self.tmp / stamp[6:]
            for name in ("romfs", "dlc"):
                (out / name).mkdir(parents=True)
                (out / name / "a").write_bytes(b"1")
            (out / "wondershot_version.txt").write_text(stamp + "\n", encoding="utf-8")
            wonder.assemble(str(out), str(work), str(self.tmp), None, None, None, "direct", direct=self.source(path, out))
            self.assertEqual([(out / name / "a").exists() for name in ("romfs", "dlc")], [kept, kept], stamp)
            self.assertTrue((out / nup.ROMFS_INDEX).is_file())

    def test_only_the_executables_are_extracted(self):
        path = self.tmp / "g.nup"
        standard(path)
        source = self.source(path, self.tmp / "game")
        exefs = Path(source.exefs(str(self.tmp / "work")))
        found = sorted(p.relative_to(self.tmp / "work").as_posix() for p in (self.tmp / "work").rglob("*") if p.is_file())
        self.assertEqual(sorted(p.name for p in exefs.iterdir()), ["main", "main.npdm"])
        self.assertEqual(len(found), 2, found)

    def test_a_nup_inside_the_folder_is_stored_relative_and_survives_a_move(self):
        out = self.tmp / "game folder é"
        (out / "dump").mkdir(parents=True)
        standard(out / "dump" / "g.nup")
        source = self.source(out / "dump" / "g.nup", out)
        source.write(str(out))
        self.assertEqual(source.stored_path(str(out)), "dump/g.nup")
        source.nup.f.close()
        moved = self.tmp / "moved"
        out.rename(moved)
        with nup.IndexedRomfs(str(moved / nup.ROMFS_INDEX)) as game:
            self.assertEqual(game.read("Pack/Packed.pack.zs"), sample(2, 300000))
            self.assertEqual(game.read("Pack/Raw.pack", 69990, 100), sample(1, 70000)[69990:])
            self.assertEqual(game.listdir("Pack"), [("Packed.pack.zs", False), ("Raw.pack", False), ("Shared.pack.zs", False)])
        with nup.IndexedRomfs(str(moved / nup.DLC_INDEX)) as addon:
            self.assertEqual(addon.read("Pack/Shared.pack.zs"), b"the add-on's")

    def test_a_missing_or_replaced_nup_is_said(self):
        out = self.tmp / "game"
        out.mkdir()
        path = self.tmp / "g.nup"
        standard(path)
        source = self.source(path, out)
        source.write(str(out))
        source.nup.f.close()
        standard(path, seed=7)
        with self.assertRaisesRegex(nup.BadIndex, "not the .nup"):
            nup.IndexedRomfs(str(out / nup.ROMFS_INDEX))
        path.unlink()
        with self.assertRaisesRegex(nup.BadIndex, "cannot be opened"):
            nup.IndexedRomfs(str(out / nup.ROMFS_INDEX))

    def test_a_nup_in_a_folder_the_build_replaces_is_refused(self):
        out = self.tmp / "game"
        (out / "romfs").mkdir(parents=True)
        standard(out / "romfs" / "g.nup")
        with self.assertRaises(SystemExit):
            wonder.DirectSource(str(out / "romfs" / "g.nup"), str(out))

    def test_an_extracted_folder_cannot_be_read_directly(self):
        with self.assertRaises(SystemExit):
            wonder.DirectSource(str(self.tmp), str(self.tmp / "game"))

    def test_switch_1_layout_puts_the_add_on_over_the_game(self):
        path = self.tmp / "g.nup"
        base = {"Pack/Shared.pack.zs": (b"switch 1", False)}
        addon = {HEAP: (b"heap", False), "System/AocUpgradeVersion.txt": (b"3", False), "Pack/Shared.pack.zs": (b"switch 2", False)}
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, base), (0x010015100B515001, 0, None, addon)])
        source = self.source(path, self.tmp / "game")
        self.assertIn(HEAP, source.romfs)
        self.assertEqual(source.romfs["Pack/Shared.pack.zs"][1], len(b"switch 2"))

    def test_a_newer_add_on_goes_over_the_game_s_files(self):
        # (the package's own files are game version 1.1.0's, the add-on 1.2.1's: Thai's texts and font are only in the add-on)
        thai = "Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs"
        for have, addon_has, layered in ((b"1", b"3", True), (b"3", b"3", False), (b"3", b"1", False)):
            with self.subTest(have=have, addon=addon_has):
                path = self.tmp / ("g%s%s.nup" % (have.decode(), addon_has.decode()))
                base = {HEAP: (b"heap", False), "System/AocUpgradeVersion.txt": (have, False), "Pack/Shared.pack.zs": (b"old", False),
                        "Pack/Only.pack.zs": (b"only here", False)}
                addon = {HEAP: (b"heap", False), "System/AocUpgradeVersion.txt": (addon_has, False),
                         "Pack/Shared.pack.zs": (b"the newer", False), thai: (b"font", False)}
                write_nup(path, [(0x040015100B514001, 0, {"main": module()}, base), (0x010015100B515001, 0, None, addon)])
                source = self.source(path, self.tmp / "game")
                self.assertEqual(thai in source.romfs, layered)
                self.assertEqual(source.romfs["Pack/Shared.pack.zs"][1], len(b"the newer" if layered else b"old"))
                self.assertIn("Pack/Only.pack.zs", source.romfs)
                self.assertIn(thai, source.dlc)

    def test_without_the_heap_definition_the_build_stops(self):
        path = self.tmp / "g.nup"
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, {"a": (b"1", False)})])
        with self.assertRaises(SystemExit):
            wonder.DirectSource(str(path), str(self.tmp / "game"))


class ExtractBuildTests(Folder):
    """--game-files link or copy from a .nup: the program and the add-on are extracted into the workspace"""

    def test_switch_1_layout_extracts_the_add_on_for_layering(self):
        # (a .nup that keeps the titles apart: the Switch 2 Edition's own files are only in the add-on)
        path = self.tmp / "g.nup"
        base = {"Pack/Shared.pack.zs": (b"switch 1", False), "Stage/Only1.byml.zs": (b"base only", False)}
        addon = {HEAP: (b"heap", False), "System/AocUpgradeVersion.txt": (b"3", False), "Pack/Shared.pack.zs": (b"switch 2", False)}
        write_nup(path, [(0x040015100B514001, 5 << 16, {"main": module()}, base), (0x010015100B515001, 2 << 16, None, addon)])
        dump = Path(wonder.nup_dump(str(path), str(self.tmp / "work")))
        exefs, romfs, dlc = wonder.dump_folders(str(dump))
        self.assertTrue(exefs and romfs and dlc)
        self.assertFalse((dump / "dlc" / "exefs").exists())
        self.assertEqual((dump / "dlc" / "romfs" / "Pack" / "Shared.pack.zs").read_bytes(), b"switch 2")
        self.assertTrue(wonder.needs_layering(romfs, dlc))
        self.assertIsNone(wonder.romfs_boot_error(romfs, dlc))
        wonder.layer_romfs(str(self.tmp / "game" / "romfs"), romfs, dlc, link=False)
        self.assertEqual((self.tmp / "game" / "romfs" / "Pack" / "Shared.pack.zs").read_bytes(), b"switch 2")
        self.assertEqual((self.tmp / "game" / "romfs" / "Stage" / "Only1.byml.zs").read_bytes(), b"base only")

    def test_a_merged_romfs_keeps_the_add_on_beside_it(self):
        path = self.tmp / "g.nup"
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, {HEAP: (b"heap", False), "Pack/Shared.pack.zs": (b"the game's", False)}),
                         (0x010015100B515001, 0, None, {"Pack/Shared.pack.zs": (b"the add-on's", False)})])
        dump = Path(wonder.nup_dump(str(path), str(self.tmp / "work")))
        exefs, romfs, dlc = wonder.dump_folders(str(dump))
        self.assertTrue((Path(romfs) / HEAP).is_file())
        self.assertEqual((Path(dlc) / "Pack" / "Shared.pack.zs").read_bytes(), b"the add-on's")
        self.assertFalse(wonder.needs_layering(romfs, dlc))

    def test_existing_program_only_cache_is_kept_and_not_reused_for_an_add_on(self):
        path = self.tmp / "g.nup"
        addon_file = "Stage/AddonOnly.byml.zs"
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, {HEAP: (b"base heap", False)}),
                         (0x010015100B515001, 0, None, {addon_file: (b"add-on", False)})])
        for layout in ("keyed", "legacy"):
            with self.subTest(layout=layout):
                # Seed a successful program-only extraction using the old Builder command.
                work = self.tmp / layout
                work.mkdir()
                info = path.stat()
                key = repr((os.path.normcase(os.path.realpath(path)), info.st_size, info.st_mtime_ns))
                name = "dump-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
                old = work / (name if layout == "keyed" else "dump")
                subprocess.run(wonder.PY + [str(ROOT / "nx2" / "nup.py"), str(path),
                                           "--extract", str(old), "--title", "wonder"],
                               check=True, capture_output=True)
                _, romfs, dlc = wonder.dump_folders(str(old))
                self.assertFalse(dlc)
                self.assertIsNone(wonder.romfs_boot_error(romfs, dlc))

                new = Path(wonder.nup_dump(str(path), str(work)))
                self.assertNotEqual(old, new)
                self.assertEqual((old / "romfs" / HEAP).read_bytes(), b"base heap")
                self.assertFalse((old / "dlc").exists())
                _, _, new_dlc = wonder.dump_folders(str(new))
                self.assertEqual((Path(new_dlc) / addon_file).read_bytes(), b"add-on")
                with patch.object(wonder, "extract_nup", side_effect=AssertionError("already cached")):
                    self.assertEqual(Path(wonder.nup_dump(str(path), str(work))), new)

    def test_without_an_add_on_only_the_program_is_extracted(self):
        path = self.tmp / "g.nup"
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, {HEAP: (b"heap", False)})])
        self.assertIsNone(wonder.nup_addon_title(str(path)))
        dump = Path(wonder.nup_dump(str(path), str(self.tmp / "work")))
        self.assertFalse((dump / "dlc").exists())

    def test_the_newest_add_on_is_picked_when_the_package_has_two(self):
        path = self.tmp / "g.nup"
        old = {"System/AocUpgradeVersion.txt": (b"2", False)}
        new = {HEAP: (b"heap", False), "System/AocUpgradeVersion.txt": (b"3", False)}
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, {"a": (b"1", False)}),
                         (0x010015100B515001, 1 << 16, None, old), (0x010015100B515001, 2 << 16, None, new)])
        dump = Path(wonder.nup_dump(str(path), str(self.tmp / "work")))
        self.assertEqual((dump / "dlc" / "romfs" / "System" / "AocUpgradeVersion.txt").read_bytes(), b"3")

    def test_without_the_heap_definition_anywhere_the_build_stops(self):
        path = self.tmp / "g.nup"
        write_nup(path, [(0x040015100B514001, 0, {"main": module()}, {"a": (b"1", False)}),
                         (0x010015100B515001, 0, None, {"b": (b"2", False)})])
        with self.assertRaises(SystemExit):
            wonder.nup_dump(str(path), str(self.tmp / "work"))


class RuntimeReaderTests(Folder):
    """host/romfs.c, as the game uses it"""
    @classmethod
    def setUpClass(cls):
        if not shutil.which(CC):
            raise unittest.SkipTest("no C compiler (--cc)")
        cls.build_dir = tempfile.TemporaryDirectory(prefix="romfs-test-")
        out = Path(cls.build_dir.name)
        zs = (ROOT / "host/zs.c").read_text(encoding="utf-8")
        a = zs.index("/* one zstd frame (src, n) decoded into dst")
        (out / "frames.c").write_text('#include <stddef.h>\n#include "zstd.h"\n' + zs[a:zs.index("static uint8_t *read_file", a)],
                                      encoding="utf-8")
        lib = ROOT / "third_party/zstd/lib"
        sources = [ROOT / "tests/romfs_test.c", ROOT / "host/romfs.c", ROOT / "host/romfs_index.c", out / "frames.c"]
        sources += [p for d in ("common", "decompress") for p in sorted((lib / d).glob("*.c"))]
        cls.exe = out / ("romfs_test.exe" if os.name == "nt" else "romfs_test")
        subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-D_FILE_OFFSET_BITS=64", "-DZSTD_DISABLE_ASM",
                        "-I", str(ROOT / "host"), "-I", str(lib), *map(str, sources), "-o", str(cls.exe), "-lpthread",
                        *(["-static"] if os.name == "nt" else [])], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build_dir.cleanup()

    def setUp(self):
        super().setUp()
        self.out = self.tmp / "game é"
        self.out.mkdir()
        standard(self.out / "g.nup")
        source = wonder.DirectSource(str(self.out / "g.nup"), str(self.out))
        source.write(str(self.out))
        source.nup.f.close()

    def start(self):
        p = subprocess.Popen([str(self.exe), "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             cwd=str(ROOT))   # (not the game folder: the .nup is found from the index's folder)

        def stop():
            p.stdin.close()
            p.wait(10)
            p.stdout.close()
        self.addCleanup(stop)
        return p

    def ask(self, p, *fields):
        p.stdin.write("\t".join(map(str, fields)).encode("utf-8") + b"\n")
        p.stdin.flush()
        return p.stdout.readline().decode("utf-8").rstrip("\n")

    def mount(self, p):
        root = str(self.out)
        self.assertEqual(self.ask(p, "M", root + "/romfs", root + "/" + nup.ROMFS_INDEX), "ok")
        self.assertEqual(self.ask(p, "M", root + "/dlc", root + "/" + nup.DLC_INDEX), "ok")
        return root

    def read(self, p, path, off, n):
        got = int(self.ask(p, "R", path, off, n))
        return p.stdout.read(got) if got > 0 else (b"" if got == 0 else None)

    def test_stat_list_and_reads(self):
        p = self.start()
        root = self.mount(p)
        romfs = root + "/romfs"
        for rel, (data, packed) in GAME.items():
            with self.subTest(rel=rel):
                self.assertEqual(self.ask(p, "S", romfs + "/" + rel), "1 %d" % len(data))
                self.assertEqual(self.read(p, romfs + "/" + rel, 0, len(data) + 10), data)
                self.assertEqual(self.read(p, romfs + "/" + rel, len(data) // 3, 101), data[len(data) // 3:][:101])
                self.assertEqual(self.read(p, romfs + "/" + rel, len(data), 8), b"")
                got, size = map(int, self.ask(p, "H", romfs + "/" + rel, 18).split())
                self.assertEqual((p.stdout.read(got), size), (data[:18], len(data)))
        self.assertEqual(self.ask(p, "S", romfs), "2 0")
        self.assertEqual(self.ask(p, "S", romfs + "/Voice/Resource//EUpt"), "2 0")   # (the game doubles a slash)
        self.assertEqual(self.ask(p, "S", romfs + "\\Pack\\Raw.pack"), "1 70000")
        self.assertEqual(self.ask(p, "S", romfs + "/Pack/None"), "0 0")
        self.assertEqual(self.ask(p, "S", romfs + "x/Pack/Raw.pack"), "0 0")
        if os.name == "nt":   # (as an NTFS folder answers)
            self.assertEqual(self.ask(p, "S", romfs + "/pack/RAW.PACK"), "1 70000")
        self.assertEqual(self.ask(p, "L", romfs + "/Pack"), "3")
        names = [p.stdout.readline().decode().split("\t")[0] for _ in range(3)]
        self.assertEqual(names, ["Packed.pack.zs", "Raw.pack", "Shared.pack.zs"])
        self.assertEqual(self.ask(p, "L", romfs + "/Pack/Raw.pack"), "-1")
        shared = "/Pack/Shared.pack.zs"
        self.assertEqual(self.read(p, root + "/dlc" + shared, 0, 100), b"the add-on's")
        self.assertEqual(self.read(p, romfs + shared, 0, 100), b"the game's")

    def refusal(self):
        p = self.start()
        root = str(self.out)
        first = self.ask(p, "M", root + "/romfs", root + "/" + nup.ROMFS_INDEX)
        lines = [first]
        while lines[-1] != ".":
            lines.append(p.stdout.readline().decode("utf-8").rstrip("\n"))
        return "\n".join(lines)

    def test_a_replaced_nup_is_refused(self):
        standard(self.out / "g.nup", seed=3)
        why = self.refusal()
        self.assertIn("nup_replaced", why)
        self.assertIn("g.nup", why)

    def test_a_missing_nup_is_refused(self):
        (self.out / "g.nup").unlink()
        why = self.refusal()
        self.assertIn("nup_missing", why)
        self.assertIn("Relink", why)   # (the Builder chooses the .nup again: the game is not built again)

    def test_a_damaged_index_is_refused(self):
        index = self.out / nup.ROMFS_INDEX
        index.write_bytes(index.read_bytes()[:-5])
        self.assertIn("romfs_index_bad", self.refusal())

    def test_the_nup_is_not_written(self):
        before = (self.out / "g.nup").stat().st_mtime_ns, (self.out / "g.nup").read_bytes()
        p = self.start()
        root = self.mount(p)
        self.read(p, root + "/romfs/Pack/Raw.pack", 0, 100)
        self.assertEqual(((self.out / "g.nup").stat().st_mtime_ns, (self.out / "g.nup").read_bytes()), before)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cc")
    parser.add_argument("--keep", help="build the C test program and copy it here")
    args, rest = parser.parse_known_args()
    CC = args.cc or CC
    if args.keep:
        RuntimeReaderTests.setUpClass()
        shutil.copy2(RuntimeReaderTests.exe, args.keep)
        RuntimeReaderTests.tearDownClass()
        sys.exit(0)
    unittest.main(argv=[sys.argv[0], *rest])
