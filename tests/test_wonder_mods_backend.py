"""Game-free mod manager tests. Network traffic stays on loopback."""
import contextlib
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import mod_archive as archive  # noqa: E402
import mod_gamebanana as gb  # noqa: E402
import mod_store as store  # noqa: E402
from mod_archive import ModError  # noqa: E402
import wonder_mods  # noqa: E402


def fixture(src, dst, install, progress):
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return dict(status="ready", origin="unknown", online="gameplay", summary="test", converted=0,
                copied=1, skipped=0, items=[])


class Temp(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.game = self.root/"game"
        self.game.mkdir()
        self.src = self.root/"source"
        self.src.mkdir()
        self.cache = self.root/"cache"
        self.cache.mkdir()
        self.state = self.game/"mods.json"
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HOS_OPTIONS_FILE", None)

    def cli(self, *args, status=0):
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", ROOT/"nx2/wonder_mods.py",
                               "--cache", self.cache, *args, "--install", self.game], capture_output=True)
        self.assertEqual(proc.returncode, status, proc.stdout+proc.stderr)
        return [json.loads(line) for line in proc.stdout.splitlines()][-1]

    def install(self, name, variant=None):
        with store.Store(self.game).session() as db, patch("mod_convert.convert", fixture):
            return db.install_mod(self.src, self.cache, dict(name=name), variant, lambda *args: None)


class ArchiveTests(Temp):
    def test_zip(self):
        src = self.root/"zip"
        dst = self.root/"out"
        for bad in ("../x", "dir/../../x", "x//x", "a/./b", "/x", "\\\\share\\x", "C:/x", "x:y", "x\\..\\b",
                    "CON", "aux .txt", "NUL.txt", "COM¹", "lpt1.ini", "f.", "f ", "a/"*41+"x", "GOOD", "good/x"):
            with self.subTest(bad=bad), zipfile.ZipFile(src, "w") as z:
                z.writestr("good", "ok")
                z.writestr(bad, "bad")
            with self.assertRaises(ModError):
                archive.extract(src, dst)
            self.assertFalse(dst.exists())
        with self.assertRaises(ModError):
            archive.parts("x\0y")
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFSOCK):
            with zipfile.ZipFile(src, "w") as z:
                f = zipfile.ZipInfo("test")
                f.external_attr = mode << 16
                z.writestr(f, "bad")
            with self.assertRaises(ModError):
                archive.extract(src, dst)
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("青/romfs/é", b"ok")
            for name in ("a.exe", "x.DLL", "subsdk1", "a.so", "a.nro", "a.bat", "a.ps1", "a.sh", "inner.zip"):
                z.writestr("romfs/"+name, "bad")
        self.assertEqual(len(archive.extract(src, dst)), 9)
        self.assertEqual((dst/"青/romfs/é").read_bytes(), b"ok")
        self.assertFalse((dst/"romfs").exists())

    def test_limits_and_external_links(self):
        for key in ("MAX_COUNT", "MAX_FILE", "MAX_TOTAL", "MAX_RATIO"):
            with patch.object(archive, key, 1), patch.object(archive, "SMALL", 0), self.assertRaises(ModError):
                archive.manifest([("a", False, 2, None), ("b", False, 1, None)], 1)
        for attr in ("Symbolic Link = target", "Hard Link = target", "Attributes = A lrwxrwxrwx",
                     "Attributes = A crw-r--r--", "Alternate Stream = +"):
            with patch.object(archive, "find_7zip", return_value="7zz"), patch.object(
                    archive, "listing", return_value="Path = x\nSize = 1\n"+attr), self.assertRaises(ModError):
                list(archive.external("a", "7z"))

    def test_bundled_7zip(self):
        """The Builder's own 7-Zip is where the mod manager looks, and in a folder that released Builders' updaters accept"""
        import builder_manifest
        sys.path.insert(0, str(ROOT/"scripts"))
        import seven_zip
        with patch.object(seven_zip, "files", lambda system, cache: {n: b"x" for n in seven_zip.RELEASES[system][3]}):
            out = seven_zip.install(self.root/"tools", "windows" if os.name == "nt" else "linux", self.root)
        with patch.object(archive, "__file__", str(self.root/"tools/nx2/mod_archive.py")):
            self.assertEqual(Path(archive.find_7zip()).parent, out.resolve())
        for f in out.iterdir():
            self.assertTrue(builder_manifest.owned(f.relative_to(self.root).as_posix()))

    def test_7z(self):
        try:
            tool = archive.find_7zip()
        except ModError:
            self.skipTest("7-Zip unavailable")
        if "tar" in tool:
            self.skipTest("7-Zip unavailable")
        (self.src/"青.txt").write_bytes(b"abc")
        (self.src/"b").write_bytes(b"hello")
        src = self.root/"a.7z"
        subprocess.run([tool, "a", src, "."], cwd=self.src, stdout=subprocess.DEVNULL, check=True)
        archive.extract(src, self.root/"out")
        self.assertEqual((self.root/"out/青.txt").read_bytes(), b"abc")

    def test_powershell_zip(self):
        file = self.root/"a.zip"
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("Mod/romfs/UI/a.bin", bytes(284328))   # (packs far below a 500th)
        data = file.read_bytes().replace(b"Mod/romfs/UI/a.bin", b"Mod\\romfs\\UI\\a.bin")
        file.write_bytes(data)
        archive.extract(file, self.root/"out")
        self.assertEqual((self.root/"out/Mod/romfs/UI/a.bin").stat().st_size, 284328)
        file.write_bytes(data.replace(b"Mod\\romfs", b"..\\\\romfs"[:9]))
        with self.assertRaises(ModError):
            archive.extract(file, self.root/"out2")

    def test_links(self):
        target = self.game/"mods"
        try:
            target.symlink_to(self.src, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        with self.assertRaises(ModError), store.Store(self.game).session():
            pass


class StoreTests(Temp):
    def setUp(self):
        super().setUp()
        self.file = self.src/"Model/青"
        self.file.parent.mkdir()
        self.file.write_bytes(b"before")

    def test_variants(self):
        path = self.src/"other/atmosphere/contents/010015100B514000/romfs/Pack/file"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"other")
        self.assertEqual(len(self.install("a")["options"]), 2)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.install("a", "1,2")["mod"]["files"], 2)
        self.assertEqual(self.cli("list")["mods"][0]["name"], "a")
        self.assertEqual(self.cli("unknown", status=1)["code"], "usage")

    def test_loose_files(self):
        """A download with the bare files: their endings say where they belong. Only without any folder of the game's"""
        root = self.root/"loose"
        for name in ("Red/PlayerA.bfres.zs", "Red/notes.txt", "Blue/PlayerA.bfres.zs", "Blue/A_Course.bcett.byml.zs",
                     "Blue/Menu.Nin_NX_NVN.blarc.zs", "New.pack.zs", "__MACOSX/PlayerB.bfres.zs", "save.sav"):
            (root/name).parent.mkdir(parents=True, exist_ok=True)
            (root/name).write_bytes(b"x")
        self.assertEqual([(n, [t for _, t in f]) for n, f in store.variants(root)], [
            ("Blue", ["romfs/BancMapUnit/A_Course.bcett.byml.zs", "romfs/Layout/Menu.Nin_NX_NVN.blarc.zs", "romfs/Model/PlayerA.bfres.zs"]),
            ("Red", ["romfs/Model/PlayerA.bfres.zs"])])
        (root/"romfs/Model").mkdir(parents=True)
        (root/"romfs/Model/PlayerC.bfres.zs").write_bytes(b"x")
        self.assertEqual([[t for _, t in f] for _, f in store.variants(root)], [["romfs/Model/PlayerC.bfres.zs"]])

    def test_partial(self):
        (self.src/"bad.exe").write_bytes(b"ignore")
        self.assertEqual(self.install("a")["mod"]["status"], "ready")
        (self.src/"exefs").mkdir()
        (self.src/"exefs/subsdk9").write_bytes(b"code")
        mod = self.install("a")["mod"]
        self.assertEqual(mod["status"], "partial")
        self.assertEqual(mod["report"]["skipped"], 2)
        self.assertFalse(mod["enabled"])

    def test_mergeable(self):
        table = self.src/"System/Resource/ResourceSizeTable.Product.120.rsizetable.zs"
        table.parent.mkdir(parents=True)
        table.touch()
        self.install("a")
        self.install("b")
        self.assertEqual(self.cli("list")["conflicts"][0]["files"], 1)

    def test_order(self):
        a, b, c = [self.install(name)["mod"]["id"] for name in "abc"]
        self.assertEqual(self.cli("list")["conflicts"][0]["winner"], c)
        self.assertEqual(self.cli("move", "--mod", a, "--to", "2")["conflicts"][0]["winner"], a)
        self.assertEqual(self.cli("prefer", "--mod", b, "--over", a)["conflicts"][0]["winner"], b)
        self.cli("disable", "--mod", b)
        result = self.install("b")["mod"]
        self.assertFalse(result["enabled"])
        self.assertEqual(result["order"], 2)
        self.assertEqual(self.cli("disable", "--mod", a)["conflicts"], [])
        self.assertEqual(self.cli("enable", "--mod", b)["conflicts"][0]["winner"], b)
        for mid in (a, b, c):
            self.cli("remove", "--mod", mid)
        self.assertFalse((self.game/"mods").exists())
        self.assertEqual(list(self.game.iterdir()), [])

    def place(self, **meta):
        """Installs the source folder as this download; its folder"""
        replace, current = meta.pop("replace", None), meta.pop("current", ())
        with store.Store(self.game).session() as db, patch("mod_convert.convert", fixture):
            return db.install_mod(self.src, self.cache, dict(meta), None, lambda *args: None, replace, current)["mod"]["id"][6:]

    def test_places(self):
        self.assertEqual([self.place(name="romfs", source=x) for x in "aba"], ["Mod romfs", "Mod romfs (2)", "Mod romfs"])
        (self.game/"mods/Mod hand/romfs").mkdir(parents=True)
        self.assertEqual(self.place(name="hand", source="a"), "Mod hand (2)")   # (the player's own folder stays)
        # parts of one page side by side; the same file, its next version by Update, and what took a removed file's place replace
        luigi, peach = dict(name="L", gb_id=7, gb_file=1, gb_name="luigi_1a2b3.rar"), dict(name="P", gb_id=7, gb_file=2, gb_name="peach_00000.rar")
        self.assertEqual([self.place(**m, current=[1, 2]) for m in (luigi, peach, luigi)], ["gb-7", "gb-7 (2)", "gb-7"])
        newer = dict(name="L", gb_id=7, gb_file=3, gb_name="luigi_v2_44444.rar")
        self.assertEqual(self.place(**newer, current=[1, 2, 3], replace="local/gb-7"), "gb-7")
        self.assertEqual(self.place(name="P", gb_id=7, gb_file=4, gb_name="peach_11111.rar", current=[3, 4]), "gb-7 (2)")

    def test_updates(self):
        def file(fid, name, added):
            return dict(id=fid, name=name, added=added, clean=True)
        mine = dict(gb_id=1, gb_file=1, gb_name="luigi_1a2b3.rar", file_date=5)
        files = [file(1, "luigi_1a2b3.rar", 5), file(2, "nabbit_11111.rar", 9)]
        self.assertIsNone(gb.update_for(mine, dict(version="", files=files)))
        self.assertEqual(gb.update_for(mine, dict(version="", files=[*files, file(3, "Luigi_v1.2_22222.zip", 8)]))["file"], 3)
        self.assertEqual(gb.update_for(mine, dict(version="", files=files[1:]))["file"], 2)   # (the only file left)
        for gid in (1, 2):
            self.place(name="x", gb_id=gid, gb_file=1, gb_name="a.zip", current=[1])

        def info(_, mid):
            if mid == 1:
                raise ModError("notfound", "gone")
            return dict(version="2", files=[file(5, "a_33333.zip", 9)])
        with patch.object(gb.Client, "info", info):
            result = wonder_mods.run(wonder_mods.arguments(["updates", "--install", str(self.game), "--cache", str(self.cache)]))
        self.assertEqual([bool(m["update"]) for m in result["mods"]], [False, True])

    def test_own_folders(self):
        """The player's own folders may hold links, and files nobody can read"""
        romfs = self.game/"mods/Hand/romfs/UI"
        romfs.mkdir(parents=True)
        (self.root/"outside.zs").write_bytes(b"\x28\xb5\x2f\xfdjunk")
        os.link(self.root/"outside.zs", romfs/"n.bin.zs")
        (self.src/"UI").mkdir()
        (self.src/"UI/n.bin.zs").write_bytes(b"\x28\xb5\x2f\xfdjunk")
        import mod_convert
        import mod_formats

        def damaged(*args):
            raise mod_formats.FormatError("damaged")
        with patch.object(mod_convert, "Game", lambda install: contextlib.nullcontext()), patch.object(mod_convert, "combine", damaged):
            self.install("a")
            with store.Store(self.game).session() as db:
                db.combine()
                self.assertEqual(db.listing()["conflicts"][0]["files"], 1)
        self.cli("disable", "--mod", "local/Hand")
        self.assertTrue((self.root/"outside.zs").is_file())

    def test_newer_game(self):
        """The game folder built again with a newer add-on: the installed mods' files, and those of several mods together, by its names"""
        import mod_convert
        import mod_formats as formats
        import mod_merge
        from test_wonder_game_names import numbered, write
        old, new = "RSDB/A.Product.110.byml.zs", "RSDB/A.Product.121.byml.zs"
        table = "System/Resource/ResourceSizeTable.Product.%s.Nin_Ounce_NVN2.rsizetable.zs"

        sizes = mod_convert.Sizes.table({zlib.crc32(b"RSDB/A.Product.%d.byml" % n): 300 for n in (110, 121)})

        def data(**values):
            return formats.byml_write(7, dict(One=1, Two=2) | values)
        write(self.game/"romfs", {old: data(), table % "110": sizes} | numbered("110", {"RSDB/A.Product.byml": "110"}))
        for name, values in (("a", dict(One="x" * 3000)), ("b", dict(Two=9))):
            shutil.rmtree(self.src)
            write(self.src, {old: data(**values)})
            self.install(name)
        (self.game/"mods/Hand/romfs/RSDB").mkdir(parents=True)
        (self.game/"mods/Hand/romfs"/old).write_bytes(b"the player's own")
        self.cli("disable", "--mod", "local/Hand")

        def files(folder):
            return {p.relative_to(folder/"romfs").as_posix() for p in (folder/"romfs").rglob("*") if p.is_file()}
        both = self.game/"mods/.combined"
        self.cli("list")
        self.assertEqual(files(both), {old, table % "110"})
        write(self.game/"romfs", {new: data(Three=3), table % "121": sizes} | numbered("121", {"RSDB/A.Product.byml": "121"}))
        ref = mod_merge.Reference()   # (what the one in the repository has of two versions: scripts/wonder_mod_reference.py --add)
        mod_convert.compare(ref, data(), data(Three=3), "RSDB/A.Product.byml")
        with patch.object(mod_convert, "load_reference", lambda: ref), store.Store(self.game).session() as db:
            db.renumber()
            db.combine()
            self.assertEqual([m["status"] for m in db.listing()["mods"]][:2], ["ready", "ready"])
        for mod in ("a", "b"):
            self.assertIn(new, files(self.game/"mods"/("Mod " + mod)))
            self.assertNotIn(old, files(self.game/"mods"/("Mod " + mod)))
        self.assertEqual(files(both), {new, table % "121"})
        self.assertEqual(formats.byml_read(formats.unpack((both/"romfs"/new).read_bytes()))[1], dict(One="x" * 3000, Two=9, Three=3))
        self.assertEqual((self.game/"mods/Hand/romfs"/old).read_bytes(), b"the player's own")

    def test_cache(self):
        old, new = self.cache/"tmpold", self.cache/"tmpnew"
        for d in (old, new):
            d.mkdir()
        os.utime(old, (0, 0))
        self.install("a")
        self.assertEqual((old.exists(), new.exists()), (False, True))

    def test_lock_and_race(self):
        with store.Store(self.game).session():
            waiting = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", ROOT/"nx2/wonder_mods.py", "--cache", self.cache,
                                        "list", "--install", self.game], stdout=subprocess.PIPE, env={**os.environ, "WONDERSHOT_LOCK_WAIT": "30"})
            time.sleep(1)
        self.assertEqual(json.loads(waiting.communicate(timeout=30)[0])["event"], "installed_list")   # (it waited for its turn)
        os.environ["WONDERSHOT_LOCK_WAIT"] = "0.1"
        with store.Store(self.game).session() as db:
            self.assertEqual(self.cli("import", "--path", self.src, status=1)["code"], "busy")
            self.state.write_bytes(b'{"modified":true}')
            with self.assertRaises(ModError):
                db.unchanged()
        self.assertEqual(self.state.read_bytes(), b'{"modified":true}')

    def test_rollback_and_restart(self):
        mid = self.install("a")["mod"]["id"]
        path = self.game/"mods"/mid[6:]
        self.file.write_bytes(b"after")
        real = store.atomic

        def fail(path, *args):
            if path == self.state:
                raise OSError("interrupted")
            return real(path, *args)
        with patch.object(store, "atomic", fail), self.assertRaises(OSError):
            self.install("a")
        self.assertEqual((path/"romfs/Model/青").read_bytes(), b"before")
        tx = self.game/"mods/.wondershot-transaction"
        tx.mkdir()
        (tx/"journal").write_text(json.dumps(dict(folder=mid[6:], state=str(self.state), after="different",
                                                  install=True, replace=True)))
        path.rename(tx/"old")
        path.mkdir()
        self.assertEqual(self.cli("list")["mods"][0]["id"], mid)
        self.assertEqual((path/"romfs/Model/青").read_bytes(), b"before")
        self.assertFalse(tx.exists())

    def test_killed_install(self):
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, 'nx2')
import mod_store as store
game, src = map(Path, sys.argv[1:])
real = store.atomic
def stop(path, *args):
    if path == game/'mods.json':
        os._exit(77)
    real(path, *args)
with store.Store(game).session() as db:
    db.entries.append(store.entry('local/test', False))
    store.atomic = stop
    db.publish(game/'mods/test', src)
"""
        (self.src/"romfs").mkdir()
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", script, self.game, self.src], cwd=ROOT)
        self.assertEqual(proc.returncode, 77)
        self.assertEqual(self.cli("list")["mods"], [])
        self.assertEqual(list(self.game.iterdir()), [])
        self.assertFalse(self.state.exists())

    def test_relabel(self):
        """A mod installed under older rules of what counts as looks is looked at again, once, and not while the game runs"""
        import mod_convert
        self.install("Skin")
        mod = next((self.game/"mods").glob("*/"+store.META)).parent
        meta = json.loads((mod/store.META).read_bytes())
        self.assertEqual(meta.pop("looks_rules"), mod_convert.LOOKS_RULES)
        (mod/store.META).write_text(json.dumps(meta), "utf-8")
        name = next(p for p in (mod/"romfs").rglob("*") if p.is_file()).relative_to(mod/"romfs").as_posix()

        def online():
            with store.Store(self.game).session() as db:
                db.relabel()
                return db.listing()["mods"][0]["online"]
        with patch("mod_convert.relabel", return_value=([name], "cosmetic")) as looked:
            with patch.object(store, "idle", side_effect=ModError("busy", "The game runs.")):
                self.assertEqual(online(), "gameplay")
            self.assertEqual(looked.call_count, 0)
            self.assertEqual((online(), online()), ("cosmetic", "cosmetic"))
            self.assertEqual(looked.call_count, 1)
        self.assertEqual((mod/mod_convert.LOOKS_LIST).read_text("utf-8"), name+"\n")

    def test_judge(self):
        """A mod put into the folder by hand is looked at once, again when a file of it changes, and forgotten when it is gone"""
        self.install("Skin")
        file = self.game/"mods/By hand/romfs/Model/A.bntx.zs"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"one")

        def online():
            with store.Store(self.game).session() as db:
                db.judge()
                return {m["id"]: m["online"] for m in db.listing()["mods"]}.get("local/By hand")
        with patch("mod_convert.by_hand", side_effect=lambda paths, install: dict.fromkeys(paths, "cosmetic")) as looked, \
                patch("game_names.of", return_value=SimpleNamespace(sizes="table")):
            self.assertEqual((online(), online()), ("cosmetic", "cosmetic"))
            self.assertEqual([p.name for p in looked.call_args[0][0]], ["By hand"])
            self.assertEqual(looked.call_count, 1)
            file.write_bytes(b"other")
            looked.side_effect = lambda paths, install: dict.fromkeys(paths, "gameplay")
            self.assertEqual((online(), looked.call_count), ("gameplay", 2))
            shutil.rmtree(self.game/"mods/By hand")
            self.assertIsNone(online())
        self.assertEqual(json.loads((self.game/"mods/.wondershot-looks.json").read_bytes()), {})

    def test_game_busy(self):
        cc = shutil.which("clang") or shutil.which("gcc")
        if not cc:
            self.skipTest("No C compiler")
        code = self.root/"wait.c"
        code.write_text('#include <stdio.h>\nint main(void) { return getchar(); }')
        helper = self.game/("wonder.exe" if os.name == "nt" else "wonder")
        subprocess.run([cc, code, "-o", helper], check=True)
        with subprocess.Popen([helper], stdin=subprocess.PIPE) as child:
            try:
                with self.assertRaises(ModError):
                    store.idle(self.game)
            finally:
                child.communicate(b"x", timeout=5)
        store.idle(self.game)

    def test_state(self):
        state = self.root/"mods.json"
        (self.game/"modcache").mkdir()
        (self.game/"modcache/mods_json.txt").write_bytes(str(state).encode())
        state.write_bytes(b'{"mods":[{"id":"local/Mod a","custom":9}],"cheats":{"x":true,"x":false},"n":1e999}')
        self.install("a")
        self.cli("disable", "--mod", "local/Mod a")
        self.assertFalse(self.state.exists())
        for chunk in (b'"custom":9', b'"x":true,"x":false', b'"n":1e999', b'"enabled":false'):
            self.assertIn(chunk, state.read_bytes())
        cc = shutil.which("clang") or shutil.which("gcc")
        if cc:
            code = self.root/"check.c"
            code.write_text(r'''
#include <stdio.h>
#include "mods_list.h"
int main(void) {
    static char buf[MODS_LIST_MAX];
    ModsList list;
    const char *why;
    size_t n = fread(buf, 1, sizeof buf, stdin);
    if (!mods_list_parse(&list, buf, n, &why)) return 1;
    char *out = mods_list_write(&list, &n);
    fwrite(out, 1, n, stdout);
    return 0;
}
''')
            exe = self.root/"check.exe"
            subprocess.run([cc, "-I", ROOT/"host", code, ROOT/"host/mods_list.c", "-o", exe], check=True)
            written = subprocess.check_output([exe], input=state.read_bytes())
            self.assertEqual(store.host.parse_list(written), [("local/Mod a", False)])
            self.assertEqual(written.count(b'"x"'), 2)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        self.server.hits.append(path)
        if path == "/missing":
            self.send_error(404)
            return
        if path == "/retry" and self.server.hits.count(path) == 1:
            self.send_error(500)
            return
        if path == "/timeout":
            time.sleep(0.2)
            return
        if path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "https://invalid.example/x")
            self.end_headers()
            return
        data = b"ok"
        mod = dict(_idRow=1, _sName="Example", _aGame={"_idRow": gb.GAME}, _tsDateAdded=1,
                   _aRootCategory={"_idRow": 123, "_sName": "Test"})
        if path == "/Mod/Index":
            data = json.dumps(dict(_aMetadata={"_nRecordCount": 1}, _aRecords=[mod])).encode()
        if path == "/Mod/1/ProfilePage":
            mod["_aFiles"] = [dict(_idRow=2, _sFile="f", _nFilesize=2, _tsDateAdded=1,
                                   _sMd5Checksum=hashlib.md5(b"ok").hexdigest(), _sAvState="done",
                                   _sAvResult="clean", _sDownloadUrl=self.server.base+"/file")]
            data = json.dumps(mod).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(3 if path == "/cut" else len(data)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(data)


class NetworkTests(Temp):
    def test_client(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.hits = []
        server.base = os.environ["WONDERSHOT_TEST_API"] = "http://127.0.0.1:"+str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        client = gb.Client(self.cache)
        self.assertEqual(self.cli("browse", "--search", "EXA")["total"], 1)
        self.assertEqual(client.categories()[0]["count"], 1)
        with self.assertRaises(ModError):
            client.fetch("https://images.gamebanana.com.example.invalid/bad.png", "image")
        self.assertEqual(server.hits.count("/Mod/Index"), 1)
        self.assertEqual(client.download(1, 2, None)[0].read_bytes(), b"ok")
        installed = dict(gb_id=1, gb_file=1, file_date=0)
        update = gb.update_for(installed, client.info(1))
        self.assertEqual(update["file"], 2)
        installed["gb_file"] = 2
        self.assertIsNone(gb.update_for(installed, client.info(1)))
        with patch.object(gb, "TIMEOUT", .1):
            for name, code in (("missing", "notfound"), ("cut", "network"), ("redirect", "unsafe"),
                               ("timeout", "network"), ("wrong", "unsafe"), ("retry", None)):
                url = server.base+"/"+name
                md5 = hashlib.md5(b"no" if name == "wrong" else b"ok").hexdigest()
                if code:
                    with self.assertRaises(ModError) as err:
                        client.fetch(url, "file", 2, md5)
                    self.assertEqual(err.exception.code, code)
                else:
                    self.assertEqual(client.fetch(url, "file", 2, md5).read_bytes(), b"ok")


if __name__ == "__main__":
    unittest.main()
