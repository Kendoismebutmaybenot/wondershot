"""Game-free coverage for the title-only Wondershot version. No game text or files included."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import make_wonder as builder
import text_assets
import wonder_title_version as title
from test_text_assets import sarc

RUN_ALL_MODULES = ["zstandard"]


def z(s):
    return (s + "\0").encode("utf-16-le")


def fixture_message(control=title.VERSION_TAG):
    # Three real hash buckets, untranslated control arguments and text after the target.
    labels = (b"Before", title.LABEL, b"After")
    groups = [[], [], []]
    for i, label in enumerate(labels):
        h = 0
        for c in label:
            h = (h * 0x492 + c) & 0xffffffff
        groups[h % len(groups)].append(bytes((len(label),)) + label + title.p32(i))
    lookup = title.p32(len(groups))
    pos = 4 + 8 * len(groups)
    for g in groups:
        lookup += struct.pack("<II", len(g), pos)
        pos += sum(map(len, g))
    lookup += b"".join(b"".join(g) for g in groups)
    before = z("\u00c9t\u00e9")
    fmt = "Ver. ".encode("utf-16-le") + control + bytes(2)
    after = z("\u65e5\u672c\u8a9e")
    text = struct.pack("<4I", 3, 16, 16+len(before), 16+len(before)+len(fmt)) + before + fmt + after
    data = bytearray(b"MsgStdBn\xff\xfe\0\0\x01\x03\x03\0" + bytes(16))
    for tag, payload in ((b"LBL1", lookup), (b"ATR1", struct.pack("<II",3,0)), (b"TXT2", text)):
        data += tag + title.p32(len(payload)) + bytes(8) + payload
        data += b"\xab" * (-len(data) % 16)
    struct.pack_into("<I", data, 18, len(data))
    return bytes(data)


def archive(control=title.VERSION_TAG):
    # Duplicate read-only fixtures leave room even for an unusually long future release.
    return sarc([(title.MEMBER, fixture_message(control)), ("Other/a.msbt", bytes(range(240))),
                 ("Other/b.msbt", bytes(range(240))), ("Other/c.msbt", b"some unrelated data")])


def members(data):
    return {n: data[a:b] for n, _, a,b in title.sarc_nodes(data)}


def strings(message):
    # Text spans are independent of their encoding: the reference parser handles the label map.
    locations = text_assets.msbt_strings(message[:12] + bytes(1) + message[13:])
    return {name: message[b:e] for name, (b,e) in locations.items()}


class Tests(unittest.TestCase):
    def test_fixture_preserves_intended_unicode_code_units(self):
        fields = strings(fixture_message())
        self.assertEqual(fields["Before"], bytes.fromhex("c9 00 74 00 e9 00 00 00"))
        self.assertEqual(fields["After"], bytes.fromhex("e5 65 2c 67 9e 8a 00 00"))

    def test_realistic_and_longer_future_tags_only_change_native_title_value(self):
        src = archive()
        old = members(src)
        old_strings = strings(old[title.MEMBER])
        for version in ("dev", "v1.0.0", "v0.1.4-alpha.1", "v0.1.4-alpha.100", "v120.123.124-alpha.123456789"):
            with self.subTest(version=version):
                out = title.patch_archive(src, version)
                self.assertEqual(len(out), len(src))  # Stock resource budgets, including wide/tall.
                result = members(out)
                text = strings(result.pop(title.MEMBER))
                self.assertEqual(text.pop("T_Version"), z(version))
                self.assertEqual(text, {k:v for k,v in old_strings.items() if k != "T_Version"})
                self.assertEqual(result, {k:v for k,v in old.items() if k != title.MEMBER})

    def test_the_title_button_is_relabelled_only_where_it_was_made(self):
        msg = fixture_message()
        with mock.patch.object(title, "BUTTON_LABEL", b"Before"):
            out = strings(title.title_message(msg, "v1.0.0", "PC settings"))
            self.assertEqual(out["Before"], z("PC settings"))
            self.assertEqual(out["T_Version"], z("v1.0.0"))
            self.assertEqual(out["After"], strings(msg)["After"])
            self.assertEqual(strings(title.title_message(msg, "v1.0.0"))["Before"], strings(msg)["Before"])
        # (no such label: the version alone)
        self.assertEqual(strings(title.title_message(msg, "v1.0.0", "PC settings"))["Before"], strings(msg)["Before"])
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(title, "BUTTON_LABEL", b"Before"):
            root = Path(temp)
            mals = root / "romfs" / "Mals"
            mals.mkdir(parents=True)
            names = {"EUfr.Product.110.sarc.zs": "Paramètres PC", "THth.Product.121.sarc.zs": "การตั้งค่า PC"}
            for name in names:
                (mals / name).write_bytes(title.compress(archive()))
            made = lambda name: strings(members(title.decompress((root / "texts" / name.lower()).read_bytes()))[title.MEMBER])
            title.generate(root, "v1.0.0")
            self.assertEqual(made("EUfr.Product.110.sarc.zs")["Before"], strings(msg)["Before"])
            (root / "title_ui").mkdir()
            (root / "title_ui" / "version.txt").write_text("1\n")
            title.generate(root, "v1.0.0")
            for name, said in names.items():
                self.assertEqual(made(name)["Before"], z(said))

    def test_formatter_required_to_avoid_editing_a_different_field(self):
        with self.assertRaisesRegex(ValueError, "formatter"):
            title.patch_archive(archive(bytes(8)), "v1.0.0")
        self.assertIsNone(title.patch_archive(sarc([("GameMsg/Test.msbt", fixture_message())]), "v1.0.0"))

    def test_folder_install_update_and_no_saves_or_unowned_texts_touched(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            mals = root/"romfs"/"Mals"
            mals.mkdir(parents=True)
            filename = "EUen.Product.120.sarc.zs"
            src = title.compress(archive())
            (mals/filename).write_bytes(src)
            out = root/"texts"
            out.mkdir()
            other = out/"jpja.product.120.sarc.zs"
            other.write_bytes(b"user file")
            save = root/"user"/"save"
            save.mkdir(parents=True)
            (save/"keep").write_bytes(b"original save")
            for tag in ("v0.1.4-alpha.1", "v1.2.3-rc.10"):
                self.assertEqual(title.generate(root, tag), 1)
                result = members(title.decompress((out/filename.lower()).read_bytes()))
                self.assertEqual(strings(result[title.MEMBER])["T_Version"], z(tag))
                self.assertEqual((mals/filename).read_bytes(), src)
            (mals/filename).unlink()
            self.assertEqual(title.generate(root, "dev"), 0)
            self.assertFalse((out/filename.lower()).exists())
            self.assertEqual(other.read_bytes(), b"user file")
            self.assertEqual((save/"keep").read_bytes(), b"original save")

    def test_distinct_mounts_and_existing_user_override_are_not_replaced(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            name = "EUen.Product.110.sarc.zs"
            for mount in ("romfs", "dlc"):
                d = root/mount/"Mals"
                d.mkdir(parents=True)
                payload = archive() if mount == "romfs" else sarc([(title.MEMBER, fixture_message())])
                (d/name).write_bytes(title.compress(payload))
            self.assertEqual(title.generate(root, "v1.2.3"), 0)
            self.assertFalse((root/"texts"/name.lower()).exists())
            (root/"dlc"/"Mals"/name).unlink()
            own = root/"texts"/name.lower()
            own.write_bytes(b"custom translation")
            self.assertEqual(title.generate(root, "v1.2.3"), 0)
            self.assertEqual(own.read_bytes(), b"custom translation")

    def test_easy_setup_incremental_update_refreshes_title_and_stamp_without_reselection(self):
        # Run the real setup/update assembly path with a synthetic .nup. Only
        # heavyweight compilation/HDR/shader work is stubbed by this fixture.
        from test_wonder_recomplauncher_nup import ArchiveTests
        import test_wonder_nup_index as fix
        case = ArchiveTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        key = "EUen.Product.110.sarc.zs"
        game = {**fix.GAME, "Mals/" + key: (title.compress(archive()), False)}
        fix.write_nup(case.game, [(0x040015100B514001, 0,
                      {"main": fix.module(fix.BUILD_ID), "main.npdm": b"npdm"}, game)])
        for i, tag in enumerate(("v0.1.4-alpha.1", "v0.1.4-alpha.2")):
            case.prepare(tag, with_input=(i == 0))
            result = members(title.decompress((case.out / "texts" / key.lower()).read_bytes()))
            self.assertEqual(strings(result[title.MEMBER])["T_Version"], z(tag))
            self.assertEqual((case.out / "wondershot_version.txt").read_text().splitlines()[0], "version=" + tag)
            self.assertTrue((case.out / "wondershot_romfs.idx").exists())

    def test_direct_index_reads_the_owned_resource_without_extraction(self):
        import test_wonder_nup_index as fix
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            name = "EUen.Product.110.sarc.zs"
            packed = title.compress(archive())
            content = {**fix.GAME, "Mals/"+name: (packed, False)}
            its_nup = root/"game.nup"
            fix.write_nup(its_nup, [(0x040015100B514001,0,{"main":fix.module(fix.BUILD_ID)},content)])
            out = root/"out"
            out.mkdir()
            source = builder.DirectSource(str(its_nup), str(out))
            try:
                source.write(str(out))
            finally:
                source.nup.f.close()
            self.assertEqual(title.generate(out, "v1.2.3-beta.9"),1)
            d = members(title.decompress((out/"texts"/name.lower()).read_bytes()))
            self.assertEqual(strings(d[title.MEMBER])["T_Version"], z("v1.2.3-beta.9"))
            self.assertFalse((out/"romfs").exists())


if __name__ == "__main__":
    unittest.main()
