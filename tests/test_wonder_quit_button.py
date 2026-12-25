"""The Quit Game button of Wonder's pause menus (issue #76): the files nx2/wonder_quit_button.py makes, the calls in the lifted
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
from test_wonder_wide_ui import layout, pane, sarc_many, section  # noqa: E402

RUN_ALL_MODULES = ["zstandard"]

CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
TABLE = "ResourceSizeTable.Product.110.Nin_Ounce_NVN2.rsizetable.zs"


def text(s):
    return Q.STRING, s


def button(pane_name, name, result):
    return Q.DICT, {"PaneName": text(pane_name), "UniqueName": text(name), "Shown": (0xD0, 1),
                    "DecideInfoGenerateTable": (Q.DICT, {"EnumValue": text(result), "GameData": text("Result"),
                                                         "IsSetGameData": (0xD0, 1)})}


STOCK = {"Pause": [("L_BtnContinue", "BtnContinue", "Continue"), ("L_BtnExit", "BtnExit", "Out"), ("L_HelpBtn", "HelpBtn", "Help")],
         "MainMenu": [("L_TitleBtn", "TitleBtn", "BackToTitle"), ("L_SaveBtn", "SaveBtn", "Save")]}


def params(name):
    return Q.byml_save(7, (Q.DICT, {"ButtonInfoGenerateTable": (Q.ARRAY, [button(*b) for b in STOCK[name]]),
                                    "Scale": (0xD2, 0x3F800000), "Time": (0xD4, struct.pack("<q", -5)), "None": (0xFF, 0)}))


def menu(name):
    """A layout with every pane the button's table names; the button above it has a part's child of its own"""
    above = {"Pause": "L_BtnExit", "MainMenu": "L_TitleBtn"}[name]
    start, end = section(b"pas1", b""), section(b"pae1", b"")
    parts = [pane(b"pan1", "RootPane"), start]
    for i, moved in enumerate(Q.MENUS[name][2]):
        parts.append(pane(b"prt1", moved, x=5.0, y=-100.0 * i))
        if moved == above:
            parts += [start, pane(b"pan1", "N_Child", y=3.0), end]
    return layout(parts + [pane(b"pan1", "N_Other", y=9.0), end])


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

    def test_the_button_is_one_more_and_last(self):
        """No button of the game's is replaced, moved in the table or changed: its code goes by their places"""
        for name in Q.MENUS:
            before = Q.byml_load(params(name))[1][1]
            after = Q.byml_load(Q.add_entry(name, params(name)))[1][1]
            old, new = (root["ButtonInfoGenerateTable"][1] for root in (before, after))
            self.assertEqual(new[:-1], old)
            self.assertEqual({k: v for k, v in after.items() if k != "ButtonInfoGenerateTable"},
                             {k: v for k, v in before.items() if k != "ButtonInfoGenerateTable"})
            entry = new[-1][1]
            self.assertEqual((entry["PaneName"], entry["UniqueName"]), (text(Q.PANE), text(Q.BUTTON)))
            decide = entry["DecideInfoGenerateTable"][1]
            self.assertEqual(decide["EnumValue"], text(Q.RESULTS[name]))
            self.assertEqual((decide["GameData"], decide["IsSetGameData"]), (text("Result"), (0xD0, 1)))
            with self.assertRaises(ValueError):
                Q.add_entry(name, Q.add_entry(name, params(name)))

    def test_the_pane_goes_right_under_the_one_it_copies(self):
        for name, (_, step, moves) in Q.MENUS.items():
            above = {"Pause": "L_BtnExit", "MainMenu": "L_TitleBtn"}[name]
            old, new = panes(menu(name)), panes(Q.add_pane(name, menu(name), params(name)))
            at = [n for n, _, _ in new].index(Q.PANE)
            self.assertEqual([n for n, _, _ in new[at - 2:at + 2]], [above, "N_Child", Q.PANE, "N_Child"])
            self.assertEqual(new[at][1:], (new[at - 2][1], new[at - 2][2] - step))
            left = new[:at] + new[at + 2:]
            self.assertEqual(left, [(n, x, y + moves.get(n, 0.0)) for n, x, y in old])
            data = Q.add_pane(name, menu(name), params(name))
            self.assertEqual(struct.unpack_from("<I", data, 0xC)[0], len(data))
            self.assertEqual(struct.unpack_from("<H", data, 0x10)[0], len(list(ui.sections(data))))
            with self.assertRaises(ValueError):
                Q.add_pane(name, data, params(name))
            with self.assertRaises(ValueError):
                Q.add_pane(name, layout([pane(b"pan1", "RootPane")]), params(name))

    def test_no_two_buttons_overlap(self):
        """The three buttons in a column keep a step of at least a button's drawn height (118 of the part's 128)"""
        stock = {"Pause": {"L_RetryBtn": -5.0, "L_BtnExit": -135.0}, "MainMenu": {"L_SaveBtn": -76.0, "L_TitleBtn": -204.0}}
        for name, column in stock.items():
            _, step, moves = Q.MENUS[name]
            ys = [y + moves[n] for n, y in column.items()]
            ys.append(ys[-1] - step)
            for a, b in zip(ys, ys[1:]):
                self.assertGreaterEqual(a - b, 118.0, name)

    def test_a_game_folder(self):
        with tempfile.TemporaryDirectory(prefix="quit-ui-") as tmp:
            romfs, out = Path(tmp) / "romfs", Path(tmp) / Q.FOLDER
            sizes = {"Pack/Bootup.Nin_Ounce_NVN2.pack": 5000, **{Q.PARAM % n: 700 for n in Q.MENUS},
                     **{"Layout/%s%s" % (n, ui.SUFFIX[:-3]): 900 for n in Q.MENUS}}
            table = b"RESTBL" + struct.pack("<IIII", 1, 160, len(sizes), 0) + b"".join(
                struct.pack("<II", crc, size) for crc, size in sorted((zlib.crc32(k.encode()), v) for k, v in sizes.items()))
            pack = sarc_many([(Q.PARAM % n, params(n)) for n in Q.MENUS] + [("Other.bin", b"other")])
            files = {Q.PACK: pack, "System/Resource/" + TABLE: table}
            for n in Q.MENUS:
                files["Layout/" + n + ui.SUFFIX] = sarc_many([("blyt/%s.bflyt" % n, menu(n)), ("anim/a.bflan", b"anim")])
            for name, data in files.items():
                Q.write(str(romfs / name), ui.compress(data))
            wide = Path(tmp) / "wide_ui/21x9"   # (one of the wide UI's shapes made: its layouts are the base)
            moved = menu("Pause").replace(b"N_Other", b"N_Wide\0")
            Q.write(str(wide / "Layout" / ("Pause" + ui.SUFFIX)), ui.compress(sarc_many([("blyt/Pause.bflyt", moved)])))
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
const char *rx_quit_text(int which) { return which == MKWVK_QUIT_LABEL ? "Quit" : which == MKWVK_QUIT_ASK ? "Sure?" : "Unsaved"; }
void rx_quit_game(void) { quits++; }
void hos_title_ui_name(Ctx *c, uint64_t screen, uint64_t buf) { (void)c, (void)screen, (void)buf; }
static int pressed_here = 1;
int hos_wonder_coop_pressed(int button) { return button == 0 && pressed_here; }
int hos_pcm_ptr_ok(uint64_t p) { return p >= 0x1000 && p < 0x10000 && !(p & 7); }
void hos_pcm_box_text(Ctx *c, uint64_t box, const char *t) { (void)c; texts++, text_box = box; snprintf(text, sizeof text, "%s", t); }
/* the panes: a parent at +0x18, a name at +0xb0 */
enum { ROOT = 0x1000, AROUND = 0x1200, HELP = 0x1400, CAPTION = 0x1600, HEART = 0x1800, OTHER = 0x1a00, ONAME = 0x1c00, BODY = 0x1e00,
       TITLE = 0x2000, QUIT = 0x2200, QNAME = 0x2400, QLOOP = 0x2600, BUF = 0x3000, MENU = 0x4000, DIALOG = 0x5000 };
static void put(uint64_t at, uint64_t parent, const char *name) { memcpy(mem + at + 0x18, &parent, 8), strcpy((char *)mem + at + 0xb0, name); }
uint64_t hos_pcm_pane(Ctx *c, uint64_t from, const char *name) {
    (void)c;
    if (from == ROOT && !strcmp(name, "L_QuitBtn")) return QUIT;
    return from != QUIT ? 0 : !strcmp(name, "T_BtnName") ? QNAME : !strcmp(name, "T_BtnNameLoop") ? QLOOP : 0;
}
/* a button's result: the game takes only names of its own, between the two calls */
static const char *press(uint64_t screen, const char *result) {
    static const char *const its[] = {"Out", "BackToTitle", "Save", "Retry", "Continue", "Choice1", "Choice2"};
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
enum { SAVE, RETURN, SETTINGS, ONLINE, ASSIST, LAST, NONE = -1 };
static uint64_t button_at(int i) { return i < 0 ? 0 : ITEMS + 0x200u * (unsigned)i; }
static int link_of(int i, int way) {
    const uint64_t to = rd(button_at(i) + 0x28 + 8 * (unsigned)way, 8);
    return to ? (int)((to - ITEMS) / 0x200) : NONE;
}
static void menu_made(const char *last) {
    static const char *const names[] = {"L_SaveBtn", "L_TitleBtn", "L_OptionBtn", "L_OnlineBtn", "L_HelpModeBtn"};
    static const int links[][4] = {{NONE, RETURN, NONE, NONE}, {SAVE, ONLINE, SETTINGS, ASSIST}, {RETURN, NONE, NONE, ONLINE},
                                   {RETURN, NONE, SETTINGS, ASSIST}, {RETURN, NONE, ONLINE, NONE}, {NONE, NONE, NONE, NONE}};
    uint64_t node = SCREEN + 0x80;
    for (int i = 0; i <= LAST; i++) {
        const uint64_t b = button_at(i);
        wr(node + 8, b + 8), node = b + 8;
        wr(b + 0x18, b + 0x100), wr(b + 0x20, SCREEN), wr(b + 0x118, b + 0x180);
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
    put(HEART, AROUND, "T_MMPNum"), put(TITLE, AROUND, "T_CourseName"), put(BODY, ROOT, "T_Text"), put(OTHER, 0, "RootPane");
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

    /* the label: both its boxes, with a text either menu sets each time it is made, and in no other screen */
    hos_quit_ui_text(0, CAPTION);
    CHECK(texts == 2 && text_box == QLOOP && is(text, "Quit"));
    hos_quit_ui_text(0, HEART);
    CHECK(texts == 4 && text_box == QLOOP);
    hos_quit_ui_text(0, TITLE), hos_quit_ui_text(0, ONAME), hos_quit_ui_text(0, 3);
    CHECK(texts == 4);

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

    /* the Main Menu's neighbours: Quit Game between Return to Title and the bottom row, however often it is asked */
    enum { UP, DOWN, LEFT, RIGHT };
    menu_made("L_QuitBtn");
    for (int again = 0; again < 3; again++) {
        hos_quit_ui_links(0, CURSOR);
        CHECK(link_of(RETURN, DOWN) == LAST && link_of(LAST, DOWN) == ONLINE && link_of(LAST, UP) == RETURN);
        CHECK(link_of(LAST, LEFT) == SETTINGS && link_of(LAST, RIGHT) == ASSIST);
        CHECK(link_of(SETTINGS, UP) == LAST && link_of(ONLINE, UP) == LAST && link_of(ASSIST, UP) == LAST);
        CHECK(link_of(SAVE, DOWN) == RETURN && link_of(RETURN, UP) == SAVE && link_of(SAVE, UP) == NONE);
        CHECK(link_of(RETURN, LEFT) == SETTINGS && link_of(RETURN, RIGHT) == ASSIST && link_of(ONLINE, LEFT) == SETTINGS);
        CHECK(link_of(ONLINE, DOWN) == NONE);
        if (again == 1) wr(button_at(RETURN) + 0x30, button_at(ONLINE));   /* (the menu sets its own again) */
    }
    /* a menu without the button, and no menu at all: untouched */
    menu_made("L_OtherBtn");
    hos_quit_ui_links(0, CURSOR);
    CHECK(link_of(RETURN, DOWN) == ONLINE && link_of(ONLINE, UP) == RETURN && link_of(LAST, UP) == NONE);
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
            (tmp / "gpu/vk/vk_api.h").write_text(re.search(r"enum \{ MKWVK_QUIT_LABEL[^;]*;", api).group(0) + "\n")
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
            self.assertIn('{"%s", "%s"}' % (Q.RESULTS[name], back), source)
        self.assertIn("version != '%s'" % Q.VERSION, source)


if __name__ == "__main__":
    unittest.main()
