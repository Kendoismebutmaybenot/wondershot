"""The Achievements and Quit Game buttons of Wonder's pause menus (issue #76): the files nx2/wonder_quit_button.py makes, the calls in the lifted
code and the host's side of a press. Made-up layouts, tables, code and guest memory; no game data."""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import oot_patches as P  # noqa: E402
import wonder_quit_button as Q  # noqa: E402
import wonder_wide_ui as ui  # noqa: E402
from test_wonder_wide_ui import layout, material, pane, picture, sarc_many, section  # noqa: E402

RUN_ALL_MODULES = ["zstandard"]

CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
TABLE = "ResourceSizeTable.Product.110.Nin_Ounce_NVN2.rsizetable.zs"


def text(s):
    return Q.STRING, s


def button(pane_name, name, result):
    return Q.DICT, {"PaneName": text(pane_name), "UniqueName": text(name), "Shown": (0xD0, 1),
                    "DecideInfoGenerateTable": (Q.DICT, {"EnumValue": text(result), "GameData": text("Result"),
                                                         "IsSetGameData": (0xD0, 1)})}


STOCK = {"Pause": [("L_BtnContinue", "BtnContinue", "Continue"), ("L_BtnExit", "BtnExit", "Out"), ("L_HelpBtn", "HelpBtn", "Help"),
                   ("L_OptionBtn", "OptionBtn", "Option")],
         "MainMenu": [("L_TitleBtn", "TitleBtn", "BackToTitle"), ("L_SaveBtn", "SaveBtn", "Save")]}


def params(name):
    return Q.byml_save(7, (Q.DICT, {"ButtonInfoGenerateTable": (Q.ARRAY, [button(*b) for b in STOCK[name]]),
                                    "Scale": (0xD2, 0x3F800000), "Time": (0xD4, struct.pack("<q", -5)), "None": (0xFF, 0)}))


def menu(name):
    """A layout with every pane the button's table names; the button above it has a part's child of its own"""
    above = {"Pause": "L_BtnExit", "MainMenu": "L_TitleBtn"}[name]
    start, end = section(b"pas1", b""), section(b"pae1", b"")
    parts = [pane(b"pan1", "RootPane"), start]
    for i, moved in enumerate(Q.MENUS[name][0]):
        parts.append(pane(b"prt1", moved, x=5.0, y=-100.0 * i))
        if moved == above:
            parts += [start, pane(b"pan1", "N_Child", y=3.0), end]
    group = section(b"grp1", Q.STATE.encode().ljust(34, b"\0") + struct.pack("<H", len(Q.ICONS)) +
                    b"".join(p.encode().ljust(24, b"\0") for p in Q.ICONS))
    return layout(parts + [pane(b"pan1", "N_Other", y=9.0), end] + ([group] if name == "Pause" else []))


def icons_animation(order=("L_HelpBtn", "L_OptionBtn", "L_PlayerChangeBtn", "L_AmiiboBtn")):
    """The animation that places the course menu's icons: a pane's place and whether it shows"""
    entries = []
    for i, name in enumerate(order):
        place = b"FLPA" + struct.pack("<IIBBBxHxxIfff", 1, 12, 0, 0, 2, 1, 12, 0.0, 7.0 * i, 0.0)
        shown = b"FLVI" + struct.pack("<IIBBBxHxxIfI", 1, 12, 0, 0, 1, 1, 12, 0.0, i & 1)
        entries.append(name.encode().ljust(28, b"\0") + struct.pack("<BBxxII", 2, 0, 40, 40 + len(place)) + place + shown)
    at, offsets = 20 + 4 * len(entries), []
    for entry in entries:
        offsets.append(at)
        at += len(entry)
    body = struct.pack("<HBxHHI", 2, 0, 0, len(entries), 20) + struct.pack("<%dI" % len(offsets), *offsets) + b"".join(entries)
    parts = section(b"pat1", bytes(16)) + section(b"pai1", body)
    return b"FLAN\xff\xfe\x14\0" + struct.pack("<IIHH", 9, 0x14 + len(parts), 2, 0) + parts


def icon_places(animation):
    """{pane: (its places' keys, whether it shows as stored)}"""
    pai, out = animation.index(b"pai1"), {}
    count, table = struct.unpack_from("<HI", animation, pai + 14)
    for start in struct.unpack_from("<%dI" % count, animation, pai + table):
        at = pai + start
        place, shown = (at + o for o in struct.unpack_from("<II", animation, at + 32))
        keys = struct.unpack_from("<H", animation, place + 16)[0]
        out[animation[at:at + 28].split(b"\0")[0].decode()] = (
            [struct.unpack_from("<ff", animation, place + 24 + 12 * k) for k in range(keys)],
            struct.unpack_from("<I", animation, shown + 28)[0])
    return out


def text_pane(name, size=1.0):
    """A text box's pane as the row's layout has them: its text's bytes, material, place, size"""
    body = bytearray(pane(b"txt1", name)[8:]).ljust(0xA0, b"\0")
    struct.pack_into("<HHH", body, 0x4C, 8, 8, 1)
    body[0x54] = 1
    struct.pack_into("<ff", body, 0x68, size, size)
    return section(b"txt1", bytes(body))


def usd(content):
    return section(b"usd1", content.ljust(16, b"\0"))


def row():
    """The Options row's layout: a material for each kind of pane, and user data after a pill and a text that shrinks"""
    start, end = section(b"pas1", b""), section(b"pae1", b"")
    one_material = material("M_One", (0, 0, 0, 1, 1))[8 + 8:]
    first = 12 + 4 * 2 - 0
    materials = section(b"mat1", struct.pack("<HHII", 2, 0, first, first + len(one_material)) + one_material * 2)
    shown = [picture("P_Icon", 80), picture("P_SelectionBG", 300, material=1), usd(b"round"), text_pane("T_Subject"),
             text_pane("T_SubjectSelect"), text_pane("T_SubjectHD"), usd(b"shrink"), text_pane("T_Selection")]
    parts = [materials, pane(b"pan1", "RootPane"), start, pane(b"pan1", "N_All"), start, pane(b"pan1", "N_Subject"), start, *shown, end, end, end]
    return bytes(bytearray(b"".join([layout(parts)])))


def panes(data):
    return [(ui.pane_name(data, at), *struct.unpack_from("<ff", data, at + 0x2C))
            for at, tag, _ in ui.sections(data) if tag in ui.PANE_TAGS]


class Files(unittest.TestCase):
    def test_parameters_survive_a_load_and_a_save(self):
        for name in Q.MENUS:
            data = params(name)
            version, root = Q.byml_load(data)
            self.assertEqual(version, 7)
            self.assertEqual(Q.byml_save(version, root), data)
            self.assertEqual(root[1]["Time"], (0xD4, struct.pack("<q", -5)))
        with self.assertRaises(ValueError):
            Q.byml_load(b"BY" + data[2:])

    def test_the_buttons_are_two_more_and_last(self):
        """No button of the game's is replaced, moved in the table or changed: its code goes by their places"""
        for name in Q.MENUS:
            before = Q.byml_load(params(name))[1][1]
            after = Q.byml_load(Q.add_entry(name, params(name)))[1][1]
            old, new = (root["ButtonInfoGenerateTable"][1] for root in (before, after))
            self.assertEqual(new[:-2], old)
            self.assertEqual({k: v for k, v in after.items() if k != "ButtonInfoGenerateTable"},
                             {k: v for k, v in before.items() if k != "ButtonInfoGenerateTable"})
            for (_, entry), (pane_name, unique, results) in zip(new[-2:], Q.BUTTONS):
                self.assertEqual((entry["PaneName"], entry["UniqueName"]), (text(pane_name), text(unique)))
                decide = entry["DecideInfoGenerateTable"][1]
                self.assertEqual(decide["EnumValue"], text(results[name]))
                self.assertEqual((decide["GameData"], decide["IsSetGameData"]), (text("Result"), (0xD0, 1)))
            with self.assertRaises(ValueError):
                Q.add_entry(name, Q.add_entry(name, params(name)))

    def test_the_panes_go_right_after_the_one_they_copy(self):
        after = {"Pause": {"L_BtnExit": ["N_Child", "L_QuitBtn", "N_Child"], "L_OptionBtn": ["L_AchBtn"]},
                 "MainMenu": {"L_TitleBtn": ["N_Child", "L_AchBtn", "N_Child", "L_QuitBtn", "N_Child"]}}
        for name, (moves, places, scales) in Q.MENUS.items():
            old, new = panes(menu(name)), panes(Q.add_pane(name, menu(name), params(name)))
            names, by_button = [n for n, _, _ in new], {b: p for p, b, _ in STOCK[name]}
            for source, follow in after[name].items():
                at = names.index(source)
                self.assertEqual(names[at + 1:at + 1 + len(follow)], follow)
            where = {n: (x, y) for n, x, y in new}
            left = list(new)
            for added, (button, right, up) in places.items():
                x, y = where[by_button[button]]
                self.assertEqual(where[added], (x + right, y + up))
                at = [n for n, _, _ in left].index(added)
                del left[at:at + (1 if button == "OptionBtn" else 2)]
            self.assertEqual(left, [(n, x + moves.get(n, (0.0, 0.0))[0], y + moves.get(n, (0.0, 0.0))[1]) for n, x, y in old])
            data = Q.add_pane(name, menu(name), params(name))
            sizes = {ui.pane_name(data, a): struct.unpack_from("<f", data, a + 0x44)[0] for a, t, _ in ui.sections(data) if t in ui.PANE_TAGS}
            self.assertEqual({n: round(v, 3) for n, v in sizes.items() if v != 1.0}, scales)
            self.assertEqual(struct.unpack_from("<I", data, 0xC)[0], len(data))
            self.assertEqual(struct.unpack_from("<H", data, 0x10)[0], len(list(ui.sections(data))))
            with self.assertRaises(ValueError):
                Q.add_pane(name, data, params(name))
            with self.assertRaises(ValueError):
                Q.add_pane(name, layout([pane(b"pan1", "RootPane")]), params(name))

    def test_no_two_buttons_overlap(self):
        """The big buttons keep a step of at least a button's drawn size (118 of the part's 128 high, 450 wide), all of them on the
        screen, and the course's row of icons stays under the column"""
        stock = {"Pause": {"L_BtnContinue": 255.0, "L_RetryBtn": -5.0, "L_BtnExit": -135.0},
                 "MainMenu": {"L_SaveBtn": -76.0, "L_TitleBtn": -204.0}}
        for name, big in stock.items():
            moves, places, _ = Q.MENUS[name]
            at = {n: (moves[n][0], y + moves[n][1]) for n, y in big.items()}
            by_button = {b: p for p, b, _ in STOCK[name]}
            for added, (button, right, up) in places.items():
                if by_button[button] in big:   # (not the icon)
                    x, y = at[by_button[button]]
                    at[added] = (x + right, y + up)
            self.assertEqual(len(at), 4)
            each = sorted(at.values())
            for i, (x, y) in enumerate(each):
                self.assertLess(abs(y) + 59, 540, name)
                for x2, y2 in each[i + 1:]:
                    self.assertTrue(abs(x - x2) >= 450 or abs(y - y2) >= 118.0, (name, each))

    def test_the_icons_stay_apart_in_every_set(self):
        """Achievements has a place in each set of icons the course's menu shows, last, a tile's width from the next"""
        before, after = icons_animation(), Q.place_icons(icons_animation())
        self.assertEqual(struct.unpack_from("<I", after, 0xC)[0], len(after))
        was, now = icon_places(before), icon_places(after)
        self.assertEqual(sorted(now), sorted([*was, "L_AchBtn"]))
        self.assertEqual({n: v[1] for n, v in now.items() if n in was}, {n: v[1] for n, v in was.items()})
        self.assertEqual(now["L_AchBtn"][1], 1)
        for frame, shown in enumerate((("L_PlayerChangeBtn", "L_OptionBtn", "L_HelpBtn"), ("L_PlayerChangeBtn",), Q.ICONS)):
            # (the last key at a frame or before it is its place)
            xs = [[x for at, x in now[n][0] if at <= frame][-1] for n in (*shown, "L_AchBtn")]
            self.assertEqual(xs, sorted(xs))
            for x, right in zip(xs, xs[1:]):
                self.assertGreaterEqual(right - x, 128 * Q.SMALL)
            self.assertTrue(all(abs(x) + 58 * Q.SMALL < 300 for x in xs), xs)
        with self.assertRaises(ValueError):
            Q.place_icons(after)
        data = Q.add_pane("Pause", menu("Pause"), params("Pause"))
        group = next(a for a, t, _ in ui.sections(data) if t == b"grp1")
        self.assertEqual(struct.unpack_from("<H", data, group + 42)[0], len(Q.ICONS) + 1)

    def test_the_options_row_gets_the_achievement_panes(self):
        before, after = row(), Q.add_row_panes(row())
        self.assertEqual(struct.unpack_from("<I", after, 0xC)[0], len(after))
        table = list(ui.sections(after))
        self.assertEqual(struct.unpack_from("<H", after, 0x10)[0], len(table))
        names = [n for n, _, _ in panes(after)]
        self.assertEqual(names, [n for n, _, _ in panes(before)] + [Q.ROW_PANE] + [p[0] for p in Q.ROW_PARTS])
        at = {ui.pane_name(after, a): (a, tag, i) for i, (a, tag, _) in enumerate(table) if tag in ui.PANE_TAGS}
        # (N_Ach is under N_All, and every level that opens closes)
        self.assertEqual([t for _, t, _ in table].count(b"pas1"), [t for _, t, _ in table].count(b"pae1"))
        self.assertEqual([t for _, t, _ in table[-3:]], [b"pae1"] * 3)
        for name in [Q.ROW_PANE] + [p[0] for p in Q.ROW_PARTS]:
            self.assertFalse(after[at[name][0] + 8] & 1, name)   # (hidden until the host shows it)
        mat = next(a for a, tag, _ in table if tag == b"mat1")
        count = struct.unpack_from("<H", after, mat + 8)[0]
        own = [p[0] for p in Q.ROW_PARTS if "white" in p[6]]
        self.assertEqual(count, 2 + len(own))
        for i in range(count):   # (each material still where its place says)
            start = mat + struct.unpack_from("<I", after, mat + 12 + 4 * i)[0]
            self.assertEqual(after[start:start + 28].rstrip(b"\0").decode(), (["M_One"] * 2 + own)[i])
        for name, source, x, y, width, height, more in Q.ROW_PARTS:
            a, tag, i = at[name]
            self.assertEqual(struct.unpack_from("<ff", after, a + 0x2C), (x, y))
            self.assertEqual(struct.unpack_from("<ff", after, a + 0x4C), (width, height))
            if tag == b"txt1":
                self.assertEqual(struct.unpack_from("<H", after, a + 0x54)[0], more["room"])
                self.assertEqual(after[table[i + 1][0] + 8:][:6], b"shrink")
            elif source == "P_SelectionBG":
                self.assertEqual(after[table[i + 1][0] + 8:][:5], b"round")
        with self.assertRaises(ValueError):
            Q.add_row_panes(after)

    def test_a_game_folder(self):
        with tempfile.TemporaryDirectory(prefix="quit-ui-") as tmp:
            romfs, out = Path(tmp) / "romfs", Path(tmp) / Q.FOLDER
            sizes = {"Pack/Bootup.Nin_Ounce_NVN2.pack": 5000, **{Q.PARAM % n: 700 for n in Q.MENUS},
                     **{"Layout/%s%s" % (n, ui.SUFFIX[:-3]): 900 for n in (*Q.MENUS, Q.ROW)}}
            table = b"RESTBL" + struct.pack("<IIII", 1, 160, len(sizes), 0) + b"".join(
                struct.pack("<II", crc, size) for crc, size in sorted((zlib.crc32(k.encode()), v) for k, v in sizes.items()))
            pack = sarc_many([(Q.PARAM % n, params(n)) for n in Q.MENUS] + [("Other.bin", b"other")])
            files = {Q.PACK: pack, "System/Resource/" + TABLE: table}
            for n in Q.MENUS:
                files["Layout/" + n + ui.SUFFIX] = sarc_many(
                    [("blyt/%s.bflyt" % n, menu(n)), ("anim/a.bflan", b"anim")] +
                    ([("anim/Pause_%s.bflan" % Q.STATE, icons_animation())] if n == "Pause" else []))
            files["Layout/" + Q.ROW + ui.SUFFIX] = sarc_many([("blyt/%s.bflyt" % Q.ROW, row())])
            for name, data in files.items():
                Q.write(str(romfs / name), ui.compress(data))
            wide = Path(tmp) / "wide_ui/21x9"   # (one of the wide UI's shapes made: its layouts are the base)
            moved = menu("Pause").replace(b"N_Other", b"N_Wide\0")
            Q.write(str(wide / "Layout" / ("Pause" + ui.SUFFIX)), ui.compress(sarc_many(
                [("blyt/Pause.bflyt", moved), ("anim/Pause_%s.bflan" % Q.STATE, icons_animation())])))
            Q.write(str(wide / "System/Resource" / TABLE), ui.compress(table))
            self.assertEqual(Q.main(["--game", tmp]), 0)
            self.assertEqual((out / Q.STAMP).read_text().strip(), Q.VERSION)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["16x9", "21x9", "Pack", Q.SIZES, Q.STAMP])
            made = ui.decompress((out / Q.PACK).read_bytes())
            self.assertEqual(Q.one(made, "Other.bin"), b"other")
            grew = dict(reversed(line.split(" ", 1)) for line in (out / Q.SIZES).read_text().splitlines())
            self.assertEqual(set(grew), set(sizes))
            for shape, other in (("16x9", "N_Other"), ("21x9", "N_Wide")):
                archive = ui.decompress((out / shape / "Layout" / ("Pause" + ui.SUFFIX)).read_bytes())
                self.assertIn(other, [n for n, _, _ in panes(Q.one(archive, "blyt/Pause.bflyt"))])
                raised = ui.decompress((out / shape / "System/Resource" / TABLE).read_bytes())
                entries = dict(struct.unpack_from("<II", raised, 0x16 + 8 * i) for i in range(len(sizes)))
                for path, size in sizes.items():
                    self.assertGreater(entries[zlib.crc32(path.encode())], size)
                    if shape == "16x9":
                        self.assertEqual(entries[zlib.crc32(path.encode())], size + int(grew[path]))
                self.assertGreaterEqual(entries[zlib.crc32(b"Pack/Bootup.Nin_Ounce_NVN2.pack")], 5000 + len(made) - len(pack))


class LiftedCode(unittest.TestCase):
    HEAD = '#include "a64.h"\n'

    def code(self):
        bodies = {}
        for addr, place, _ in P.WONDER_QUIT_SITES:
            bodies[addr] = bodies.get(addr, "") + "    a;%s    b;\n" % place
        return self.HEAD + "".join("void f_%x(Ctx *__restrict A64_NOESC c) {\n%s}\n" % each for each in bodies.items()) + \
            "void f_1(Ctx *c) {\n}\n"

    def test_each_place_calls_the_host_once(self):
        new, done = P.patch_wonder_quit(self.code())
        self.assertEqual(done, len(P.WONDER_QUIT_SITES))
        self.assertTrue(new.startswith(self.HEAD + P.WONDER_QUIT_DECL))
        for _, place, call in P.WONDER_QUIT_SITES:
            self.assertEqual(new.count(place + "    " + call), 1)
        self.assertEqual(P.patch_wonder_quit(new), (new, done))

    def test_other_code_is_left(self):
        other = self.HEAD + "void f_2(Ctx *__restrict A64_NOESC c) {\n%s}\n" % "".join(p for _, p, _ in P.WONDER_QUIT_SITES)
        self.assertEqual(P.patch_wonder_quit(other), (other, 0))
        moved = self.code().replace("L_803d6294", "L_803d6298")
        self.assertEqual(P.patch_wonder_quit(moved)[1], len(P.WONDER_QUIT_SITES) - 1)


HOS = r'''#pragma once
#include <stdint.h>
#include <string.h>
#include <stddef.h>
typedef struct { uint64_t x[32]; } Ctx;
static uint8_t mem[0x10000];
static uint64_t rd(uint64_t a, int n) { uint64_t v = 0; memcpy(&v, mem + a, n); return v; }
static void wr(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }
#define recomp_load8(c, a) rd(a, 1)
#define recomp_load16(c, a) rd(a, 2)
#define recomp_load32(c, a) rd(a, 4)
#define recomp_load64(c, a) rd(a, 8)
#define recomp_store8(c, a, v) (mem[a] = (uint8_t)(v))
#define recomp_store64(c, a, v) wr(a, v)
static char logged[1024];
#define hos_log(...) snprintf(logged, sizeof logged, __VA_ARGS__)
'''
WINDOWS = r'''#pragma once
#include <stdio.h>
#define INVALID_FILE_ATTRIBUTES 0xffffffffu
static unsigned GetFileAttributesA(const char *p) { FILE *f = fopen(p, "rb"); if (!f) return INVALID_FILE_ATTRIBUTES; fclose(f); return 0; }
'''
MAIN = r'''
#include "wonder_quit_button.c"
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (%s)\n", __LINE__, #x, logged); return 1; } } while (0)
static const char *mod_file;
static int sized = 1, quits, texts;
static uint64_t text_box;
static char text[512];
int hos_mods_file(const char *rel, char *out, size_t cap) { (void)out, (void)cap; return mod_file && strstr(rel, mod_file); }
int hos_mods_quit_sized(void) { return sized; }
static const char *table = "System/Resource/ResourceSizeTable.Product.121.Nin_Ounce_NVN2.rsizetable.zs";
const char *hos_mods_sizes_rel(void) { return table; }
const char *rx_quit_text(int which) { return which == MKWVK_ACH_LABEL ? "Achievements" : which == MKWVK_QUIT_LABEL ? "Quit" : which == MKWVK_QUIT_ASK ? "Sure?" : "Unsaved"; }
void rx_quit_game(void) { quits++; }
void hos_title_ui_name(Ctx *c, uint64_t screen, uint64_t buf) { (void)c, (void)screen, (void)buf; }
static int achievements;
void hos_pcm_coop_ask(void) { }
void hos_pcm_ach_ask(void) { achievements++; }
static int pressed_here = 1;
int hos_wonder_coop_pressed(int button) { return button == 0 && pressed_here; }
int hos_pcm_ptr_ok(uint64_t p) { return p >= 0x1000 && p < 0x10000 && !(p & 7); }
static void label_of(uint64_t box, const char *t);
void hos_pcm_box_text(Ctx *c, uint64_t box, const char *t) { (void)c; texts++, text_box = box, label_of(box, t); snprintf(text, sizeof text, "%s", t); }
void hos_pcm_box_fit(Ctx *c, uint64_t box, const char *t) { hos_pcm_box_text(c, box, t); }
void hos_pcm_guide_text(Ctx *c, uint64_t box) { (void)c, (void)box; }
/* the panes: a parent at +0x18, a name at +0xb0 */
enum { ROOT = 0x1000, AROUND = 0x1200, HELP = 0x1400, CAPTION = 0x1600, HEART = 0x1800, OTHER = 0x1a00, ONAME = 0x1c00, BODY = 0x1e00,
       TITLE = 0x2000, QUIT = 0x2200, QNAME = 0x2400, QLOOP = 0x2600, ACHB = 0x2800, ANAME = 0x2a00, ALOOP = 0x2c00, PICTURE = 0x2e00, BUF = 0x3000, MENU = 0x4000, DIALOG = 0x5000 };
static char labels[4][32];
static void put(uint64_t at, uint64_t parent, const char *name) { memcpy(mem + at + 0x18, &parent, 8), strcpy((char *)mem + at + 0xb0, name); }
uint64_t hos_pcm_pane(Ctx *c, uint64_t from, const char *name) {
    (void)c;
    if (from == ROOT && !strcmp(name, "L_QuitBtn")) return QUIT;
    if (from == ROOT && !strcmp(name, "L_AchBtn")) return ACHB;
    if (from == ACHB && !strcmp(name, "P_Icon")) return PICTURE;
    if (from == ACHB) return !strcmp(name, "T_BtnName") ? ANAME : !strcmp(name, "T_BtnNameLoop") ? ALOOP : 0;
    return from != QUIT ? 0 : !strcmp(name, "T_BtnName") ? QNAME : !strcmp(name, "T_BtnNameLoop") ? QLOOP : 0;
}
static void label_of(uint64_t box, const char *t) {
    const int i = box == QNAME ? 0 : box == QLOOP ? 1 : box == ANAME ? 2 : box == ALOOP ? 3 : -1;
    if (i >= 0) snprintf(labels[i], sizeof labels[i], "%s", t);
}
/* a button's result: the game takes only names of its own, between the two calls */
static const char *press(uint64_t screen, const char *result) {
    static const char *const its[] = {"Out", "BackToTitle", "Save", "Retry", "Continue", "Choice1", "Choice2", "Option"};
    strcpy((char *)mem + BUF, result), hos_quit_ui_name(0, screen, BUF);
    int known = 0;
    for (size_t i = 0; i < sizeof its / sizeof *its; i++) known |= !strcmp((char *)mem + BUF, its[i]);
    if (!known) return "dropped";
    hos_quit_ui_result(0, BUF);
    return (const char *)mem + BUF;
}
static int is(const char *a, const char *b) { return !strcmp(a, b); }
/* the dialog the game opens sets its text; its buttons are Choice1 (Back) and Choice2 (OK) */
static int dialog(void) { const int was = texts; hos_quit_ui_text(0, BODY); return texts - was; }

/* the Main Menu's buttons, each with its part and name, in the screen's ring: neighbours up, down, left, right */
enum { SCREEN = 0x6000, ITEMS = 0x7000, CURSOR = 0xf000 };
enum { SAVE, RETURN, SETTINGS, ONLINE, ASSIST, ACH, LAST, NONE = -1 };
static uint64_t button_at(int i) { return i < 0 ? 0 : ITEMS + 0x200u * (unsigned)i; }
static int link_of(int i, int way) {
    const uint64_t to = rd(button_at(i) + 0x28 + 8 * (unsigned)way, 8);
    return to ? (int)((to - ITEMS) / 0x200) : NONE;
}
static void menu_made(const char *last) {
    static const char *const names[] = {"L_SaveBtn", "L_TitleBtn", "L_OptionBtn", "L_NetworkSettingBtn", "L_HelpModeBtn", "L_AchBtn"};
    static const int links[][4] = {{NONE, RETURN, NONE, SETTINGS}, {SAVE, ONLINE, SETTINGS, ASSIST}, {RETURN, NONE, NONE, ONLINE},
                                   {RETURN, NONE, SETTINGS, NONE}, {RETURN, NONE, ONLINE, NONE}, {NONE, NONE, NONE, NONE}, {NONE, NONE, NONE, NONE}};
    uint64_t node = SCREEN + 0x80;
    for (int i = 0; i <= LAST; i++) {
        const uint64_t b = button_at(i);
        wr(node + 8, b + 8), node = b + 8;
        wr(b + 0x18, b + 0x100), wr(b + 0x20, SCREEN), wr(b + 0x118, b + 0x180);
        mem[b + 0x140] = 0x10, wr(b + 0x158, b + 0x198), wr(b + 0x198 + 0x18, 0), mem[b + 0x198 + 0x58] = 1, mem[b + 0x198 + 0x59] = 255;   /* (shown) */
        strcpy((char *)mem + b + 0x180, i < LAST ? names[i] : last);
        for (int way = 0; way < 4; way++) wr(b + 0x28 + 8 * (unsigned)way, button_at(links[i][way]));
    }
    wr(node + 8, SCREEN + 0x80);
    wr(CURSOR + 0x58, button_at(RETURN));
}

int main(int argc, char **argv) {
    char image[600], path[1024];
    snprintf(image, sizeof image, "%s/image.bin", argc > 1 ? argv[1] : ".");
    put(ROOT, 0, "RootPane"), put(AROUND, ROOT, "N_Contents"), put(HELP, AROUND, "L_AmiiboBtn"), put(CAPTION, HELP, "T_BtnName");
    put(HEART, AROUND, "T_MMPNum"), put(TITLE, AROUND, "T_CourseName"), put(BODY, ROOT, "T_Text"), put(ACHB, AROUND, "L_AchBtn"), put(PICTURE, ACHB, "P_Icon"), wr(PICTURE + 0xd8, 0x9000), put(OTHER, 0, "RootPane");
    put(ONAME, OTHER, "T_BtnName");

    /* no files: nothing served, nothing touched */
    hos_quit_ui_init("nowhere/image.bin", 0);
    CHECK(!hos_quit_ui_romfs("Layout/Pause.Nin_Ounce_NVN2.blarc.zs", path, sizeof path));
    CHECK(is(press(MENU, "QuitGameOut"), "dropped") && !dialog());

    /* a mod with one of the files, or with a size table that has no room for them: the menus are the game's (or the mod's) */
    static const char *const its[] = {"Pack/Bootup", "Layout/Pause", "Layout/MainMenu", "ResourceSizeTable"};
    for (int i = 0; i < 4; i++) {
        mod_file = its[i], hos_quit_ui_init(image, 0);
        CHECK(!hos_quit_ui_romfs("Pack/Bootup.Nin_Ounce_NVN2.pack.zs", path, sizeof path));
    }
    mod_file = 0, sized = 0, hos_quit_ui_init(image, 0);
    CHECK(!hos_quit_ui_romfs("Pack/Bootup.Nin_Ounce_NVN2.pack.zs", path, sizeof path));
    const char *const its_table = table;
    sized = 1, table = "", hos_quit_ui_init(image, 0);   /* (a game with no size table) */
    CHECK(!hos_quit_ui_romfs("Pack/Bootup.Nin_Ounce_NVN2.pack.zs", path, sizeof path));
    table = its_table, hos_quit_ui_init(image, "32x9");   /* (a shape with no files) */
    CHECK(!hos_quit_ui_romfs("Pack/Bootup.Nin_Ounce_NVN2.pack.zs", path, sizeof path));

    for (int wide = 0; wide < 2; wide++) {
        hos_quit_ui_init(image, wide ? "21x9" : 0);
        CHECK(hos_quit_ui_romfs("Pack/Bootup.Nin_Ounce_NVN2.pack.zs", path, sizeof path) && strstr(path, "quit_ui/Pack/Bootup"));
        CHECK(hos_quit_ui_romfs("Layout/Pause.Nin_Ounce_NVN2.blarc.zs", path, sizeof path) && strstr(path, wide ? "/21x9/Layout/" : "/16x9/Layout/"));
        CHECK(!hos_quit_ui_romfs("Layout/Title.Nin_Ounce_NVN2.blarc.zs", path, sizeof path));
    }

    /* the labels: both boxes of each, with a text either menu sets each time it is made, and in no other screen */
    hos_quit_ui_text(0, CAPTION);
    CHECK(texts == 4 && is(labels[0], "Quit") && is(labels[1], "Quit") && is(labels[2], "Achievements") && is(labels[3], "Achievements"));
    hos_quit_ui_text(0, HEART);
    CHECK(texts == 8);
    hos_quit_ui_text(0, TITLE), hos_quit_ui_text(0, ONAME), hos_quit_ui_text(0, 3);
    CHECK(texts == 8);

    /* its icon's picture: the renderer's, only while it is still under that button with that material */
    CHECK(hos_quit_ui_texture(0, 0x9000) == MKWVK_ACH_BUTTON_TEXTURE && !hos_quit_ui_texture(0, 0x9008) && !hos_quit_ui_texture(0, 0));
    wr(PICTURE + 0xd8, 0x9008);
    CHECK(!hos_quit_ui_texture(0, 0x9000) && !hos_quit_ui_texture(0, 0x9008));
    wr(PICTURE + 0xd8, 0x9000), put(ACHB, AROUND, "L_Else");
    CHECK(!hos_quit_ui_texture(0, 0x9000));
    put(ACHB, AROUND, "L_AchBtn");

    /* Achievements: Settings' result, its screen asked to open on them, and no question */
    CHECK(is(press(MENU, "Achievements"), "Option") && achievements == 1 && !dialog() && !quits);
    CHECK(is(press(MENU, "Option"), "Option") && achievements == 1);

    /* the game's own results and dialogs stay its own */
    static const char *const stock[] = {"Out", "BackToTitle", "Save", "Retry", "Continue", "Choice1", "Choice2"};
    for (size_t i = 0; i < sizeof stock / sizeof *stock; i++) CHECK(is(press(MENU, stock[i]), stock[i]));
    CHECK(!dialog() && is(press(DIALOG, "Choice2"), "Choice2") && !quits);

    /* Quit Game: the result of the button above, the question, OK */
    CHECK(is(press(MENU, "QuitGameOut"), "Out") && dialog() == 1 && text_box == BODY && is(text, "Sure?\n\nUnsaved"));
    CHECK(!quits && is(press(DIALOG, "Choice2"), "Choice1") && quits == 1);   /* (the course is not left) */
    CHECK(is(press(DIALOG, "Choice2"), "Choice2") && quits == 1);

    /* Back, then the button above */
    CHECK(is(press(MENU, "QuitGameTitle"), "BackToTitle") && dialog() == 1 && is(press(DIALOG, "Choice1"), "Choice1"));
    CHECK(is(press(MENU, "BackToTitle"), "BackToTitle") && !dialog() && is(press(DIALOG, "Choice2"), "Choice2") && quits == 1);

    /* B closes the dialog with no result: the menu's next key ends it */
    CHECK(is(press(MENU, "QuitGameOut"), "Out") && dialog() == 1);
    hos_quit_ui_key(MENU);
    CHECK(is(press(MENU, "Out"), "Out") && !dialog() && is(press(DIALOG, "Choice2"), "Choice2") && quits == 1);

    /* a key of another screen (the dialog's) does not; OK goes by the text shown even if the menu saw a key meanwhile */
    CHECK(is(press(MENU, "QuitGameOut"), "Out"));
    hos_quit_ui_key(DIALOG);
    CHECK(dialog() == 1);
    hos_quit_ui_key(MENU);
    CHECK(is(press(DIALOG, "Choice2"), "Choice1") && quits == 2);
    /* pressed by another player of an online session: the dialog closes as everywhere, this PC's game stays */
    pressed_here = 0;
    CHECK(is(press(MENU, "QuitGameOut"), "Out") && dialog() == 1 && is(press(DIALOG, "Choice2"), "Choice1") && quits == 2);
    pressed_here = 1;
    /* and a dialog with the game's own text never quits */
    CHECK(is(press(MENU, "QuitGameOut"), "Out"));
    hos_quit_ui_key(MENU);
    CHECK(!dialog() && is(press(DIALOG, "Choice2"), "Choice2") && quits == 2);

    /* the Main Menu's neighbours: Achievements right of Save, Quit Game right of Return to Title, however often it is asked */
    enum { UP, DOWN, LEFT, RIGHT };
    menu_made("L_QuitBtn");
    for (int again = 0; again < 3; again++) {
        hos_quit_ui_links(0, CURSOR);
        CHECK(link_of(SAVE, RIGHT) == ACH && link_of(ACH, LEFT) == SAVE && link_of(RETURN, RIGHT) == LAST && link_of(LAST, LEFT) == RETURN);
        CHECK(link_of(ACH, DOWN) == LAST && link_of(LAST, UP) == ACH && link_of(ACH, UP) == NONE && link_of(LAST, DOWN) == ASSIST);
        /* what was right of the two is right of the two added: only Return to Title led to Assist Mode */
        CHECK(link_of(ACH, RIGHT) == SETTINGS && link_of(LAST, RIGHT) == ASSIST && link_of(ONLINE, RIGHT) == ASSIST);
        CHECK(link_of(SAVE, DOWN) == RETURN && link_of(RETURN, UP) == SAVE && link_of(SAVE, UP) == NONE && link_of(RETURN, DOWN) == ONLINE);
        CHECK(link_of(SETTINGS, UP) == RETURN && link_of(ONLINE, UP) == RETURN && link_of(ASSIST, UP) == LAST);
        CHECK(link_of(RETURN, LEFT) == SETTINGS && link_of(ONLINE, LEFT) == SETTINGS && link_of(ONLINE, DOWN) == NONE);
        if (again == 1) wr(button_at(RETURN) + 0x40, button_at(ASSIST));   /* (the menu sets its own again) */
    }
    /* Assist Mode not to be chosen (its picture hidden, clear, or the button off): never a dead end from the ones it is beside */
    for (int how = 0; how < 3; how++) {
        const uint64_t off = button_at(ASSIST) + (how == 2 ? 0x140 : 0x198 + 0x58 + (unsigned)how);
        const unsigned char was = mem[off];
        mem[off] = 0, hos_quit_ui_links(0, CURSOR);
        CHECK(link_of(LAST, DOWN) == ONLINE && link_of(ONLINE, RIGHT) == NONE);
        mem[off] = was, hos_quit_ui_links(0, CURSOR);
        CHECK(link_of(LAST, DOWN) == ASSIST && link_of(ONLINE, RIGHT) == ASSIST);
    }
    /* a menu without the button, and no menu at all: untouched */
    menu_made("L_OtherBtn");
    hos_quit_ui_links(0, CURSOR);
    CHECK(link_of(RETURN, RIGHT) == ASSIST && link_of(SAVE, RIGHT) == SETTINGS && link_of(LAST, UP) == NONE);
    wr(CURSOR + 0x58, 0);
    hos_quit_ui_links(0, CURSOR);

    /* the Main Menu shown again puts the cursor on the last result's button: after Quit Game's dialog on Quit Game, once */
    enum { LIST = 0x8000, HOLD = 0x8100 };
    Ctx c;
    menu_made("L_QuitBtn");
    wr(SCREEN + 0x2b0, LIST), wr(SCREEN + 0x2a8, LAST + 1);
    for (int i = 0; i <= LAST; i++) wr(LIST + 8u * (unsigned)i, HOLD + 0x10u * (unsigned)i), wr(HOLD + 0x10u * (unsigned)i + 8, button_at(i) + 0x100);
#define SHOWN(i) (c.x[0] = HOLD + 0x10u * (unsigned)(i), hos_quit_ui_focus(&c, SCREEN), (int)(c.x[0] - HOLD) / 0x10)
    CHECK(SHOWN(RETURN) == RETURN);
    CHECK(is(press(SCREEN, "QuitGameTitle"), "BackToTitle") && dialog() == 1 && is(press(DIALOG, "Choice1"), "Choice1"));
    CHECK(SHOWN(RETURN) == LAST && SHOWN(RETURN) == RETURN);
    CHECK(is(press(SCREEN, "QuitGameTitle"), "BackToTitle") && SHOWN(SAVE) == SAVE && SHOWN(RETURN) == RETURN);
    CHECK(is(press(SCREEN, "QuitGameTitle"), "BackToTitle") && is(press(SCREEN, "BackToTitle"), "BackToTitle") && SHOWN(RETURN) == RETURN);
    CHECK(is(press(SCREEN, "QuitGameOut"), "Out") && SHOWN(RETURN) == RETURN);
    /* back from the achievements: on their button, not on Settings', whose result they borrow */
    CHECK(is(press(SCREEN, "Achievements"), "Option") && SHOWN(SAVE) == ACH && SHOWN(SAVE) == SAVE);   /* (the game: on Save) */
    CHECK(is(press(SCREEN, "Achievements"), "Option") && is(press(SCREEN, "Option"), "Option") && SHOWN(SETTINGS) == SETTINGS);
    return 0;
}
'''


class Host(unittest.TestCase):
    @unittest.skipUnless(CC, "no C compiler")
    def test_a_press_asks_and_only_its_ok_quits(self):
        source = (ROOT / "host/wonder_quit_button.c").read_text(encoding="utf-8")
        files = re.findall(r'"((?:Pack|Layout|System)/[^"]+\.zs)"', source)
        self.assertEqual(len(files), 3)
        files.append("System/Resource/ResourceSizeTable.Product.121.Nin_Ounce_NVN2.rsizetable.zs")
        with tempfile.TemporaryDirectory(prefix="quit-host-") as tmp:
            tmp = Path(tmp)
            (tmp / "host").mkdir()
            (tmp / "gpu/vk").mkdir(parents=True)
            (tmp / "host/hos.h").write_text(HOS)
            (tmp / "host/windows.h").write_text(WINDOWS)
            api = (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
            (tmp / "gpu/vk/vk_api.h").write_text("".join(
                re.search(p, api, re.S).group(0) + "\n" for p in (r"enum \{ MKWVK_QUIT_LABEL[^;]*;", r"enum \{ MKWVK_ACH_TEXTURE[^;]*;")))
            (tmp / "host/wonder_quit_button.c").write_text(source, encoding="utf-8")
            (tmp / "host/main.c").write_text(MAIN)
            game = tmp / "game"
            for shape in ("16x9", "21x9"):
                for name in files:
                    Q.write(str(game / Q.FOLDER / ("" if name.startswith("Pack/") else shape) / name), b"x")
            (game / Q.FOLDER / Q.STAMP).write_text(Q.VERSION + "\n")
            exe = tmp / ("t.exe" if os.name == "nt" else "t")
            subprocess.run([CC, "-std=gnu11", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-parameter",
                            "-Wno-format-truncation", "-Werror", "-I", str(tmp / "host"),
                            str(tmp / "host/main.c"), "-o", str(exe)], check=True)
            r = subprocess.run([str(exe), str(game)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_the_results_are_the_ones_the_table_writes(self):
        source = (ROOT / "host/wonder_quit_button.c").read_text(encoding="utf-8")
        for name, back in (("Pause", "Out"), ("MainMenu", "BackToTitle")):
            self.assertIn('{"%s", "%s"}' % (Q.BUTTONS[1][2][name], back), source)
            self.assertIn('!strcmp(name, "%s")' % Q.BUTTONS[0][2][name], source)
        self.assertIn("version != '%s'" % Q.VERSION, source)


if __name__ == "__main__":
    unittest.main()
