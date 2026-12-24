"""The game's menus in an online session (host/wonder_coop_menu.c): the play mode and player count screens open on the session's
own choice with the others off, and nothing changes outside a session. Made-up guest memory and code; no game data."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import oot_patches as P  # noqa: E402

RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

HOST = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t x[32]; } Ctx;
static uint8_t mem[0x4000];
#define G32(a) (*(uint32_t *)(void *)(mem + (a)))
#define G64(a) (*(uint64_t *)(void *)(mem + (a)))
static void *hos_guest_range(uint64_t a, uint64_t n) { return a && a + n <= sizeof mem ? mem + a : NULL; }
static int on, session = 0x3, enabled[4];
static uint32_t tick = 5;
static int hos_wonder_coop_on(void) { return on; }
static int hos_wonder_coop_has(uint32_t id) { return session >> id & 1; }
static uint32_t hos_wonder_coop_tick(void) { return tick; }
'''

CHECK = r'''
enum { SCREEN = 0x1000, LIST = 0x2000, ENTRY = 0x2100, TABLE = 0x2200, BUTTON = 0x3000 };
static void set(Ctx *c, uint64_t button, int v) {   /* the lifted f_803da6b0 with its hook */
    c->x[0] = button, c->x[1] = (uint64_t)v;
    if (hos_wonder_coop_off(c->x[0])) c->x[1] = 0;
    enabled[(button - BUTTON) / 0x10] = (int)c->x[1];
}
uint64_t hos_call_guest(Ctx *c, uint64_t fn, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3) {
    (void)a2, (void)a3;
    for (int i = 0; i < 18; i++) c->x[i] = 0xdead;
    if (fn == 0x803da6b0ULL) set(c, a0, (int)a1);
    else assert(fn == 0x777), c->x[0] = BUTTON + (a0 - ENTRY) * 2;
    return c->x[0];
}
static void screen(int from_title) {
    memset(mem, 0, sizeof mem);
    G32(SCREEN + 0x2a8) = 4, G64(SCREEN + 0x2b0) = LIST, G32(SCREEN + 0x68c) = 1, G32(SCREEN + 0x698) = from_title ? 2 : 1;
    G64(TABLE + 0x18) = 0x777;
    for (int i = 0; i < 4; i++) G64(LIST + 8 * i) = ENTRY + 8 * i, G64(ENTRY + 8 * i) = TABLE, enabled[i] = 1;
}
static int all(Ctx *c) {   /* what the screen itself does next: every choice on */
    int m = 0;
    for (int i = 0; i < 4; i++) set(c, BUTTON + 0x10 * (uint64_t)i, 1);
    for (int i = 0; i < 4; i++) m |= enabled[i] << i;
    return m;
}
int main(void) {
    Ctx c = {{SCREEN}};
    screen(1);
    hos_wonder_coop_how(&c), hos_wonder_coop_count(&c);
    assert(c.x[0] == SCREEN && G32(SCREEN + 0x68c) == 1 && all(&c) == 0xf);   /* no session: as the game has it */
    on = 1;
    c.x[0] = SCREEN;
    hos_wonder_coop_how(&c);
    assert(c.x[0] == SCREEN && G32(SCREEN + 0x68c) == 2);
    assert(!enabled[0] && enabled[1] && !enabled[2] && !enabled[3]);
    for (int n = 2; n <= 4; n++) {
        session = (1 << n) - 1;
        screen(1), c.x[0] = SCREEN;
        hos_wonder_coop_count(&c);
        assert(c.x[0] == SCREEN && G32(SCREEN + 0x68c) == (uint32_t)n && all(&c) == 1 << (n - 1));
        screen(0), c.x[0] = SCREEN;
        hos_wonder_coop_count(&c);
        assert(G32(SCREEN + 0x68c) == 1 && all(&c) == (1 << n) - 1);   /* changed later: fewer, never more */
        tick++;
        assert(all(&c) == 0xf);   /* another screen's button at the same address, later */
    }
    session = 0xb;   /* the third left: the fourth keeps their place */
    screen(1), c.x[0] = SCREEN;
    hos_wonder_coop_count(&c);
    assert(G32(SCREEN + 0x68c) == 4);
    session = 1;   /* everyone else left */
    screen(1), c.x[0] = SCREEN;
    hos_wonder_coop_count(&c);
    assert(G32(SCREEN + 0x68c) == 2);
    screen(1), G64(SCREEN + 0x2b0) = 0, G64(ENTRY) = 0, c.x[0] = SCREEN;   /* a screen with no buttons */
    hos_wonder_coop_how(&c), hos_wonder_coop_count(&c);
    assert(c.x[0] == SCREEN);
    puts("ok");
    return 0;
}
'''


PRESSED = r'''
enum { WC_PLAYERS = 4, SHOWN = 16 };
typedef struct { uint32_t buttons; } WcInput;
typedef struct { WcInput in[WC_PLAYERS]; uint8_t active; } WcFrame;
static WcFrame shown[SHOWN];
static uint32_t tick;
static int me, net = 1;
static int wcn_on(void) { return net; }
static int wcn_slot(void) { return me; }
'''

PRESSED_CHECK = r'''
static int by(int player) { me = player; return hos_wonder_coop_pressed(0); }
static void frames(int n, uint32_t one, uint32_t two, uint32_t three) {
    while (n--) {
        tick++;
        shown[tick % SHOWN] = (WcFrame){{{one}, {two}, {three}, {1}}, 7};   /* (the fourth is not in the session) */
        presses_note();
    }
}
int main(void) {
    assert(by(0) && by(1));   /* no session: this PC's own */
    on = 1;
    frames(3, 0, 0, 0);
    assert(by(0) && !by(1));   /* nobody seen: the host's */
    frames(2, 1, 0, 0), frames(7, 0, 0, 0);
    assert(by(0) && !by(1));
    frames(3, 0, 1, 0);
    assert(!by(0) && by(1) && !by(2));
    frames(300, 0, 0, 2);      /* a dialog's answer comes long after the press; another button changes nothing */
    assert(!by(0) && by(1) && !by(2) && !by(3));
    frames(40, 0, 1, 0), frames(1, 1, 1, 0);   /* the second holds it, the host presses */
    assert(by(0) && !by(1));
    puts("ok");
    return 0;
}
'''

ORDER_CHECK = r'''
enum { QUEUE = 0x100, BOX = 0x1000, ACTORS = 0x2000, ACTORS_BOX = 0x3000 };
static uint64_t hand_over(uint64_t from) {   /* f_8014d9e0: the queue's workers and flags as the game then reads them */
    Ctx c = {{QUEUE, BOX}};
    c.x[30] = from;
    hos_wonder_coop_submit(&c);
    assert(c.x[0] == QUEUE && c.x[1] == BOX);
    return (uint64_t)G32(QUEUE + 0xfc) << 32 | G32(QUEUE + 0xf0);
}
static int actors(void) {
    Ctx c = {{ACTORS}};
    hos_wonder_coop_actors(&c);
    assert(c.x[0] == ACTORS);
    return hos_wonder_coop_in_order(ACTORS_BOX);
}
int main(void) {
    G32(QUEUE + 0xf0) = 0x3e, G32(QUEUE + 0xfc) = 4, G64(ACTORS + 0x100) = ACTORS_BOX, G32(ACTORS_BOX + 0xec) = 2;
    assert(hand_over(0x801fc950) == 0x40000003eULL && !hos_wonder_coop_in_order(BOX) && !actors());   /* no session */
    assert(!hos_wonder_coop_ran(ACTORS_BOX));
    on = 1;
    thread = "Loading";
    assert(hand_over(0x801fc950) == 0x40000003eULL && !hos_wonder_coop_in_order(BOX) && !actors());   /* another thread's */
    thread = "sead::MainThread";
    for (int frame = 0; frame < 3; frame++) {
        assert(hand_over(0x801fc950) == 0x500000000ULL && hos_wonder_coop_in_order(BOX) && actors());
        assert(hos_wonder_coop_ran(ACTORS_BOX));
        G32(ACTORS_BOX + 0xec) = 0;
        assert(!hos_wonder_coop_ran(ACTORS_BOX));
        G32(ACTORS_BOX + 0xec) = 2;
        assert(hand_over(0x8014d940) == 0x40000003eULL && !hos_wonder_coop_in_order(BOX) && !actors());   /* beside the next frame */
    }
    hand_over(0x801fc950), on = 0;
    assert(hand_over(0x801fc950) == 0x40000003eULL && !hos_wonder_coop_in_order(BOX) && !actors());
    puts("ok");
    return 0;
}
'''


class CoopMenu(unittest.TestCase):
    def test_a_graph_the_frame_waits_for_has_no_workers(self):
        source = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
        at = source.index("enum { QUEUES = 16 }")
        host = HOST + r'''
static const char *thread = "sead::MainThread";
static int hos_self(void) { return 1; }
static const char *hos_thread_name(int t) { (void)t; return thread; }
static uint32_t peek32(uint64_t a) { return hos_guest_range(a, 4) ? G32(a) : 0; }
static uint64_t peek64(uint64_t a) { return hos_guest_range(a, 8) ? G64(a) : 0; }
'''
        with tempfile.TemporaryDirectory() as folder:
            c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
            c.write_text(host + source[at:source.index("\n", source.index("int hos_wonder_coop_ran(")) + 1] + ORDER_CHECK, encoding="utf-8")
            subprocess.run([CC, "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", str(c), "-o", str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip(), "ok")

    def test_who_pressed(self):
        source = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
        at = source.index("static void presses_note(void) {")
        with tempfile.TemporaryDirectory() as folder:
            c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
            host = HOST.split("static void *hos_guest_range")[0] + "static int on;\nstatic int hos_wonder_coop_on(void) { return on; }\n"
            c.write_text(host + "static uint8_t pressed_by[32];\n" + PRESSED + source[at:source.index("\n}\n", source.index("int hos_wonder_coop_pressed(int button) {")) + 3] + PRESSED_CHECK, encoding="utf-8")
            subprocess.run([CC, "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-variable", str(c), "-o", str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip(), "ok")

    def test_choices_in_a_session(self):
        source = (ROOT / "host" / "wonder_coop_menu.c").read_text(encoding="utf-8")
        source = "\n".join(line for line in source.splitlines() if not line.startswith("#include"))
        with tempfile.TemporaryDirectory() as folder:
            c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
            c.write_text(HOST + source + CHECK, encoding="utf-8")
            subprocess.run([CC, "-O1", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip(), "ok")

    def test_every_hook_goes_in_once(self):
        lifted = '#include "a64.h"\n' + "".join(head + "    c->x[0] = 1;\n}\n" for head, _ in P.WONDER_COOP_HOOKS)
        done = P.patch_wonder_coop(lifted)
        for head, call in P.WONDER_COOP_HOOKS:
            self.assertEqual(done.count(head + call), 1)
        self.assertEqual(done.count(P.WONDER_COOP_DECL), 1)
        self.assertEqual(P.patch_wonder_coop(done), done)
        self.assertEqual(P.patch_wonder_coop('#include "a64.h"\nvoid f_80000000(void) {}\n'), '#include "a64.h"\nvoid f_80000000(void) {}\n')

    def test_the_update_runs_in_order(self):
        """The worker's part and the jobs that belong to one worker: both changed or neither (one alone leaves a graph unfinished)."""
        lifted = '#include "a64.h"\n' + "".join(old for old, _ in P.WONDER_COOP_ORDER)
        done = P.patch_wonder_coop(lifted)
        for old, new in P.WONDER_COOP_ORDER:
            self.assertEqual((done.count(new), done.count(old)), (1, new.count(old)))
        self.assertEqual(done.count(P.WONDER_COOP_DECL), 1)
        self.assertEqual(P.patch_wonder_coop(done), done)
        with self.assertRaises(RuntimeError):
            P.patch_wonder_coop('#include "a64.h"\n' + P.WONDER_COOP_ORDER[0][0])


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
