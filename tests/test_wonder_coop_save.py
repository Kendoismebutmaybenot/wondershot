"""Online co-op's saves (host/wonder_coop_save.c): a session's save folder is its own, names from another PC cannot lead out of
it, and the host's own save is only written after a copy of it is kept and never over a change of something else's. No game."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

TEST = r'''
#include "host/wonder_coop_save.c"
int main(int argc, char **argv) {
    static uint8_t blob[WCS_BLOB_MAX];
    if (argc == 4 && !strcmp(argv[1], "pack")) {
        const unsigned n = wcs_pack(argv[2], blob, sizeof blob);
        FILE *f = fopen(argv[3], "wb");
        fwrite(blob, 1, n, f), fclose(f);
        return n ? 0 : 1;
    }
    if (argc == 4 && !strcmp(argv[1], "unpack")) {
        FILE *f = fopen(argv[3], "rb");
        const unsigned n = (unsigned)fread(blob, 1, sizeof blob, f);
        fclose(f);
        return !wcs_unpack(argv[2], blob, n);
    }
    if (argc == 6 && !strcmp(argv[1], "back")) {   /* session own before began-from */
        const char *why;
        uint64_t known = wcs_sum(argv[5]);
        const int ok = wcs_give_back(argv[2], argv[3], argv[4], &known, &why);
        puts(why);
        return !ok;
    }
    return 9;
}
'''


def entry(name, data):
    return name.encode().ljust(48, b"\0") + len(data).to_bytes(4, "little") + data


class CoopSave(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        source, cls.exe = Path(cls.tmp.name, "t.c"), Path(cls.tmp.name, "t.exe")
        source.write_text(TEST)
        subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", "-I", str(ROOT), str(source), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=self.tmp.name))

    def run_it(self, *args):
        return subprocess.run([str(self.exe), *map(str, args)], capture_output=True, text=True, cwd=self.dir)

    def folder(self, name, **files):
        d = self.dir / name
        d.mkdir()
        for k, v in files.items():
            (d / (k + ".sav")).write_bytes(v)
        return d

    def content(self, d):
        return {p.name: p.read_bytes() for p in d.iterdir()} if d.exists() else {}

    def test_a_session_gets_the_hosts_save_and_only_that(self):
        host = self.folder("host", game_data=b"host" * 9000, option_data=b"")
        session = self.folder("session", game_data=b"old", stale=b"old")
        self.assertEqual(self.run_it("pack", host, self.dir / "blob").returncode, 0)
        self.assertEqual(self.run_it("unpack", session, self.dir / "blob").returncode, 0)
        self.assertEqual(self.content(session), self.content(host))

    def test_names_and_sizes_from_another_pc_cannot_do_harm(self):
        session = self.folder("session", game_data=b"kept")
        own = self.folder("own", game_data=b"guest")
        good = entry("game_data.sav", b"x")
        for bad in ("../own/game_data.sav", "..\\own\\game_data.sav", "/a.sav", "c:a.sav", "A.sav", ".sav", "game_data.exe", "a.b.sav"):
            (self.dir / "blob").write_bytes(b"\x02" + good + entry(bad, b"evil"))
            self.assertEqual(self.run_it("unpack", session, self.dir / "blob").returncode, 1, bad)
        for blob in (b"", b"\0", b"\x01", b"\x02" + good, b"\x01" + good + b"x", b"\x11" + good * 17,
                     b"\x01" + good[:48] + b"\xff\xff\xff\xff" + b"x", b"\x01" + b"a" * 48 + b"\0\0\0\0"):
            (self.dir / "blob").write_bytes(blob)
            self.assertEqual(self.run_it("unpack", session, self.dir / "blob").returncode, 1, blob[:60])
        self.assertEqual(self.content(own), {"game_data.sav": b"guest"})
        self.assertEqual(self.content(session), {"game_data.sav": b"kept"})   # (nothing written of a bad one)

    def test_the_hosts_save_is_copied_before_it_is_written(self):
        began = self.folder("began", game_data=b"1", option_data=b"o")
        own = self.folder("own", game_data=b"1", option_data=b"o")
        session = self.folder("session", game_data=b"2", option_data=b"o")
        self.assertEqual(self.run_it("back", session, own, self.dir / "before", began).returncode, 0)
        self.assertEqual(self.content(own), self.content(session))
        self.assertEqual(self.content(self.dir / "before"), self.content(began))
        (session / "game_data.sav").write_bytes(b"3")   # (a later save keeps the first copy)
        self.assertEqual(self.run_it("back", session, own, self.dir / "before", own).returncode, 0)
        self.assertEqual(self.content(own)["game_data.sav"], b"3")
        self.assertEqual(self.content(self.dir / "before"), self.content(began))

    def test_a_save_changed_by_something_else_is_left_alone(self):
        began = self.folder("began", game_data=b"1")
        own = self.folder("own", game_data=b"played elsewhere")
        session = self.folder("session", game_data=b"2")
        self.assertEqual(self.run_it("back", session, own, self.dir / "before", began).returncode, 1)
        self.assertEqual(self.content(own), {"game_data.sav": b"played elsewhere"})

    def test_without_a_copy_nothing_is_written(self):
        began, own = self.folder("began", game_data=b"1"), self.folder("own", game_data=b"1")
        session = self.folder("session", game_data=b"2")
        (self.dir / "before").write_bytes(b"a file is in the way")
        self.assertEqual(self.run_it("back", session, own, self.dir / "before", began).returncode, 1)
        self.assertEqual(self.content(own), {"game_data.sav": b"1"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=CC)
    a, rest = ap.parse_known_args()
    CC = a.cc
    unittest.main(argv=[sys.argv[0], *rest])
