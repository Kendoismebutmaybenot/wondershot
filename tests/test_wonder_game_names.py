"""Which numbered files a copy of the game opens (nx2/game_names.py), from made-up address tables. No game data."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import game_names as names  # noqa: E402
import mod_formats as formats  # noqa: E402

RUN_ALL_MODULES = ["zstandard"]


def address_table(entries):
    """A big-endian BYML of one dictionary of texts, as the game's"""
    keys, values = sorted(entries), sorted(set(entries.values()))

    def texts(one):
        blobs, at, starts = [t.encode() + b"\0" for t in one], 4 + 4 * (len(one) + 1), []
        for b in blobs:
            starts.append(at)
            at += len(b)
        out = struct.pack(">%dI" % (len(one) + 2), 0xC2 << 24 | len(one), *starts, at) + b"".join(blobs)
        return out + bytes(-len(out) % 4)
    a, b = texts(keys), texts(values)
    root = struct.pack(">I", 0xC1 << 24 | len(keys)) + b"".join(
        struct.pack(">II", i << 8 | 0xA0, values.index(entries[k])) for i, k in enumerate(keys))
    return struct.pack(">2sHIII", b"BY", 7, 16, 16 + len(a), 16 + len(a) + len(b)) + a + b + root


def numbered(number, entries):
    """{path: content} of what says that a game has this number and opens entries {a name without number: the number}"""
    table = {n: n.replace(".Product", ".Product." + v) for n, v in entries.items()}
    return {names.MASK: b"\xef\xbb\xbfUSen\r\nx\r\n" + number.encode() + b"\r\n", names.ADDRESSES % number: address_table(table)}


def write(folder, files):
    for name, data in files.items():
        p = Path(folder) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(formats.pack(data) if name.endswith(".zs") else data)


class GameNames(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name)

    def test_each_file_has_its_own_number(self):
        files = numbered("110", {"RSDB/A.Product.byml": "110", "UI/B.Product.byml": "110"})
        write(self.game / "romfs", files)
        got = names.of(self.game)
        self.assertEqual((got.number, got.opens["RSDB/A.Product.byml.zs"], got.sizes),
                         ("110", "RSDB/A.Product.110.byml.zs", names.SIZES % "110"))
        # a newer add-on over it: the older files are still there, and are not the ones opened
        write(self.game / "romfs", numbered("121", {"RSDB/A.Product.byml": "121", "UI/B.Product.byml": "120"}))
        got = names.of(self.game)
        self.assertEqual((got.number, got.sizes), ("121", names.SIZES % "121"))
        self.assertEqual((got.opens["RSDB/A.Product.byml.zs"], got.opens["UI/B.Product.byml"]),
                         ("RSDB/A.Product.121.byml.zs", "UI/B.Product.120.byml"))

    def test_a_copy_that_does_not_say(self):
        for files in ({}, {names.MASK: b"USen\n"}, {names.MASK: b"110\n", names.ADDRESSES % "110": b"damaged"},
                      {names.MASK: b"110\n", names.ADDRESSES % "110": address_table({"a": "b"})[:40]}):
            with tempfile.TemporaryDirectory() as tmp:
                write(Path(tmp) / "romfs", files)
                got = names.of(tmp)
                self.assertEqual((got.opens, got.sizes), ({}, names.SIZES % "110"))

    def test_plain(self):
        self.assertEqual(names.plain("RSDB/A.Product.121.rstbl.byml.zs"), "RSDB/A.Product.rstbl.byml.zs")
        self.assertEqual(names.plain("Pack/A.Nin_Ounce_NVN2.pack.zs"), "Pack/A.Nin_Ounce_NVN2.pack.zs")


if __name__ == "__main__":
    unittest.main()
