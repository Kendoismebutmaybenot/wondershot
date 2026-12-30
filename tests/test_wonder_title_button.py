"""The title screen's "PC settings" cogwheel: the files nx2/wonder_title_button.py makes and the host's side of a press
(host/wonder_title_button.c, host/wonder_pc_menu.c). Made-up sequences, textures and guest memory; no game data."""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import wonder_title_button as B  # noqa: E402
import wonder_title_version as V  # noqa: E402
from srccut import block  # noqa: E402
from test_text_assets import sarc  # noqa: E402

RUN_ALL_MODULES = ["zstandard"]

CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


def sequence(links=B.LINKS, name=B.OLD_NAME, third_kind=1, hash_of=None):
    """An AINB with only what patch_sequence reads: 9 nodes, node 3 the launch module with its two links"""
    strings = bytearray(b"\0")

    def string(s):
        at = len(strings)
        strings.extend(s.encode() + b"\0")
        return at

    node_name, path, category = string(name), string(name + ".ainb"), string("Sequence")
    commands = [string("Cancel"), string("ToSwitch")]
    head = 0x74 + 24
    body = head + 9 * 0x3C
    entries_at = body + 48 + 96 + 20 + 4 * len(links)
    node_body = bytearray(48 + 96) + bytes((0, 0, 0, 0, 0, 0, len(links), 0)) + bytes(12)
    for k in range(4, 10):
        node_body[48 + 96 + 2 * k + 1] = len(links)
    node_body += b"".join(struct.pack("<I", entries_at + 8 * i) for i in range(len(links)))
    node_body += b"".join(struct.pack("<2I", *link) for link in links)
    transitions = body + len(node_body)
    kinds = [(0, commands[0])] * 4 + [(0, commands[0]), (0, commands[1]), (third_kind, commands[0])]
    at = transitions + 4 * len(kinds)
    offsets, records = [], b""
    for kind, command in kinds:
        offsets.append(at)
        record = struct.pack("<I", kind) + (struct.pack("<I", command) if kind == 0 else b"")
        records += record
        at += len(record)
    modules = at
    table = struct.pack("<I", 1) + struct.pack("<3I", path, category, 1)
    string_pool = modules + len(table)
    out = bytearray(head)
    out[:4] = b"AIB "
    for where, value in ((4, 0x408), (0x0C, 1), (0x10, 9), (0x24, string_pool), (0x50, transitions), (0x5C, modules)):
        struct.pack_into("<I", out, where, value)
    for i in range(9):
        node = bytearray(0x3C)
        struct.pack_into("<HH", node, 0, 0, i)
        if i == B.NODE_INDEX:
            node[6] = 6
            struct.pack_into("<2I", node, 8, node_name, B.mm3((hash_of or name).encode()))
            struct.pack_into("<I", node, 20, body)
        out += node
    out += node_body + struct.pack("<%dI" % len(offsets), *offsets) + records + table + strings
    return bytes(out)


def bntx(side=B.SIDE, fmt=0x1D01, mips=1):
    """A BNTX with one texture record of the fields texture() reads, the pixels after it"""
    name = B.TEXTURE.encode()
    size = len(B.encode_bc4(bytes(B.SIDE * B.SIDE), B.SIDE, B.SIDE, 3))
    brti, names, pointers, data = 0x40, 0x100, 0x140, 0x200
    out = bytearray(data + size + 64)
    out[brti:brti + 4] = b"BRTI"
    out[brti + 0x11] = 2
    struct.pack_into("<H", out, brti + 0x16, mips)
    struct.pack_into("<7I", out, brti + 0x1C, fmt, 0, side, side, 1, 1, 3)
    struct.pack_into("<I", out, brti + 0x50, size)
    struct.pack_into("<Q", out, brti + 0x60, names)
    struct.pack_into("<Q", out, brti + 0x70, pointers)
    struct.pack_into("<H", out, names, len(name))
    out[names + 2:names + 2 + len(name)] = name
    struct.pack_into("<Q", out, pointers, data)
    return bytes(out)


class Sequence(unittest.TestCase):
    def test_node_three_runs_the_options_and_returns_to_the_title(self):
        src = sequence()
        out = B.patch_sequence(src)
        self.assertEqual(len(out), len(src))
        u32 = lambda at: struct.unpack_from("<I", out, at)[0]
        strings, node = u32(0x24), 0x74 + 24 + 3 * 0x3C
        text = lambda at: out[strings + at:out.index(0, strings + at)].decode()
        self.assertEqual((text(u32(node + 8)), u32(node + 12)), ("UISeq_Option.module", B.mm3(b"UISeq_Option.module")))
        self.assertEqual(text(u32(u32(0x5C) + 4)), "UISeq_Option.module.ainb")
        links = u32(node + 20) + 48 + 96
        self.assertEqual([out[links + 2 * k] for k in range(10)], [0, 0, 0, 1, 0, 0, 0, 0, 0, 0])
        self.assertEqual([out[links + 2 * k + 1] for k in range(10)], [0, 0, 0, 0, 1, 1, 1, 1, 1, 1])
        self.assertEqual(struct.unpack_from("<2I", out, u32(links + 20)), (1, 6))

    def test_mm3_as_the_game_stores_it(self):
        self.assertEqual(B.mm3(B.OLD_NAME.encode()), 0x703622A3)
        self.assertEqual(B.mm3(B.NEW_NAME.encode()), 0xF72708E5)

    def test_anything_else_is_left_alone(self):
        for other in (sequence(links=((1, 4), (2, 5))), sequence(name="_LocalModule_000000000000.module"),
                      sequence(third_kind=0), sequence(hash_of="other"), B.patch_sequence(sequence()), b"AIB " + bytes(200)):
            with self.assertRaises(ValueError):
                B.patch_sequence(other)

    def test_the_pack_keeps_its_size_and_other_files(self):
        pack = sarc([(B.SEQUENCE, sequence()), (B.OPTION, b"options"), ("Other/a", b"kept")])
        out = B.patch_pack(pack)
        self.assertEqual(len(out), len(pack))
        named = {n: out[a:b] for n, (a, b) in B.members(out).items()}
        self.assertEqual(named[B.SEQUENCE], B.patch_sequence(sequence()))
        self.assertEqual((named[B.OPTION], named["Other/a"]), (b"options", b"kept"))
        with self.assertRaisesRegex(ValueError, "UISeq_Option"):
            B.patch_pack(sarc([(B.SEQUENCE, sequence())]))


BUTTON = "blyt/LSwitchBtn.bflyt"


def balloon(x=-6, one=-0.5, two=-0.7):
    """Synthetic line panes and centre materials with the fields the patch checks."""
    mat = bytearray(12 + 28 * 4)
    for index, name, shift in ((8, b"W_BGC ", one), (11, b"W_BGShC ", one),
                               (24, b"W_BGTwoC ", two), (27, b"W_BGShTwoC ", two)):
        struct.pack_into("<I", mat, 12 + index * 4, len(mat))
        mat.extend(struct.pack("<28s20x5f36x", name, shift, 0, 0, 1.2, 1.2))
    struct.pack_into("<4sIH", mat, 0, b"mat1", len(mat), 28)
    panes = b"".join(struct.pack("<4sI4x32sff32x", b"pan1", 84, name, x, -140)
                     for name in (b"N_LineOne", b"N_LineTwo"))
    return struct.pack("<4s2xH4xIH2x", b"FLYT", 20, 20 + len(mat) + len(panes), 3) + mat + panes


class Picture(unittest.TestCase):
    def test_balloon_moves_with_its_text_and_recentres_both_tails(self):
        self.assertEqual(B.center_balloon(balloon()), balloon(18, 0, 0))
        for other in (balloon(x=1), balloon(two=0), balloon().replace(b"N_LineOne", b"N_Missing")):
            with self.assertRaises(ValueError):
                B.center_balloon(other)

    def test_the_tiling_covers_each_place_once(self):
        self.assertEqual(sorted(B.gob_offset(x, y) for y in range(8) for x in range(64)), list(range(512)))
        # (the Switch 2 order: x4 above y0 and y1, then y2 and x5)
        self.assertEqual([B.gob_offset(*p) for p in ((1, 0), (0, 1), (0, 2), (16, 0), (0, 4), (32, 0))],
                         [1, 16, 32, 64, 128, 256])
        wide, high, block_height = B.surface_blocks(B.SIDE, B.SIDE, 3)
        seen = {B.block_offset(x, y, wide, block_height) for y in range(high) for x in range(wide)}
        self.assertEqual(len(seen), wide * high)
        self.assertEqual(len(B.encode_bc4(bytes(B.SIDE * B.SIDE), B.SIDE, B.SIDE, 3)), 0x14000)

    def test_bc4_round_trip(self):
        ramp = bytes((x + y) % 256 for y in range(B.SIDE) for x in range(B.SIDE))
        for image in (ramp, B.draw_cog()):
            back = B.decode_bc4(B.encode_bc4(image, B.SIDE, B.SIDE, 3), B.SIDE, B.SIDE, 3)
            self.assertLessEqual(max(abs(a - b) for a, b in zip(image, back)), 255 // 7 if image is not ramp else 4)

    def test_the_cog(self):
        cog = B.draw_cog()
        at = lambda x, y: cog[y * B.SIDE + x]
        self.assertEqual((at(150, 150), at(150, 90), at(150, 45), at(0, 0)), (0, 255, 255, 0))   # hole, ring, tooth, out
        self.assertEqual(at(150 + 40, 150 - 97), 0)   # (between two teeth)
        self.assertEqual(cog, bytes(cog[(B.SIDE - 1 - y) * B.SIDE + x] for y in range(B.SIDE) for x in range(B.SIDE)))

    def test_only_the_picture_and_balloon_change(self):
        archive = sarc([("timg/__Combined.bntx", bntx()), (BUTTON, balloon())])
        cog = B.draw_cog()
        out = B.patch_layout(archive, cog)
        self.assertEqual(len(out), len(archive))
        start, end = B.members(archive)["timg/__Combined.bntx"]
        data, size, log2 = B.texture(out[start:end], B.TEXTURE)
        expected = bytearray(archive)
        a, b = B.members(archive)[BUTTON]
        expected[a:b] = balloon(18, 0, 0)
        self.assertEqual(out[:start + data], expected[:start + data])
        self.assertEqual(out[start + data + size:], expected[start + data + size:])
        self.assertEqual(out[start + data:start + data + size], B.encode_bc4(cog, B.SIDE, B.SIDE, log2))
        for other in (bntx(side=200), bntx(fmt=0x1A01), bntx(mips=2)):
            with self.assertRaises(ValueError):
                B.patch_layout(sarc([("timg/__Combined.bntx", other), (BUTTON, balloon())]), cog)

    def test_folder_has_every_shape_and_stamps_last(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = B.compress(sarc([(B.SEQUENCE, sequence()), (B.OPTION, b"o")]))
            layout = B.compress(sarc([("timg/__Combined.bntx", bntx()), (BUTTON, balloon())]))
            (root / "wide_ui" / "21x9").mkdir(parents=True)
            table, lists = B.compress(screens()), B.compress(categories())
            out = root / "title_ui"
            opens = {B.SCREENS: "RSDB/UIScreen.Product.121.rstbl.byml.zs", B.CATEGORIES: "UI/LayoutArchiveCategory.Product.120.byml.zs"}
            readers = {B.PACK: [lambda: pack, lambda: pack], B.LAYOUT: [lambda: layout],
                       B.SCREENS: [lambda: table, lambda: table], B.CATEGORIES: [lambda: lists]}
            B.generate(readers, str(root / "wide_ui"), str(out), opens, say=lambda _: None)
            self.assertEqual((out / B.NAMES).read_text().split(), list(opens.values()))   # (the names the game opens)
            for name in ("version.txt", B.PACK, *opens.values(), "16x9/" + B.LAYOUT, "21x9/" + B.LAYOUT):
                self.assertTrue((out / name).is_file(), name)
            self.assertFalse((out / "32x9").exists())
            with self.assertRaisesRegex(ValueError, "differs"):
                B.generate({**readers, B.PACK: [lambda: pack, lambda: b"other"]}, str(root / "wide_ui"), str(out), opens)
            self.assertFalse(out.exists())
            with self.assertRaises(ValueError):   # (a copy that does not say which it opens: no button, not one that opens nothing)
                B.generate(readers, str(root / "wide_ui"), str(out), {}, say=lambda _: None)
            self.assertFalse(out.exists())


def byml(tree):
    """A version 7 BYML of dicts, lists and strings; equal lists share one node, as in the game's files"""
    keys, strings = set(), set()

    def collect(v):
        if isinstance(v, str):
            strings.add(v)
        elif isinstance(v, dict):
            keys.update(v)
            for each in v.values():
                collect(each)
        else:
            for each in v:
                collect(each)

    collect(tree)
    keys, strings = sorted(keys), sorted(strings)

    def table(names):
        blobs = [n.encode() + b"\0" for n in names]
        offsets, at = [], 4 + 4 * (len(names) + 1)
        for blob in blobs:
            offsets.append(at)
            at += len(blob)
        out = struct.pack("<I%dI" % (len(names) + 1), 0xC2 | len(names) << 8, *offsets, at) + b"".join(blobs)
        return out + bytes(-len(out) % 4)

    out = bytearray(struct.pack("<4sIII", b"YB\x07\x00", 0, 0, 0))
    struct.pack_into("<I", out, 4, len(out))
    out += table(keys)
    struct.pack_into("<I", out, 8, len(out))
    out += table(strings)
    shared = {}

    def node(v):
        """(type, value) of v, writing its node first"""
        if isinstance(v, str):
            return 0xA0, strings.index(v)
        if isinstance(v, dict):
            items = [(keys.index(k), node(v[k])) for k in sorted(v)]
            at = len(out)
            out.extend(struct.pack("<I", 0xC1 | len(items) << 8))
            for key, (kind, value) in items:
                out.extend(struct.pack("<II", key | kind << 24, value))
            return 0xC1, at
        key = tuple(v) if all(isinstance(x, str) for x in v) else None
        if key is not None and key in shared:
            return 0xC0, shared[key]
        items = [node(x) for x in v]
        at = len(out)
        out.extend(struct.pack("<I", 0xC0 | len(items) << 8) + bytes(k for k, _ in items) + bytes(-len(items) % 4))
        out.extend(struct.pack("<%dI" % len(items), *(value for _, value in items)))
        if key is not None:
            shared[key] = at
        return 0xC0, at

    struct.pack_into("<I", out, 12, node(tree)[1])
    return bytes(out)


def screens(option=B.SCREEN_CATEGORIES, shared=B.WITH_TITLE):
    return byml([{"Name": "Option", "ArchiveCategory": list(option)},
                 {"Name": "Pause", "ArchiveCategory": list(B.SCREEN_CATEGORIES)},
                 {"Name": "Other", "ArchiveCategory": list(shared)}])


def categories(title=("LCmnBtn", "LZanki", "Title"), common=("LCmnBtn", "LZanki")):
    return byml({"Common": list(common), "Title": list(title), "WorldMap": ["LOptionParts", "Option"]})


def read(data):
    """{screen name or list name: names}"""
    t = B.Byml(data, "test")
    if data[t.root] == 0xC1:
        return {k: t.names(t.u32(where)) for k, (_, where) in t.dictionary(t.root).items()}
    rows = [t.dictionary(t.u32(where)) for _, where in t.array(t.root)]
    return {t.strings[t.u32(r["Name"][1])]: t.names(t.u32(r["ArchiveCategory"][1])) for r in rows}


class Tables(unittest.TestCase):
    def test_the_options_screen_is_made_on_the_title_too(self):
        before, after = screens(), B.patch_screens(screens())
        self.assertEqual(len(after), len(before))
        self.assertEqual(read(after), {"Option": B.WITH_TITLE, "Pause": B.SCREEN_CATEGORIES, "Other": B.WITH_TITLE})
        self.assertEqual(sum(a != b for a, b in zip(before, after)) <= 4, True)

    def test_the_title_loads_its_layouts(self):
        before, after = categories(), B.patch_categories(categories())
        self.assertEqual(len(after), len(before))
        self.assertEqual(read(after), {"Common": ("LCmnBtn", "LZanki"), "Title": ("Option", "LOptionParts", "Title"),
                                       "WorldMap": ("LOptionParts", "Option")})

    def test_other_tables_are_left_alone(self):
        for bad in (screens(option=("WorldMap",)), screens(shared=("Title",)), b"nothing"):
            with self.assertRaises(ValueError):
                B.patch_screens(bad)
        for bad in (categories(title=("Title",)), categories(common=("LZanki",)),
                    categories(title=("LCmnBtn", "LZanki", "Option"))):
            with self.assertRaises(ValueError):
                B.patch_categories(bad)


class Labels(unittest.TestCase):
    def test_the_text_is_the_menus_own_translation(self):
        catalog = (ROOT / "gpu/vk/menu_i18n.h").read_text(encoding="utf-8")
        rows = dict(re.findall(r'lang\("([\w-]+)", "[^"]*", (k\w+)\)', catalog))
        said = {code: re.search(r"inline constexpr Entry %s\[\] = \{.*?\{\"PC Settings\", \"([^\"]*)\"\}" % table,
                                catalog, re.S).group(1) for code, table in rows.items()}
        said["en"] = "PC settings"
        codes = {"CNzh": "zh-Hans", "TWzh": "zh-Hant", "JPja": "ja", "KRko": "ko", "EUde": "de", "EUen": "en", "USen": "en",
                 "EUes": "es", "USes": "es-419", "EUfr": "fr", "USfr": "fr", "EUit": "it", "EUnl": "nl", "EUpl": "pl",
                 "EUpt": "pt-PT", "USpt": "pt-BR", "EUru": "ru", "THth": "th"}
        self.assertEqual(V.BUTTON_TEXT, {prefix: said[code].replace("\u200b", "") for prefix, code in codes.items()})


HOS = r'''#pragma once
#include <stdint.h>
#include <string.h>
#include <stddef.h>
typedef struct { uint64_t x[32]; } Ctx;
static uint8_t mem[0x10000];
static uint64_t rd(uint64_t a, int n) { uint64_t v = 0; memcpy(&v, mem + a, n); return v; }
#define recomp_load8(c, a) rd(a, 1)
#define recomp_load64(c, a) rd(a, 8)
#define recomp_store8(c, a, v) (mem[a] = (uint8_t)(v))
#define hos_log(...) (printf(__VA_ARGS__), puts(""))
'''
WINDOWS = r'''#pragma once
#include <stdio.h>
#define INVALID_FILE_ATTRIBUTES 0xffffffffu
static unsigned GetFileAttributesA(const char *p) { FILE *f = fopen(p, "rb"); if (!f) return INVALID_FILE_ATTRIBUTES; fclose(f); return 0; }
'''
MAIN = r'''
#include "wonder_title_button.c"
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static const char *mod_file;
static int asked, session;
int hos_mods_file(const char *rel, char *out, size_t cap) { (void)out, (void)cap; return mod_file && strstr(rel, mod_file); }
int hos_coop_session(void) { return session; }
void hos_pcm_title_ask(void) { asked++; }
enum { SCREEN = 0x1000, OTHER = 0x1100, BUF = 0x2000 };
static const char *press(uint64_t screen, const char *result) {
    strcpy((char *)mem + BUF, result), hos_title_ui_name(0, screen, BUF);
    return (const char *)mem + BUF;
}
int main(int argc, char **argv) {
    char image[600], path[1024];
    const uint64_t title = TITLE_VTABLE;
    const char *const screens = argv[2], *const lists = argv[3];
    memcpy(mem + SCREEN, &title, 8);
    snprintf(image, sizeof image, "%s/image.bin", argv[1]);
    if (argc == 2) {   /* (files that do not say which tables they are for) */
        hos_title_ui_init(image, 0);
        CHECK(!hos_title_ui_romfs("Pack/PostResident.pack.zs", path, sizeof path));
        CHECK(!strcmp(press(SCREEN, "Switch"), "Switch") && !asked);
        return 0;
    }
    hos_title_ui_init("nowhere/image.bin", 0);
    CHECK(!hos_title_ui_romfs("Pack/PostResident.pack.zs", path, sizeof path));
    CHECK(!strcmp(press(SCREEN, "Switch"), "Switch") && !asked);   /* (no files: the game's button) */
    static const char *const its[] = {"Pack/PostResident", "Layout/LSwitchBtn", "RSDB/UIScreen", "UI/LayoutArchiveCategory"};
    for (int i = 0; i < 4; i++) {
        mod_file = its[i], hos_title_ui_init(image, 0);
        CHECK(!hos_title_ui_romfs("Pack/PostResident.pack.zs", path, sizeof path));
        CHECK(!strcmp(press(SCREEN, "Switch"), "Switch") && !asked);
    }
    mod_file = 0, hos_title_ui_init(image, "32x9");   /* (a shape with no file) */
    CHECK(!hos_title_ui_romfs("Pack/PostResident.pack.zs", path, sizeof path));
    for (int wide = 0; wide < 2; wide++) {
        hos_title_ui_init(image, wide ? "21x9" : 0);
        CHECK(hos_title_ui_romfs("Pack/PostResident.pack.zs", path, sizeof path) && strstr(path, "title_ui/Pack/PostResident"));
        CHECK(hos_title_ui_romfs(screens, path, sizeof path) && strstr(path, "title_ui/RSDB/"));
        CHECK(hos_title_ui_romfs(lists, path, sizeof path) && strstr(path, "title_ui/UI/"));
        CHECK(hos_title_ui_romfs("Layout/LSwitchBtn.Nin_Ounce_NVN2.blarc.zs", path, sizeof path) &&
              strstr(path, wide ? "title_ui/21x9/Layout/" : "title_ui/16x9/Layout/"));
        CHECK(!hos_title_ui_romfs("Layout/Title.Nin_Ounce_NVN2.blarc.zs", path, sizeof path));
        CHECK(!hos_title_ui_romfs("RSDB/UIScreen.Product.100.rstbl.byml.zs", path, sizeof path));
    }
    CHECK(!strcmp(press(SCREEN, "Upgrade"), "Upgrade") && !strcmp(press(SCREEN, "SwitchX"), "SwitchX") && !asked);
    CHECK(!strcmp(press(OTHER, "Switch"), "Switch") && !asked);   /* (another screen's) */
    CHECK(!strcmp(press(SCREEN, "Switch"), "Switch") && asked == 1);
    session = 1;
    CHECK(!strcmp(press(SCREEN, "Switch"), "BackToDecideKey") && asked == 1);
    return 0;
}
'''

# hos_pcm_open, hos_pcm_destroy and pcm_page_key of wonder_pc_menu.c, cut out and compiled with stand-ins
PCM = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { uint64_t x[32]; } Ctx;
typedef struct MkwVkPcItem { char key[48], label[160], value[160], note[384]; int kind, flags, raw, lo, hi; } MkwVkPcItem;
@@ENUMS@@
enum { PCM_STOCK = -2 };
static int64_t now = 1;
static int64_t hos_now_ns(void) { return now; }
static uint64_t pcm_screen;
static int pcm_page = PCM_STOCK, pcm_depth, pcm_queued, pcm_focus_want, pcm_skip_dir, pcm_listening, pcm_input_quiet, pcm_quiet;
static int pcm_cursor_at, pcm_count, pcm_skip_calls, pcm_skip_wait, pcm_focus_calls;
static char pcm_cursor_key[48];
static int saves, backs, queued_page = -9;
static int pcm_is_options(Ctx *c, uint64_t screen) { (void)c, (void)screen; return 1; }
#define recomp_load64(c, a) ((void)(c), (uint64_t)(a) == 7 ? (uint64_t)PCM_OPTION_VTABLE : 0)
static int pcm_ach_asked, pcm_ach_direct, guides;
void pcm_guide_back(Ctx *c) { (void)c; guides++; }
static void rx_pc_menu_save(void) { saves++; }
static void pcm_title(Ctx *c, uint64_t screen, int page) { (void)c, (void)screen, (void)page; }
static void pcm_queue(int page, int pos) { (void)pos; queued_page = page, pcm_page = page; }
static int pcm_focused_option(Ctx *c, uint64_t screen) { (void)c, (void)screen; return 0x100; }
static void pcm_sound(Ctx *c, uint64_t screen, uint64_t event) { (void)c, (void)screen, (void)event; }
static void pcm_sound_decide(Ctx *c, uint64_t screen) { (void)c, (void)screen; }
static void pcm_back(void) { backs++; }
static int rx_pc_menu_item(int page, int at, MkwVkPcItem *it) { (void)page, (void)at, (void)it; return 0; }
static int rx_pc_menu_input(int page, int at, int input, int *open) { (void)page, (void)at, (void)input, (void)open; return 0; }
static int hos_plain_texts;
static int hos_text_input(const char *a, const char *b, const char *d, int e, int f, char *out, size_t cap) {
    (void)a, (void)b, (void)d, (void)e, (void)f, (void)out, (void)cap; return 0; }
static int rx_pc_menu_text(int page, int at, const char *t) { (void)page, (void)at, (void)t; return 0; }
static int pcm_page_count(int page) { (void)page; return 1; }
static void pcm_refresh(Ctx *c, uint64_t screen) { (void)c, (void)screen; }
static void pcm_open_page(int page, int from) { (void)page, (void)from; }
static int pcm_follow_row(int page, int at, int count, const char *key, int *n) { (void)page, (void)at, (void)count, (void)key, (void)n; return -1; }
static void pcm_repage(Ctx *c, uint64_t s, int at, int to, int n, const char *key) { (void)c, (void)s, (void)at, (void)to, (void)n, (void)key; }
@@STATE@@
@@OPEN@@
@@DESTROY@@
@@KEY@@
static void open_screen(Ctx *c) { queued_page = -9, pcm_page = PCM_STOCK, pcm_depth = 0; hos_pcm_open(c, 7); }
int main(void) {
    Ctx c;
    memset(&c, 0, sizeof c);
    open_screen(&c);
    CHECK(queued_page == -9 && !pcm_title_direct);   /* (an ordinary Options) */
    hos_pcm_title_ask(), open_screen(&c);
    CHECK(queued_page == MKWVK_PCM_LIST && pcm_title_direct);
    CHECK(!pcm_page_key(&c, 7, PCM_KEY_B) && saves == 1 && !backs);   /* (B on the list: the game closes the screen) */
    pcm_page = 3, pcm_depth = 1;
    CHECK(pcm_page_key(&c, 7, PCM_KEY_B) && backs == 1);   /* (B on a category: back to the list) */
    hos_pcm_destroy(&c, 7);
    CHECK(!pcm_title_direct);
    open_screen(&c);
    CHECK(queued_page == -9 && !pcm_title_direct);   /* (the ask is used once) */
    pcm_page = MKWVK_PCM_LIST;
    CHECK(pcm_page_key(&c, 7, PCM_KEY_B) && backs == 2);   /* (the list reached from the game's: back to the game's) */
    hos_pcm_title_ask(), now += 11000000000LL, open_screen(&c);
    CHECK(queued_page == -9 && !pcm_title_direct);   /* (an ask nothing followed has run out) */
    pcm_ach_asked = 1, open_screen(&c);   /* (the pause menus' Achievements: its page at once, and B closes the screen) */
    CHECK(queued_page == MKWVK_PCM_ACH && pcm_ach_direct && !pcm_ach_asked);
    CHECK(!pcm_page_key(&c, 7, PCM_KEY_B) && backs == 2);
    guides = 0, hos_pcm_destroy(&c, 7);
    CHECK(!pcm_ach_direct && guides == 1);   /* (the game's key guide as it was) */
    open_screen(&c);
    CHECK(queued_page == -9);
    return 0;
}
'''


class Host(unittest.TestCase):
    def build(self, tmp, files, main, *args):
        for name, text in files.items():
            (tmp / name).write_text(text, encoding="utf-8", newline="\n")
        (tmp / "main.c").write_text(main, encoding="utf-8", newline="\n")
        exe = tmp / ("t.exe" if os.name == "nt" else "t")
        subprocess.run([CC, "-std=gnu11", "-Wall", "-Wextra", "-Wno-unused", "-Wno-unused-parameter",
                        "-Wno-format-truncation", "-Wno-sign-compare", "-Werror", "-I", str(tmp), str(tmp / "main.c"), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout)

    @unittest.skipUnless(CC, "no C compiler")
    def test_files_served_and_a_press_told(self):
        with tempfile.TemporaryDirectory(prefix="title-host-") as tmp:
            tmp = Path(tmp)
            source = (ROOT / "host/wonder_title_button.c").read_text(encoding="utf-8")
            files = {"hos.h": HOS, "windows.h": WINDOWS, "wonder_title_button.c": source}
            # The Switch 2 Edition's own files, and those of its add-on 1.2.1: other numbers, and not the same for both tables
            for screens, lists in (("110", "110"), ("121", "120")):
                game = tmp / screens
                tables = "RSDB/UIScreen.Product.%s.rstbl.byml.zs" % screens, "UI/LayoutArchiveCategory.Product.%s.byml.zs" % lists
                for name in (B.PACK, *tables, "16x9/" + B.LAYOUT, "21x9/" + B.LAYOUT):
                    B.write(str(game / B.FOLDER / name), b"x")
                B.write(str(game / B.FOLDER / B.STAMP), (B.VERSION + "\n").encode())
                B.write(str(game / B.FOLDER / B.NAMES), "".join(n + "\n" for n in tables).encode())
                self.build(tmp, files, MAIN, str(game), *tables)
            (game / B.FOLDER / B.NAMES).unlink()
            self.build(tmp, files, MAIN, str(game))

    @unittest.skipUnless(CC, "no C compiler")
    def test_the_options_open_on_pc_settings(self):
        source = (ROOT / "host/wonder_pc_menu.c").read_text(encoding="utf-8")
        api = (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
        enums = [re.search(r"^enum \{ %s[^}]*\};" % first, text, re.M).group(0) for first, text in (
            ("PCM_KEY_UP = 0", source), ("MKWVK_PCM_LIST = -1", api), ("MKWVK_PCM_HEADING,", api),
            ("MKWVK_PCM_LEFT,", api), ("MKWVK_PCM_DID_CHANGE = 1,", api), ("PCM_OPTION_VTABLE =", source))]
        enums.append(re.search(r"^enum \{\s*MKWVK_PCM_GREY[^}]*\};", api, re.M).group(0))
        enums += re.findall(r"^#define PCM_SND_\w+ \w+", source, re.M)
        state = re.search(r"^static int pcm_coop_asked.*?^void hos_pcm_title_ask\(void\) \{[^\n]*\}", source, re.M | re.S)
        code = PCM.replace("@@ENUMS@@", "\n".join(enums)).replace("@@STATE@@", state.group(0))
        code = code.replace("@@OPEN@@", block(source, "void hos_pcm_open("))
        code = code.replace("@@DESTROY@@", block(source, "void hos_pcm_destroy("))
        code = code.replace("@@KEY@@", block(source, "static int pcm_page_key("))
        with tempfile.TemporaryDirectory(prefix="title-pcm-") as tmp:
            self.build(Path(tmp), {}, code)


if __name__ == "__main__":
    unittest.main()
