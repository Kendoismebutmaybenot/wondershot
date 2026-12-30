"""How to connect online is asked in two places of the game's menus (host/wonder_quit_button.c: Game Rooms and Online Campaign),
and both must really change it. An open Online Campaign lobby gives way to a Game Rooms room (host/wonder_coop_room.c): it used to
close that room and say the service could not be reached. The real code on a made-up service; no network and no game data."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

HOS = r'''#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stddef.h>
typedef struct { uint64_t x[32]; } Ctx;
static uint8_t mem[0x10000];
static __attribute__((unused)) uint64_t rd(uint64_t a, int n) { uint64_t v = 0; memcpy(&v, mem + a, n); return v; }
#define recomp_load8(c, a) rd(a, 1)
#define recomp_load16(c, a) rd(a, 2)
#define recomp_load32(c, a) rd(a, 4)
#define recomp_load64(c, a) rd(a, 8)
#define recomp_store8(c, a, v) (mem[a] = (uint8_t)(v))
#define recomp_store64(c, a, v) memcpy(mem + (a), &(uint64_t){v}, 8)
#define hos_log(...) (printf(__VA_ARGS__), puts(""))
int64_t hos_now_ns(void);
'''

MENUS = r'''
#include "wonder_quit_button.c"
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static int64_t now = 1000000000LL;
static int hidden = -1, on, asked, opened, taps;
int64_t hos_now_ns(void) { return now; }
int hos_mods_file(const char *rel, char *out, size_t cap) { (void)rel, (void)out, (void)cap; return 0; }
int hos_mods_quit_sized(void) { return 0; }
const char *hos_mods_sizes_rel(void) { return ""; }
const char *rx_quit_text(int which) { (void)which; return "text"; }
void rx_quit_game(void) {}
int hos_wonder_coop_pressed(int button) { (void)button; return 1; }
void hos_title_ui_name(Ctx *c, uint64_t screen, uint64_t buf) { (void)c, (void)screen, (void)buf; }
int hos_pcm_ptr_ok(uint64_t p) { return p >= 0x1000 && p < 0x10000 && !(p & 7); }
void hos_pcm_box_text(Ctx *c, uint64_t box, const char *t) { (void)c, (void)box, (void)t; }
void hos_pcm_box_fit(Ctx *c, uint64_t box, const char *t) { hos_pcm_box_text(c, box, t); }
void hos_pcm_guide_text(Ctx *c, uint64_t box) { (void)c, (void)box; }
uint64_t hos_pcm_pane(Ctx *c, uint64_t from, const char *name) { (void)c, (void)from, (void)name; return 0; }
void hos_pcm_coop_ask(void) { asked++; }
void hos_pcm_ach_ask(void) {}
void hos_coop_opened(void) { opened++; }
void hos_hid_tap(const char *presses) { (void)presses, taps++; }
int wonder_online_node(void) { return -1; }
int hos_coop_session(void) { return 0; }
int wonder_coop_ui(int action, void *data, unsigned size) { (void)action, (void)data, (void)size; return 0; }
int wonder_profile_set_privacy(int v) { hidden = v; return 1; }
int wonder_profile_set_enabled(int v) { on = v; return 1; }
enum { BUF = 0x3000, ROOT = 0x4000, BUTTON = 0x4200, NAME = 0x4400 };
/* calls: which of the two see it. Game Rooms' come to the second alone; both must be right */
static const char *press(const char *result, int calls) {
    strcpy((char *)mem + BUF, result);
    if (calls & 1) hos_quit_ui_name(0, 0x5000, BUF);
    if (calls & 2) hos_quit_ui_result(0, BUF);
    return (const char *)mem + BUF;
}
int main(void) {
    CHECK(!strcmp(press("Local", 3), "Local") && hidden == -1);   /* (not that window's: nothing is chosen) */
    memcpy(mem + BUTTON + 0x18, &(uint64_t){ROOT}, 8), strcpy((char *)mem + BUTTON + 0xb0, "L_FriendBtn");
    memcpy(mem + NAME + 0x18, &(uint64_t){BUTTON}, 8), strcpy((char *)mem + NAME + 0xb0, "T_BtnName");
    hos_quit_ui_text(0, NAME);   /* (its buttons get their names) */
    for (int calls = 2; calls <= 3; calls++)
        for (int again = 0; again < 2; again++) {
            now += 5000000000LL, on = 0;
            CHECK(!strcmp(press("Friend", calls), "Local") && hidden == 1 && on == 1);
            now += 20000000LL;
            CHECK(!strcmp(press("Local", 2), "Local") && hidden == 1);   /* (that same choice, passed on) */
            now += 5000000000LL;
            CHECK(!strcmp(press("Local", calls), "Local") && hidden == 0);
        }
    /* Online Campaign: how to connect is asked every time */
    for (int i = 1; i < 4; i++) {
        now += 9000000000LL;
        CHECK(!strcmp(press("Connect", 2), "OK") && taps == i && opened == i - 1);
        CHECK(!strcmp(press("NetworkSetting", 2), "Option") && opened == i && asked == i);
        CHECK(!strcmp(press("NetworkSetting", 2), "NetworkSetting") && opened == i);
    }
    return 0;
}
'''

ROOMS = r'''
#include "hos.h"
static const char *hos_main_build_id = "x";
static int hos_rewind_on;
#include "wonder_coop_room.c"
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (phase %d, says %d, choosing %d, direct %d)\n", __LINE__, #x, v.phase, v.says, v.choosing, v.direct); return 1; } } while (0)
const char *hos_user_dir;
/* the service: one room at a time, each with its own number for this PC */
static volatile uint32_t who, rooms;
static volatile int works = 1, locked, hidden = 1;
static uint32_t enter(void) { return who = works ? ++rooms : 0; }
uint32_t wonder_online_identity(void) { return who; }
int wonder_online_node(void) { return who ? 0 : -1; }
void wonder_online_disconnect(void) { who = 0; }
/* (and the rooms it lists: what each says of itself, and the secret it admits by) */
static uint8_t listed[4][INFO], secrets[4][68];
static volatile int nlisted, tried;
int wonder_online_prepare_host(const void *s, unsigned n) { (void)n, memcpy(secrets[nlisted & 3], s, 68); return enter() != 0; }
int wonder_online_publish_info(const void *i, const unsigned char *f, unsigned n, const unsigned char *a, unsigned k) { (void)f, (void)n, (void)a, (void)k, memcpy(listed[nlisted++ & 3], i, INFO); return 1; }
int wonder_online_prepare_join(const void *i, const void *s, const void *k, unsigned v, int *r) {
    (void)i, tried++, *r = 1;
    for (int n = 0; n < nlisted; n++)
        if (!memcmp(listed[n] + 0x10, s, 16) && !memcmp(secrets[n], k, 68) && v == PROTOCOL) return enter() ? 1 : -1;
    return -1;
}
int wonder_online_scan(void *o, unsigned n) { (void)n, memcpy(o, listed, (size_t)nlisted * INFO); return works ? nlisted : -1; }
int wonder_online_send(int n, uint16_t s, uint16_t p, const void *d, unsigned k) { (void)n, (void)s, (void)p, (void)d, (void)k; return 1; }
int wonder_online_receive(void *d, unsigned n, uint16_t p, unsigned a, int *s, uint16_t *q) { (void)d, (void)n, (void)p, (void)a, (void)s, (void)q; return -1; }
unsigned wonder_online_member_mask(void) { return 0; }
void hos_wonder_online_room(int on) { locked = on; }
void wonder_profile_name(char *o, unsigned n) { snprintf(o, n, "Player"); }
int wonder_profile_enabled(void) { return 1; }
int wonder_profile_chosen(void) { return 1; }   /* (it was asked before) */
int wonder_profile_privacy(void) { return hidden; }
int wonder_profile_set_enabled(int v) { (void)v; return 1; }
int wonder_profile_set_privacy(int v) { hidden = v; return 1; }
int64_t hos_now_ns(void) { return (int64_t)GetTickCount64() * 1000000; }
uint64_t hos_mods_stamp(void) { return 0; }
int hos_fs_own_save(char *o, size_t n) { (void)o, (void)n; return 0; }
void rx_close_asked(void) {}
void hos_relaunch_ask(void) {}
void hos_window_closed_exit(void) {}
void hos_looks_mine(WonderLook *l) { (void)l; }
void hos_looks_session(const WonderLook *l, int n) { (void)l, (void)n; }
int wcn_on(void) { return 0; }
void wcn_start(const WcLink *l, uint32_t i, int s, uint8_t p, int d, int g) { (void)l, (void)i, (void)s, (void)p, (void)d, (void)g; }
void wcn_floor(int d) { (void)d; }
unsigned wcs_pack(const char *f, uint8_t *o, unsigned n) { (void)f, (void)o, (void)n; return 0; }
int wcs_unpack(const char *f, const uint8_t *b, unsigned n) { (void)f, (void)b, (void)n; return 0; }
uint64_t wcs_sum(const char *f) { (void)f; return 0; }
int wcs_give_back(const char *s, const char *o, const char *b, uint64_t *k, const char **w) { (void)s, (void)o, (void)b, (void)k, (void)w; return 0; }
static WonderCoopView v;
static void look(void) { wonder_coop_ui(COOP_UI_VIEW, &v, sizeof v); }
static void ask(int action, int number) { wonder_coop_ui(action, &number, sizeof number); }
#define UNTIL(x) do { for (int i_ = 0; i_ < 1000; i_++) { look(); if (x) break; Sleep(5); } CHECK(x); } while (0)
int main(int argc, char **argv) {
    hos_user_dir = argc > 1 ? argv[1] : ".";
    look();
    CHECK(v.says == COOP_SAYS_HOST_GONE && !v.choosing);
    /* asked each time it is opened, with how the last session ended said once */
    hos_coop_opened(), look();
    CHECK(v.choosing && v.says == COOP_SAYS_HOST_GONE);
    ask(COOP_UI_DIRECT, 0);
    UNTIL(!v.choosing && v.direct);
    hos_coop_opened(), look();
    CHECK(v.choosing && v.says == COOP_SAYS_NOTHING);
    ask(COOP_UI_RELAY, 0);
    UNTIL(!v.choosing && !v.direct);
    /* an open lobby gives way to Game Rooms, whose room lives, and nothing is wrong with the service */
    for (int told = 1; told >= 0; told--) {
        ask(COOP_UI_HOST, 0);
        UNTIL(v.phase == COOP_LOBBY);
        CHECK(locked);
        hos_coop_opened(), look();
        CHECK(!v.choosing);   /* (its lobby is shown) */
        if (told) hos_coop_make_way(), look();
        CHECK(!told || (v.phase == COOP_IDLE && !who && !locked));
        locked = 1;
        const uint32_t theirs = enter();
        UNTIL(v.phase == COOP_IDLE);
        Sleep(150), look();
        CHECK(who == theirs && locked && v.says == COOP_SAYS_NOTHING);
        who = 0;
    }
    /* a room that is really lost is still said, until it is opened again */
    ask(COOP_UI_HOST, 0);
    UNTIL(v.phase == COOP_LOBBY);
    who = 0;
    UNTIL(v.phase == COOP_IDLE && v.says == COOP_SAYS_NO_SERVICE && !locked);
    hos_coop_opened(), look();
    CHECK(v.says == COOP_SAYS_NOTHING);
    /* a private room by its code: 5 letters, of which the room list gives the first alone */
    char code[16];
    nlisted = 0;
    ask(COOP_UI_HOST, 0);
    UNTIL(v.phase == COOP_LOBBY);
    CHECK(!v.is_public);   /* (the lobby then asks to give out the code) */
    snprintf(code, sizeof code, "%s", v.code);
    CHECK(strlen(code) == 5 && strspn(code, COOP_LETTERS) == 5);
    CHECK(listed[0][AD_AT + 4] == code[0] && !listed[0][AD_AT + 5] && !listed[0][AD_AT + 8]);
    ask(COOP_UI_LEAVE, 0);
    UNTIL(v.phase == COOP_IDLE);
    for (int i = 0; i < 5; i++) code[i] |= 32;   /* (as typed) */
    wonder_coop_ui(COOP_UI_JOIN, code, 6);
    UNTIL(v.phase == COOP_LOBBY && !v.is_host);
    ask(COOP_UI_LEAVE, 0);
    UNTIL(v.phase == COOP_IDLE);
    code[4] = code[4] == 'b' ? 'c' : 'b';
    wonder_coop_ui(COOP_UI_JOIN, code, 6);
    UNTIL(v.phase == COOP_IDLE && v.says == COOP_SAYS_NO_SUCH_CODE);
    code[0] = code[0] == 'b' ? 'c' : 'b';   /* (no such room is listed: none is tried) */
    const int before = tried;
    wonder_coop_ui(COOP_UI_JOIN, code, 6), Sleep(200);
    UNTIL(v.phase == COOP_IDLE && v.says == COOP_SAYS_NO_SUCH_CODE);
    CHECK(tried == before);
    hos_coop_opened(), look();
    ask(COOP_UI_RELAY, 0);
    UNTIL(!v.choosing);
    ask(COOP_UI_HOST, 1);
    UNTIL(v.phase == COOP_LOBBY && v.is_public);   /* (and here that the room list is enough) */
    ask(COOP_UI_LEAVE, 0);
    UNTIL(v.phase == COOP_IDLE);
    static const char *const bad[] = {"BCDF", "BCDFGH", "BCDF2"};
    for (int i = 0; i < 3; i++) {
        hos_coop_opened();
        wonder_coop_ui(COOP_UI_JOIN, (void *)bad[i], (unsigned)strlen(bad[i]) + 1);
        UNTIL(v.says == COOP_SAYS_BAD_CODE);
    }
    return 0;
}
'''


class Choice(unittest.TestCase):
    def run_c(self, main, *files):
        with tempfile.TemporaryDirectory(prefix="connection-") as tmp:
            host = Path(tmp) / "host"
            (host / "wonder_online").mkdir(parents=True)
            (Path(tmp) / "gpu/vk").mkdir(parents=True)
            (host / "hos.h").write_text(HOS)
            api = (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
            (Path(tmp) / "gpu/vk/vk_api.h").write_text("".join(
                re.search(p, api).group(0) + "\n" for p in (r"enum \{ MKWVK_QUIT_LABEL[^;]*;", r"enum \{ MKWVK_ACH_TEXTURE[^;]*;")))
            for name in files:
                (host / name).write_bytes((ROOT / "host" / name).read_bytes())
            (host / "main.c").write_text(main)
            (host / "coop").mkdir()
            (host / "coop/ended.txt").write_text("8\n")   # (COOP_SAYS_HOST_GONE)
            exe = Path(tmp) / "t.exe"
            cmd = [CC, "-std=gnu11", "-w", "-Werror=implicit-function-declaration", "-DWONDER_WITH_ONLINE=1", str(host / "main.c"), "-o", str(exe)]
            if os.name != "nt":
                cmd += ["-I", str(ROOT / "host/posix"), str(ROOT / "host/posix/win32_posix.c"), "-pthread", "-ldl", "-lm"]
            else:
                cmd += ["-lbcrypt"]
            subprocess.run(cmd, check=True)
            r = subprocess.run([str(exe), str(host)], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(CC, "no C compiler")
    def test_both_questions_change_the_connection(self):
        self.run_c(MENUS, "wonder_quit_button.c", "wonder_coop_room.h")

    @unittest.skipUnless(CC, "no C compiler")
    def test_the_lobby_gives_way(self):
        self.run_c(ROOMS, "wonder_coop_room.c", "wonder_coop_room.h", "wonder_coop_net.h", "wonder_coop_sync.h", "wonder_coop_save.h",
                   "wonder_looks.h", "wonder_second.h", "wonder_online/online_ui.h")

    def test_the_code_can_be_typed_with_a_controller(self):
        """The Insert menu's field had no letters for one, so its row did nothing"""
        menu = (ROOT / "host/wonder_online/coop_menu.inc").read_text(encoding="utf-8")
        field = menu[menu.index("TextField coop_code_field"):]
        self.assertIn("COOP_LETTERS", field[:field.index(";   //")])

    def test_a_game_room_asks_the_lobby_first(self):
        ldn = (ROOT / "host/nn_wonder_ldn.c").read_text(encoding="utf-8")
        for name, call in (("create_room", "wonder_online_prepare_host("), ("join_room", "wonder_online_prepare_join(")):
            body = ldn[ldn.index("static unsigned %s(" % name):]
            self.assertLess(body.index("hos_coop_make_way();"), body.index("hos_wonder_online_room(1);"), name)
            self.assertLess(body.index("hos_coop_make_way();"), body.index(call), name)

    def test_the_menu_shows_the_choice_as_it_is(self):
        """The rows' values were read as the game started alone, so a choice made in the game did not show"""
        menu = (ROOT / "host/wonder_online/menu.inc").read_text(encoding="utf-8")
        for row in ("enabled", "connection"):
            self.assertIn("%s.shown = online_as_it_is;" % row, menu)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
