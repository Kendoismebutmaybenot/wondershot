"""The Switch 1 to Switch 2 mod converter (nx2/mod_*.py), on files made here: no game data.

python -I -B tests/test_wonder_mod_convert.py
"""
import copy
import json
from pathlib import Path
import random
import shutil
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

import zstandard

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import mod_convert as convert  # noqa: E402
import mod_formats as formats  # noqa: E402
from mod_formats import FormatError, Hashed, U32  # noqa: E402
import mod_merge as merge  # noqa: E402
import mod_models as models  # noqa: E402
import mod_textures as tex  # noqa: E402
from test_wonder_game_names import numbered  # noqa: E402

TABLE = "System/Resource/ResourceSizeTable.Product.110.Nin_Ounce_NVN2.rsizetable.zs"
OLDER, NEWER = "Mals/USen.Product.110.sarc.zs", "Mals/USen.Product.121.sarc.zs"


def three_way(old, mod, new):
    ref = merge.Reference()
    merge.differences(ref, old, new, "x")
    return merge.merge(merge.Reference.load(ref.save()), mod, new, "x")


def msbt(texts):
    label = bytearray(struct.pack("<III", 1, len(texts), 12))
    for i, name in enumerate(texts):
        label += bytes([len(name)]) + name.encode() + struct.pack("<I", i)
    head = b"MsgStdBn\xff\xfe\0\0\1\3\2\0" + bytes(16)
    return formats.msbt_write(head, {"LBL1": bytes(label), "TXT2": b""}, [t if isinstance(t, bytes) else t.encode("utf-16-le") + b"\0\0"
                                                                         for t in texts.values()])


def bntx(pictures):
    """A Switch 2 texture file of {name: BC1 texels of a 128x64 picture}"""
    parts = []
    for name, body in pictures.items():
        data = bytearray(0x400)
        data[:4] = b"BRTI"
        struct.pack_into("<IIII", data, 0x10, 0x00000201, 0x00010000, 1, 0x1A01)
        struct.pack_into("<IIIII", data, 0x20, 0x21, 128, 64, 1, 1)
        struct.pack_into("<II", data, 0x34, 1, 0x100C9)
        struct.pack_into("<IIII", data, 0x50, len(body), 512, 0x05040302, 1)
        struct.pack_into("<QQQ", data, 0x60, 0x300, 0x20, 0x380)
        struct.pack_into("<H", data, 0x300, len(name))
        data[0x302:0x302 + len(name)] = name.encode()
        struct.pack_into("<Q", data, 0x380, len(data))
        data += body
        parts.append((bytes(data), tex.Texture(bytes(data), 0)))
    like = bytearray(b"BNTX" + bytes(4) + bytes([1, 1, 4, 0, 0xFF, 0xFE, 12, 64]) + struct.pack("<I", 0x42) + bytes(0x60))
    like[0x40:0x46] = b"\3\0pic"
    return tex.build(parts, bytes(like))


def to_switch1(data):
    """The same file as the Switch 1 has it"""
    out = bytearray(data)
    for t in tex.textures(data):
        order = [0] * 512
        for ounce, nx in enumerate(tex.FROM_NX):
            order[nx] = ounce
        for at in range(t.start, t.start + t.size, 512):
            out[at:at + 512] = bytes(data[at + i] for i in order)
        out[t.at + 0x10] &= 0xFE
    out[8] = 0
    out[0x20:0x24] = b"NX  "
    return bytes(out)


def bars(sounds):
    """A bank of {number: (sound, whether listed)}"""
    return formats.bars_write({n: (b"AMTA\xff\xfe\0\5" + struct.pack("<II", 20, n) + bytes(4), b"BWAV" + body if body else b"", listed)
                               for n, (body, listed) in sounds.items()})


def noise(seed, n=4096):
    return random.Random(seed).randbytes(n)


class Formats(unittest.TestCase):
    def test_round_trips(self):
        doc = {"a": [1, 2.5, "ü", None, True, U32(4000000000)], "b": {"c": []}, "h": Hashed({5: "x", 9: 1})}
        version, back = formats.byml_read(formats.byml_write(7, doc))
        self.assertEqual((version, formats.frozen(back)), (7, formats.frozen(doc)))
        files = {"b/two.txt": b"2" * 77, "one.bin": b"1"}
        self.assertEqual(formats.sarc_read(formats.sarc_write(files)), files)
        _, _, labels, texts = formats.msbt_read(msbt({"One": "eins", "Two": "zwei"}))
        self.assertEqual(texts[labels["Two"]], "zwei\0".encode("utf-16-le"))

    def test_damage(self):
        good = [formats.byml_write(7, {"a": [1, 2]}), formats.sarc_write({"a": b"123"}), msbt({"A": "b"}), bntx({"a": noise(1)})]
        readers = [formats.byml_read, formats.sarc_read, formats.msbt_read, tex.to_switch2]
        rnd = random.Random(4)
        for data, read in zip(good, readers, strict=True):
            for _ in range(150):
                bad = bytearray(data[:rnd.randrange(1, len(data) + 1)])
                for _ in range(3):
                    bad[rnd.randrange(min(len(bad), 600))] = rnd.randrange(256)
                try:
                    read(bytes(bad))
                except FormatError:
                    pass
        with self.assertRaises(FormatError):
            formats.unpack(formats.pack(bytes(1 << 20)), 1000)
        for data in (b"", b"FRES", b"FRES    " + bytes(400), noise(3)):
            with self.assertRaises(FormatError):
                models.convert(data, data, "x", merge.Reference())

    def test_bombs(self):
        """Files of a few hundred bytes that would fill the memory"""
        nested = [1]
        for _ in range(60):
            nested = [nested, nested]
        with self.assertRaises(FormatError):
            formats.byml_read(formats.byml_write(7, nested))
        self.assertEqual(len(formats.byml_read(formats.byml_write(7, [[1, 2]] * 1000))[1]), 1000)
        z = zstandard.ZstdCompressor().compressobj()
        stream = z.compress(bytes(8 << 20)) + z.flush()
        self.assertEqual(len(formats.unpack(stream)), 8 << 20)
        with self.assertRaises(FormatError):
            formats.unpack(stream, limit=1 << 20)
        data = bytearray(formats.sarc_write({f"{i}.bin": b"" for i in range(600)} | {"z.bin": bytes(1 << 20)}))
        start, count = formats.sarc_start(data), struct.unpack_from("<H", data, 26)[0]
        for i in range(count):
            struct.pack_into("<II", data, 32 + 16 * i + 8, 0, len(data) - start)
        with self.assertRaises(FormatError):
            formats.sarc_read(bytes(data))

    def test_text_codes(self):
        text = struct.pack("<HHHH", 0xE, 5, 1, 2) + b"ab" + struct.pack("<HHHH", 0xE, 10, 3, 0) + "x\0".encode("utf-16-le")
        new = struct.pack("<HHHH", 0xE, 10, 59, 0) + b"\0\0"
        self.assertEqual(formats.msbt_tag_list(formats.msbt_tags(text, convert.new_tags(new))), [(5, 2), (10, 59)])
        self.assertEqual(formats.msbt_tag_list(formats.msbt_tags(text, convert.new_tags(b"\0\0"))), [(5, 2), (10, 3)])


class Merge(unittest.TestCase):
    def test_names(self):
        self.assertEqual([merge.name_number(n) for n in ("Default", "Invalid", "BadgeId35")], [1222345317, 2117934662, 2833801300])
        self.assertEqual(three_way({"K": "Default"}, {"K": "Default"}, {"K": U32(1222345317)})[0], {"K": 1222345317})

    def test_rules(self):
        self.assertEqual(three_way([1, 2, 3], [1, 9, 2, 3], [1, 2, 3, 4])[0], [1, 9, 2, 3, 4])
        self.assertEqual(three_way({"a": 1, "b": 2}, {"a": 5, "b": 2}, {"a": 1, "b": 3, "c": 4})[0], {"a": 5, "b": 3, "c": 4})
        base = [{"Hash": i, "v": 0} for i in range(5)]
        out, conflicts, _ = three_way(base, [base[0], {"Hash": 9, "v": 1}, *base[2:]], [*base, {"Hash": 7, "v": 2}])
        self.assertEqual(([e["Hash"] for e in out], conflicts), ([0, 9, 2, 3, 4, 7], []))
        self.assertEqual(three_way({"a": 1}, {"a": 2}, {"a": 3})[:2], ({"a": 2}, ["x/a"]))

    def test_doubled_names(self):
        """A name the mod has twice in a list, or an element without one: the rest of the list still keeps the new game's changes"""
        old = [{"Name": "a", "V": 1}, {"Name": "b", "V": 1}]
        new = [{"Name": "a", "V": 2}, {"Name": "b", "V": 1}, {"Name": "c", "V": 3}]
        out, conflicts, _ = three_way(old, [{"Name": "a", "V": 1}, {"Name": "b", "V": 7}, {"Name": "b", "V": 7}, {"V": 5}], new)
        self.assertEqual((sorted(map(str, out)), conflicts),
                         (sorted(map(str, [new[0], new[2], {"Name": "b", "V": 7}, {"Name": "b", "V": 7}, {"V": 5}])), []))

    def test_random(self):
        rnd = random.Random(1)

        def doc(d=0):
            t = rnd.randrange(6 if d < 3 else 3)
            if t < 2:
                return rnd.randrange(9)
            if t == 2:
                return rnd.choice("abc")
            if t == 3:
                return {k: doc(d + 1) for k in "pqrs"[:rnd.randrange(1, 5)]}
            if t == 4:
                return [doc(d + 1) for _ in range(rnd.randrange(4))]
            return [{"Hash": i, "v": doc(d + 1)} for i in range(rnd.randrange(4))]

        def change(v):
            if isinstance(v, dict):
                return {k: x if k == "Hash" else change(x) for k, x in v.items() if k == "Hash" or rnd.random() > .1}
            if isinstance(v, list):
                return [change(x) for x in v if rnd.random() > .05]
            return rnd.randrange(9) if rnd.random() < .1 else v
        for _ in range(3000):
            old = doc()
            mod, new = change(copy.deepcopy(old)), change(copy.deepcopy(old))
            self.assertEqual(three_way(old, mod, old)[0], mod)   # (nothing changed in the new game: the mod's own)
            self.assertEqual(three_way(old, old, new)[0], new)   # (nothing changed by the mod: the new game's own)
            three_way(old, mod, new)


class Textures(unittest.TestCase):
    def test_build_and_convert(self):
        both = {"Alb": noise(1), "Nrm": noise(2), "a_longer_name^s": noise(3)}
        data = bntx(both)
        self.assertEqual([(t.name, data[t.start:t.start + t.size]) for t in tex.textures(data)], list(both.items()))
        self.assertEqual(tex.build([(data, t) for t in tex.textures(data)], data), data)
        self.assertEqual(tex.fingerprints(tex.to_switch2(to_switch1(data))), tex.fingerprints(data))
        start, count = struct.unpack_from("<I", data, 0x18)[0], struct.unpack_from("<I", data, 0x1C)[0]
        self.assertEqual((data[start:start + 4], count), (b"_RLT", len(data)))

    def test_merge(self):
        old, new = {"A": noise(1), "B": noise(2), "Gone": noise(5)}, {"A": noise(1), "B": noise(3), "C": noise(4)}
        ref = merge.Reference()
        convert.compare(ref, to_switch1(bntx(old)), bntx(new), "x")
        mod = tex.to_switch2(to_switch1(bntx({**old, "A": noise(9), "Gone": noise(8)})))
        out, changed, gone = tex.merge(mod, bntx(new), "x", ref, keep=False)
        self.assertEqual((changed, gone), (1, 1))
        self.assertEqual(tex.fingerprints(out), tex.fingerprints(bntx({**new, "A": noise(9)})))


class Whole(unittest.TestCase):
    """convert() and combine() on a small game"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old, self.new = {}, {}
        name = "Phive/StaticCompoundBody/{}.{}.bphsc.zs"
        for course in ("Course001_Course", "Course001_Main"):
            shapes = 1 if course.endswith("Main") else 0
            self.old[name.format(course, "Nin_NX_NVN")] = self.collision(b"\2\0", course, shapes)
            self.new[name.format(course, "Nin_Ounce_NVN2")] = self.collision(b"\2\2", course, shapes)
        self.old |= {
            "Mals/USen.Product.100.sarc.zs": formats.sarc_write({"Msg/A.msbt": msbt({"One": "one", "Two": "two"})}),
            "Pack/Actor/Hero.pack.zs": formats.sarc_write({"P.bgyml": formats.byml_write(7, {"Speed": 1.0, "Kind": "Default"}), "G.ainb": b"AIB old"}),
            "UI/Tex/Icon.bntx.zs": to_switch1(bntx({"Icon": noise(1)})),
            "Sound/Resource/Hero.bars.zs": bars({1: (noise(1, 70), True), 2: (noise(2, 90), False), 3: (b"old", False), 4: (b"gone", False)}),
            "BancMapUnit/C.bcett.byml.zs": formats.byml_write(7, {"Actors": [{"Hash": 1, "Gyaml": "Kuribo"}], "Links": []}),
        }
        self.new |= {
            "Mals/USen.Product.110.sarc.zs": formats.sarc_write({"Msg/A.msbt": msbt({"One": "one!", "Two": "two", "New": "new"})}),
            "Pack/Actor/Hero.pack.zs": formats.sarc_write({"P.bgyml": formats.byml_write(7, {"Speed": 1.0, "Kind": U32(1222345317), "Glide": 3}),
                                                           "G.ainb": b"AIB new"}),
            "UI/Tex/Icon.bntx.zs": bntx({"Icon": noise(1), "More": noise(2)}),
            "Sound/Resource/Hero.bars.zs": bars({1: (noise(1, 70), True), 2: (noise(2, 90), False), 3: (b"new", False), 5: (b"", False)}),
            "BancMapUnit/C.bcett.byml.zs": formats.byml_write(7, {"Actors": [{"Hash": 1, "Gyaml": "Kuribo", "MuuntKind": U32(2)}], "Links": []}),
            TABLE: b"RESTBL" + struct.pack("<IIII", 1, 160, 1, 0) + struct.pack("<II", zlib.crc32(b"P.bgyml"), 9000),
        }
        self.write(self.root / "game/romfs", self.new)
        self.ref = merge.Reference()
        there = {convert.place(n): d for n, d in self.new.items()}
        for n, d in self.old.items():
            convert.compare(self.ref, d, there.get(convert.place(n)), convert.place(n))

    @staticmethod
    def collision(version, course, shapes):
        parts = [0x100] * 7 + [0x140] * 5 if not shapes else [0x100 + 16 * i for i in range(12)]
        return (b"Phive\0" + version + bytes(8) + struct.pack("<12I", *parts)).ljust(0x130, b"\1") + course.encode().ljust(64, b"\0")

    @staticmethod
    def write(folder, files):
        for name, data in files.items():
            p = folder / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(formats.pack(data) if name.endswith(".zs") else data)

    def run_mod(self, files, extra=()):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            src, dst = Path(tmp, "src"), Path(tmp, "dst")
            self.write(src / "romfs", files)
            for name, data in dict(extra).items():
                (src / name).parent.mkdir(parents=True, exist_ok=True)
                (src / name).write_bytes(data)
            dst.mkdir()
            report = convert.convert(src, dst, self.root / "game", reference=self.ref)
            json.dumps(report)
            romfs = dst / "romfs"
            out = {p.relative_to(romfs).as_posix(): formats.unpack(p.read_bytes()) for p in romfs.rglob("*") if p.is_file()}
            looks = dst / convert.LOOKS_LIST
            return report, out, looks.read_text().split() if looks.is_file() else []

    def test_texts(self):
        mod = formats.sarc_write({"Msg/A.msbt": msbt({"One": "one", "Two": "zwei"})})
        report, out, _ = self.run_mod({"Mals/USen.Product.101.sarc.zs": mod})
        self.assertEqual((report["status"], report["origin"], report["online"]), ("ready", "switch1", "cosmetic"))
        _, _, labels, texts = formats.msbt_read(formats.sarc_read(out["Mals/USen.Product.110.sarc.zs"])["Msg/A.msbt"])
        self.assertEqual({n: texts[i].decode("utf-16-le").strip("\0") for n, i in labels.items()}, {"One": "one!", "Two": "zwei", "New": "new"})

    def test_broken_text(self):
        """A code whose length a text tool dropped: that text stays the game's, the others are the mod's"""
        broken = struct.pack("<HHH", 0xE, 10, 2) + "you understand all of it now".encode("utf-16-le") + b"\0\0"
        mod = formats.sarc_write({"Msg/A.msbt": msbt({"One": broken, "Two": "zwei"})})
        report, out, _ = self.run_mod({"Mals/USen.Product.101.sarc.zs": mod})
        self.assertEqual(report["status"], "ready")
        self.assertIn("1 text with broken control codes", report["items"][0]["note"])
        _, _, labels, texts = formats.msbt_read(formats.sarc_read(out["Mals/USen.Product.110.sarc.zs"])["Msg/A.msbt"])
        self.assertEqual([texts[labels[n]].decode("utf-16-le").strip("\0") for n in ("One", "Two")], ["one!", "zwei"])

    def test_pack_and_sizes(self):
        mod = formats.sarc_write({"P.bgyml": formats.byml_write(7, {"Speed": 2.0, "Kind": "Default", "Long": "x" * 5000}), "G.ainb": b"AIB old"})
        report, out, _ = self.run_mod({"Pack/Actor/Hero.pack.zs": mod})
        self.assertEqual((report["status"], report["online"]), ("ready", "gameplay"))
        pack = formats.sarc_read(out["Pack/Actor/Hero.pack.zs"])
        self.assertEqual(pack["G.ainb"], b"AIB new")
        self.assertEqual(formats.byml_read(pack["P.bgyml"])[1], {"Speed": 2.0, "Kind": 1222345317, "Glide": 3, "Long": "x" * 5000})
        rows = dict(struct.iter_unpack("<II", out[TABLE][22:]))
        self.assertGreaterEqual(rows[zlib.crc32(b"P.bgyml")], 9000 + 4900)

    def test_sounds(self):
        name, one, two = "Sound/Resource/Hero.bars.zs", noise(1, 70), noise(2, 90)
        self.assertEqual(formats.bars_write(formats.bars_read(self.new[name])), self.new[name])
        mod = bars({1: (noise(9, 200), True), 2: (two, False), 3: (b"old", False), 4: (b"gone", False)})
        report, out, _ = self.run_mod({name: mod})
        self.assertEqual((report["status"], report["online"]), ("ready", "gameplay"))
        # (1: the mod's, 2: alike, 3: changed by the Switch 2 Edition only, 4: gone from it, 5: new in it)
        self.assertEqual(formats.bars_read(out[name]), formats.bars_read(
            bars({1: (noise(9, 200), True), 2: (two, False), 3: (b"new", False), 5: (b"", False)})))
        report, out, _ = self.run_mod({name: mod[:300]})
        self.assertEqual((report["status"], out), ("failed", {}))
        with convert.Game(self.root / "game") as game:
            base = {1: (one, True), 2: (two, False), 3: (b"new", False), 5: (b"", False)}
            for a, b, both, clash in (({1: (b"a", True)}, {2: (b"b", False)}, {1: (b"a", True), 2: (b"b", False)}, False),
                                      ({1: (b"a", True)}, {1: (b"b", True)}, {1: (b"b", True)}, True),
                                      ({7: (b"a", True)}, {7: (b"b", True)}, {7: (b"b", True)}, True)):
                got = convert.combine(game, [bars(base | a), bars(base | b)], name)
                self.assertEqual((formats.bars_read(got[0]), got[1]), (formats.bars_read(bars(base | both)), clash))

    def test_only_looks(self):
        """A skin's model may change what shows and how it is coloured, not how it moves or for how long"""
        at = {"FSKA": 0x10, "FMAA": 0x20, "FBVS": 0x30}

        def model(place=0.0, move=b"walk", shown=b"hand", frames=20, names=("Walk",)):
            d = bytearray(0x100)
            struct.pack_into("<I", d, at["FBVS"] + models.FRAMES["FBVS"], frames)
            data = {at["FSKA"]: move, at["FBVS"]: shown}
            return SimpleNamespace(pointers={}, d=bytes(d), models=lambda: {"Hero": 0}, bones=lambda _: {"Hand": ("Arm", (place,))},
                                   animations=lambda kind: dict.fromkeys(names, at[kind]), content=lambda place, *_: data[place])

        def same(**changed):
            with patch.object(models, "Bfres", side_effect=[model(**changed), model()]):
                return models.only_looks(b"", b"")
        self.assertTrue(same())
        self.assertTrue(same(shown=b"fist"))
        for changed in (dict(place=1.0), dict(move=b"glide"), dict(frames=21), dict(names=("Walk", "Glide"))):
            with self.subTest(changed):
                self.assertFalse(same(**changed))
        self.assertFalse(convert.looks_same(b"FRES", b"FRES"))   # (a damaged one)

    def test_unsupported(self):
        report, out, _ = self.run_mod({"Pack/Actor/Hero.pack.zs": formats.sarc_write({"G.ainb": b"AIB mod"})})
        self.assertEqual((report["status"], out), ("failed", {}))
        code = {"exefs/x.pchtxt": b"@nsobid-0123456789ABCDEF\n", "exefs/subsdk9": b"code"}
        report, out, _ = self.run_mod({}, code)
        self.assertEqual((report["status"], out), ("failed", {}))
        report, out, _ = self.run_mod({"UI/Tex/Icon.bntx.zs": to_switch1(bntx({"Icon": noise(7)}))}, code)
        self.assertEqual((report["status"], len(out)), ("partial", 1))
        report, _, _ = self.run_mod({}, {"exefs/x.pchtxt": b"@nsobid-" + convert.SWITCH2_BUILD.upper().encode() + b"00\n"})
        self.assertEqual(report["status"], "needs_build")

    def test_untouched_and_native(self):
        report, out, _ = self.run_mod(self.old)
        self.assertEqual((report["status"], out), ("failed", {}))   # (a copy of the clean Switch 1 game changes nothing)
        icon = bntx({"Icon": noise(7), "More": noise(2)})
        report, out, _ = self.run_mod({"UI/Tex/Icon.bntx.zs": icon})
        self.assertEqual((report["status"], report["origin"], out["UI/Tex/Icon.bntx.zs"]), ("ready", "switch2", icon))

    def test_native(self):
        """A Switch 2 mod is right as it is: what equals the Switch 1's, or lacks what the Switch 2 added, was meant so"""
        name = "Mals/USen.Product.110.sarc.zs"
        texts = formats.sarc_write({"Msg/A.msbt": msbt({"One": "one", "Two": "two"})})
        hero = formats.sarc_write({"P.bgyml": formats.byml_write(7, {"Speed": 1.0, "Kind": U32(1222345317)}), "G.ainb": b"AIB mod"})
        report, out, looks = self.run_mod({name: texts, "Pack/Actor/Hero.pack.zs": hero})
        self.assertEqual((report["status"], report["origin"], report["online"], looks), ("ready", "switch2", "gameplay", []))
        self.assertEqual((out[name], out["Pack/Actor/Hero.pack.zs"]), (texts, hero))
        report, out, _ = self.run_mod({name: texts, "UI/Tex/Icon.bntx.zs": to_switch1(bntx({"Icon": noise(7)})), "Pack/Actor/Hero.pack.zs": hero})
        self.assertEqual((report["status"], out[name]), ("partial", texts))   # (files for both: only the ones that say so)
        report, out, _ = self.run_mod({name: b"SARC damaged"})
        self.assertEqual((report["status"], out), ("failed", {}))

    def newer(self):
        """The small game with a newer add-on over it: its texts and size table have another number, the older ones are still there"""
        texts = formats.sarc_write({"Msg/A.msbt": msbt({"One": "one!", "Two": "two", "New": "new", "Park": "park"})})
        self.write(self.root / "game/romfs", {NEWER: texts, TABLE.replace("110", "121"): self.new[TABLE]} |
                   numbered("121", {"Mals/USen.Product.sarc": "121"}))

    @staticmethod
    def texts_in(data):
        _, _, labels, texts = formats.msbt_read(formats.sarc_read(data)["Msg/A.msbt"])
        return {n: texts[i].decode("utf-16-le").strip("\0") for n, i in labels.items()}

    def test_newer_game(self):
        """The files are made under the names the player's copy opens, out of those: a Switch 1 mod's, and a Switch 2 one's of before"""
        self.newer()
        whole = {"One": "one!", "Two": "zwei", "New": "new", "Park": "park"}
        for name, texts in (("Mals/USen.Product.101.sarc.zs", {"One": "one", "Two": "zwei"}),
                            (OLDER, {"One": "one!", "Two": "zwei", "New": "new"})):
            report, out, _ = self.run_mod({name: formats.sarc_write({"Msg/A.msbt": msbt(texts)})})
            self.assertEqual((report["status"], set(out)), ("ready", {NEWER}), report)
            self.assertEqual(self.texts_in(out[NEWER]), whole)
        # one for this version, with one for the version before in the same mod: that one, as it is
        mine = formats.sarc_write({"Msg/A.msbt": msbt({"One": "1"})})
        _, out, _ = self.run_mod({NEWER: mine, OLDER: b"SARC other"})
        self.assertEqual((out[NEWER], OLDER in out), (mine, False))

    def test_older_game(self):
        """A mod made for the newer add-on, on a copy without it"""
        self.write(self.root / "game/romfs", numbered("110", {"Mals/USen.Product.sarc": "110"}))
        report, out, _ = self.run_mod({NEWER: formats.sarc_write({"Msg/A.msbt": msbt({"One": "one!", "Two": "zwei", "New": "new"})})})
        self.assertEqual((report["status"], self.texts_in(out[OLDER])), ("ready", {"One": "one!", "Two": "zwei", "New": "new"}))

    def test_renumber(self):
        """An installed mod after the game folder was built with a newer add-on, and back"""
        mod, game = self.root / "mod", self.root / "game"
        hero = formats.sarc_write({"P.bgyml": b"x" * 9000})
        self.write(mod / "romfs", {OLDER: formats.sarc_write({"Msg/A.msbt": msbt({"One": "one!", "Two": "zwei" * 400, "New": "new"})}),
                                   "Pack/Actor/Hero.pack.zs": hero, TABLE: convert.Sizes.table({zlib.crc32(b"P.bgyml"): 9500})})
        (mod / convert.LOOKS_LIST).write_text(OLDER + "\n")
        self.write(game / "romfs", numbered("110", {"Mals/USen.Product.sarc": "110"}))

        def there():
            return {p.relative_to(mod / "romfs").as_posix() for p in (mod / "romfs").rglob("*") if p.is_file()}
        with patch.object(convert, "load_reference", lambda: self.ref):
            self.assertFalse(convert.renumber(mod, game))
            self.newer()
            self.assertTrue(convert.renumber(mod, game))
            newest = TABLE.replace("110", "121")
            self.assertEqual(there(), {NEWER, newest, "Pack/Actor/Hero.pack.zs"})
            self.assertEqual(self.texts_in(formats.unpack((mod / "romfs" / NEWER).read_bytes())),
                             {"One": "one!", "Two": "zwei" * 400, "New": "new", "Park": "park"})
            rows = convert.Sizes.rows_of(formats.unpack((mod / "romfs" / newest).read_bytes()))
            self.assertEqual(rows[zlib.crc32(b"P.bgyml")], 9500)   # (what the mod said of a file inside a pack)
            self.assertEqual((mod / convert.LOOKS_LIST).read_text(), NEWER + "\n")
            self.assertFalse(convert.renumber(mod, game))
            shutil.rmtree(game)
            self.write(game / "romfs", self.new | numbered("110", {"Mals/USen.Product.sarc": "110"}))
            self.assertTrue(convert.renumber(mod, game))
            self.assertEqual(there(), {OLDER, TABLE, "Pack/Actor/Hero.pack.zs"})

    def test_reports(self):
        """Damaged content is said of its file and does not stop the others, and what was left out is not "nothing changed" """
        good = {"UI/Tex/Icon.bntx.zs": to_switch1(bntx({"Icon": noise(7)}))}
        for actors in ({"Actors": [1, 2], "Links": []}, {"Actors": [], "Links": [5]}):
            report, out, _ = self.run_mod(good | {"BancMapUnit/C.bcett.byml.zs": formats.byml_write(7, actors)})
            self.assertEqual((report["status"], len(out)), ("partial", 1), report)
        report, out, _ = self.run_mod({"Mals/USen.Product.101.sarc.zs": formats.sarc_write(
            {"Msg/A.msbt": msbt({"One": "one", "Two": "two", "Other": "x"})})})
        self.assertEqual((report["status"], report["items"][0]["result"], out), ("failed", "unsupported", {}))
        self.assertIn("1 text the Switch 2 Edition does not have", report["items"][0]["note"])

    def test_course(self):
        course = formats.byml_write(7, {"Actors": [{"Hash": 1, "Gyaml": "Kuribo"}, {"Hash": 2, "Gyaml": "Nokonoko"}],
                                        "Links": [{"Src": 1, "Dst": 2, "Name": "Create"}]})
        path = "Phive/StaticCompoundBody/Course001_Main.Nin_NX_NVN.bphsc"
        report, out, _ = self.run_mod({"BancMapUnit/C.bcett.byml.zs": course, path + ".zs": self.collision(b"\2\0", "Course001_Main", 0)})
        self.assertEqual(report["status"], "ready", report)
        actors = formats.byml_read(out["BancMapUnit/C.bcett.byml.zs"])[1]["Actors"]
        self.assertEqual(actors, [{"Hash": 1, "Gyaml": "Kuribo", "MuuntKind": 2},
                                  {"Hash": 2, "Gyaml": "Nokonoko", "MuuntKind": 2, "InLinks": {"Create": 1}}])
        empty = self.collision(b"\2\2", "Course001_Main", 0)
        self.assertEqual(out[path.replace("Nin_NX_NVN", "Nin_Ounce_NVN2") + ".zs"], empty)
        # (a ground baked for the Switch 1 cannot be read: the empty one makes the game build it out of the course)
        report, out, _ = self.run_mod({"BancMapUnit/C.bcett.byml.zs": course, path + ".zs": self.collision(b"\2\0", "Course001_Main", 1) + b"new"})
        self.assertEqual((report["status"], out[path.replace("Nin_NX_NVN", "Nin_Ounce_NVN2") + ".zs"]), ("ready", empty), report)

    def test_single_sounds(self):
        """One format in both games: a changed one and a new one are taken as they are"""
        folder = "Voice/Resource/USen/Voice/"
        self.write(self.root / "game/romfs", {folder + "Hello.bwav": b"BWAV" + noise(4, 60)})
        mine = {folder + n + ".bwav": b"BWAV" + noise(5, 60) for n in ("Hello", "New")}
        report, out, _ = self.run_mod(mine)
        self.assertEqual((report["status"], out), ("ready", out | mine), report)

    def test_broken_sound(self):
        """A bank with one sound that is not where the bank says: the others are the mod's, that one the game's"""
        name = "Sound/Resource/Hero.bars.zs"
        mod = bytearray(bars({1: (noise(9, 200), True), 2: (noise(8, 90), False)}))
        at = mod.index(b"BWAV" + noise(8, 90)[:8])
        mod[at:at + 4] = b"\0\0\0\0"
        report, out, _ = self.run_mod({name: bytes(mod)})
        got = formats.bars_read(out[name])
        self.assertEqual(report["status"], "ready", report)
        self.assertIn("1 sound broken in the mod", report["items"][0]["note"])
        self.assertEqual([got[n][1].rstrip(b"\0") for n in (1, 2)], [b"BWAV" + noise(9, 200), b"BWAV" + noise(2, 90)])

    def test_twin(self):
        """A new object made out of one of the game's: what it has unchanged from there is that object's Switch 2 version"""
        self.ref.add("Pack/Actor/Hero.pack//G.ainb", merge.digest(b"AIB old"))
        mod = formats.sarc_write({"P.bgyml": formats.byml_write(7, {"Speed": 9.0}), "G.ainb": b"AIB old"})
        report, out, _ = self.run_mod({"Pack/Actor/Rival.pack.zs": mod})
        self.assertEqual((report["status"], formats.sarc_read(out["Pack/Actor/Rival.pack.zs"])["G.ainb"]), ("ready", b"AIB new"), report)

    def test_combine(self):
        def pack(**values):
            return formats.sarc_write({"P.bgyml": formats.byml_write(7, {"Speed": 1.0, "Kind": U32(1222345317), "Glide": 3} | values),
                                       "G.ainb": b"AIB new"})
        name = "Pack/Actor/Hero.pack.zs"
        with convert.Game(self.root / "game") as game:
            out, clash, _ = convert.combine(game, [pack(Speed=2.0), pack(Glide=4)], name)
            self.assertEqual((formats.byml_read(formats.sarc_read(out)["P.bgyml"])[1], clash), ({"Speed": 2.0, "Kind": 1222345317, "Glide": 4}, False))
            out, clash, _ = convert.combine(game, [pack(Speed=2.0), pack(Speed=5.0)], name)
            self.assertEqual((formats.byml_read(formats.sarc_read(out)["P.bgyml"])[1]["Speed"], clash), (5.0, True))
            icon = "UI/Tex/Icon.bntx.zs"
            pictures = [bntx({"Icon": noise(7), "More": noise(2)}), bntx({"Icon": noise(1), "More": noise(8)})]
            out, clash, _ = convert.combine(game, pictures, icon)
            self.assertEqual((tex.fingerprints(out), clash), (tex.fingerprints(bntx({"Icon": noise(7), "More": noise(8)})), False))

    def test_combine_new(self):
        """What two mods both add"""
        def data(speed):
            return formats.byml_write(7, {"Speed": speed})

        def pack(**files):
            return formats.sarc_write({n + ".bgyml": data(v) for n, v in files.items()})
        with convert.Game(self.root / "game") as game:
            def both(name, a, b):
                out, clash, _ = convert.combine(game, [a, b], name)
                return out, clash
            self.assertEqual(both("Component/Brand.bgyml.zs", data(1), data(9)), (data(9), True))
            self.assertEqual(both("Component/Brand.bgyml.zs", data(1), data(1)), (data(1), False))
            out, clash = both("Pack/Actor/Brand.pack.zs", pack(A=1, B=2), pack(A=1, C=3))
            self.assertEqual((formats.sarc_read(out), clash), (formats.sarc_read(pack(A=1, B=2, C=3)), False))
            out, clash = both("Pack/Actor/Brand.pack.zs", pack(A=1), pack(A=9))
            self.assertEqual((out, clash), (pack(A=9), True))
            clean = formats.sarc_read(self.new["Pack/Actor/Hero.pack.zs"])
            out, clash = both("Pack/Actor/Hero.pack.zs", *(formats.sarc_write(clean | {"N.bgyml": data(v)}) for v in (1, 9)))
            self.assertEqual((formats.sarc_read(out)["N.bgyml"], clash), (data(9), True))
            own = {"Icon": noise(1), "More": noise(2)}
            out, clash = both("UI/Tex/Icon.bntx.zs", bntx(own | {"Added": noise(3)}), bntx(own | {"Added": noise(4)}))
            self.assertEqual((tex.fingerprints(out), clash), (tex.fingerprints(bntx(own | {"Added": noise(4)})), True))

    def test_tags(self):
        view = {"Paths": {"Work/\0A\0.gyml": {"Big": True}, "Work/\0B\0.gyml": {"Big": True, "Red": True}}, "Tags": {"Big": True, "Red": True, "Zed": True}}
        doc = convert.TagTable.close(view)
        self.assertEqual((doc["BitTable"], struct.unpack("<3I", doc["RankTable"])), (bytes([0b011001]), (2, 1, 0)))
        self.assertEqual(convert.TagTable.open(doc), view)


class Shipped(unittest.TestCase):
    def test_reference(self):
        """The reference in the repository: only hashes, and one the converter reads"""
        ref = convert.load_reference()
        self.assertGreater(len(ref.values), 100000)
        self.assertTrue(all(len(k) == 5 and all(len(v) == 5 for v in vs) for k, vs in ref.values.items()))


if __name__ == "__main__":
    unittest.main()
