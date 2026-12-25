"""Thai for a copy whose add-on content has none (nx2/wonder_thai.py): the official Thai of the game's own archive goes into the
English one the game reads, its control codes with the numbers they have there, and the Switch 2 font archive is put together from
the copy's own fonts. With made-up archives. No game.

Run with: python -I tests/test_wonder_thai.py (needs zstandard)
"""
import contextlib
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
try:
    import mod_formats as formats
    import wonder_thai as thai
except ModuleNotFoundError as why:
    if why.name != "zstandard":
        raise
    print("SKIP: needs zstandard")
    sys.exit(0)


def code(group, kind, data=b""):
    return struct.pack("<4H", 14, group, kind, len(data)) + data


def text(*parts):
    return b"".join(p.encode("utf-16-le") if isinstance(p, str) else p for p in parts) + b"\0\0"


def msbt(messages):
    labels = b"".join(bytes([len(k)]) + k.encode() + struct.pack("<I", i) for i, k in enumerate(messages))
    head = b"MsgStdBn\xff\xfe\0\0\1\3\2\0" + bytes(16)
    return formats.msbt_write(head, {"LBL1": struct.pack("<3I", 1, len(messages), 12) + labels, "TXT2": b""}, list(messages.values()))


def font(size, height, spacing, name=b"Thai.bfotf"):
    part = struct.pack("<hhfiiI", 10, height, 1.0, spacing, 0, 0) + bytes(20)
    return (b"FCPX" + bytes(24) + struct.pack("<fII", size, 0, 1) + bytes(32) + part).ljust(120, b"\0") + name + b"\0\0"


def fcpx(size, name=b"Mario.bfotf"):
    return b"FCPX" + bytes(24) + struct.pack("<fI", size, 0) + name + b"\0"


FACE, PAUSE = b"\1\xcd", b"\2\0\0\0"
OLD = {"Event/A.msbt": {"hi": text(code(5, 1, FACE), "Hello"), "seed": text("One seed"), "num": text(code(10, 7, PAUSE), " coins"),
                        "bye": text("Bye"), "race": text(code(0, 3, b"\x12\0"), "Friend race"), "tint": text(code(0, 3, b"\x12\0"), "Tint")}}
NEW = {"Event/A.msbt": {"hi": text(code(5, 2, FACE), "Hello"), "seed": text("One royal seed"), "num": text(code(10, 7, PAUSE), " of ", code(10, 9), " coins"),
                        "bye": text("Bye"), "race": text(code(0, 3, b"\3\0"), "Room race"), "tint": text(code(0, 3, b"\x13\0"), "Tint")},
       "Event/Park.msbt": {"bye": text("Bye"), "new": text(code(5, 2, FACE), "Welcome to the park")}}
THAI = {"Event/A.msbt": {"hi": text(code(5, 1, FACE), "สวัสดี"), "seed": text(code(5, 1, FACE), "เมล็ด"), "num": text(code(10, 7, PAUSE), " เหรียญ"),
                         "bye": text("ลาก่อน"), "race": text(code(0, 3, b"\x12\0"), "แข่ง"), "tint": text(code(0, 3, b"\x12\0"), "สี", code(0, 3, b"\7\0"))}}


def texts(files):
    return {name: msbt(messages) for name, messages in files.items()}


class Copy:
    """A copy of the game: {path: bytes}"""

    def __init__(self, files):
        self.files = files

    def names(self, folder):
        return {rel.split("/", 1)[1] for rel in self.files if rel.startswith(folder + "/")}

    def read(self, rel):
        return self.files[rel]


def packed(files):
    return formats.pack(formats.sarc_write(files))


def copy(**more):
    files = {
        "System/RegionLangMask.txt": b"USen THth\r\nNormal\r\n110\r\nabc",
        "Mals/USen.Product.120.sarc.zs": packed(texts(OLD)), "Mals/USen.Product.110.sarc.zs": packed(texts(NEW)),
        "Mals/THth.Product.120.sarc.zs": packed(texts(THAI)),
        "Font/Font_THth.Nin_NX_NVN.bfarc.zs": packed({
            "scft/Thai.bfotf": b"T", "scft/Mario.bfotf": b"M", "font/PictureFont.bffnt": b"first console",
            "fcpx/MsgFont.bfcpx": font(40, 6, 2), "fcpx/MsgFontL.bfcpx": font(80, 16, 8), "fcpx/NewMarioFontL.bfcpx": fcpx(120)}),
        "Font/Font_KRko.Nin_Ounce_NVN2.bfarc.zs": packed({
            "scft/Korean.bfotf": b"K", "font/PictureFont.bffnt": b"switch 2", "fcpx/MsgFontM.bfcpx": font(60, 0, 0, b"Korean.bfotf"),
            "fcpx/NewMarioFontLL.bfcpx": fcpx(180), "fcpx/NewMarioFontOutline3L.bfcpx": fcpx(240)}),
    }
    files.update(more.pop("files", {}))
    return Copy({k: v for k, v in files.items() if k not in more.get("without", ())})


class Thai(unittest.TestCase):
    def make(self, files):
        with tempfile.TemporaryDirectory(prefix="wonder-thai-") as tmp:
            out = Path(tmp) / "thai"
            (out / "Mals").mkdir(parents=True)
            (out / "Mals" / "old").write_bytes(b"an earlier build's")
            with contextlib.redirect_stdout(io.StringIO()):
                made = thai.generate(files, str(out))
            self.assertEqual(out.exists(), made)
            return {p.relative_to(out).as_posix(): formats.sarc_read(formats.unpack(p.read_bytes())) for p in out.rglob("*") if p.is_file()}

    def test_the_texts(self):
        made = thai.messages(self.make(copy())["Mals/THth.Product.110.sarc.zs"])
        self.assertEqual(made[("Event/A.msbt", "hi")], text(code(5, 2, FACE), "สวัสดี"))        # (its code as the add-on numbers it)
        self.assertEqual(made[("Event/A.msbt", "bye")], text("ลาก่อน"))
        self.assertEqual(made[("Event/Park.msbt", "bye")], text("ลาก่อน"))                      # (the same English elsewhere)
        self.assertEqual(made[("Event/A.msbt", "num")], NEW["Event/A.msbt"]["num"])            # (it shows another number now: English)
        self.assertEqual(made[("Event/A.msbt", "seed")], NEW["Event/A.msbt"]["seed"])          # (codes the new message has not: English)
        self.assertEqual(made[("Event/A.msbt", "race")], NEW["Event/A.msbt"]["race"])          # (the same code, another colour: English)
        self.assertEqual(made[("Event/A.msbt", "tint")], text(code(0, 3, b"\x13\0"), "สี", code(0, 3, b"\7\0")))   # (a code only Thai has)
        self.assertEqual(made[("Event/Park.msbt", "new")], NEW["Event/Park.msbt"]["new"])      # (never translated: English)
        self.assertEqual(made.keys(), thai.messages(texts(NEW)).keys())

    def test_the_font(self):
        made = self.make(copy())["Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs"]
        self.assertEqual(made["font/PictureFont.bffnt"], b"switch 2")
        self.assertEqual(made["fcpx/MsgFontM.bfcpx"], font(60, 6, 5))   # (Thai's parts, not the Korean ones)
        self.assertEqual(made["fcpx/NewMarioFontLL.bfcpx"], fcpx(180))
        self.assertEqual(made["fcpx/NewMarioFontOutline3L.bfcpx"], fcpx(240))
        self.assertNotIn("scft/Korean.bfotf", made)

    def test_a_copy_with_all_of_thai_or_none_is_left_alone(self):
        whole = {"Mals/THth.Product.110.sarc.zs": b"", "Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs": b""}
        self.assertEqual(self.make(copy(files=whole)), {})
        self.assertEqual(self.make(copy(without=["Mals/THth.Product.120.sarc.zs"])), {})
        self.assertEqual(self.make(copy(without=["Font/Font_THth.Nin_NX_NVN.bfarc.zs"])), {})
        self.assertEqual(self.make(copy(without=["Font/Font_KRko.Nin_Ounce_NVN2.bfarc.zs"])), {})

    def test_only_what_is_missing_is_made(self):
        self.assertEqual(set(self.make(copy(files={"Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs": b""}))), {"Mals/THth.Product.110.sarc.zs"})
        self.assertEqual(set(self.make(copy(files={"Mals/THth.Product.110.sarc.zs": b""}))), {"Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs"})


if __name__ == "__main__":
    unittest.main()
