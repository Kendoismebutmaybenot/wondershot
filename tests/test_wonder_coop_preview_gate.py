#!/usr/bin/env python3
"""Subframe rollback's in-between pictures in host/wonder_coop.c: preview() gating and hos_wonder_coop_pad() with a preview
ahead. Cut from the real source; the game's threads, load state and wcn_preview are stubs. Checks: preview only in a course,
after SEEDED, on the newest tick, with films not running, and refuses a new PLUS or MINUS (bits 10/11) while allowing one
already held; a previewed frame is what pad reports as tick+1, while the old ticks still come from `shown`."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

HOST = r'''
#include "host/wonder_coop_sync.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { SHOWN = 16, SEEDED = 100 };
static uint32_t tick, newest;
static WcFrame shown[SHOWN], ahead_frame;
static int ahead;
static int course = 1, settle_ret = 0, preview_ret = 1, preview_calls, preview_arg_ok;
static WcFrame next_frame;
static int in_course(void) { return course; }
static int films(const char *name) { (void)name; return 0; }
static int64_t hos_threads_settle(int (*which)(const char *), int64_t wait, const char **busy) {
    (void)which, (void)wait, (void)busy;
    return settle_ret;
}
static int wcn_preview(WcFrame *out) {
    preview_calls++;
    preview_arg_ok = out == &ahead_frame;
    *out = next_frame;
    return preview_ret;
}
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
'''
MAIN = r'''
static void reset_preview(void) {
    tick = newest = 100, course = 1, settle_ret = 0, preview_ret = 1, preview_calls = 0, preview_arg_ok = 0;
    memset(shown, 0, sizeof shown);
    memset(&next_frame, 0, sizeof next_frame);
    next_frame.active = 3;
    next_frame.in[0].buttons = 1, next_frame.in[1].buttons = 2;
    shown[tick % SHOWN].active = 3;
    shown[tick % SHOWN].in[0].buttons = 0, shown[tick % SHOWN].in[1].buttons = 0;
}
int main(void) {
    /* the ordinary case: a preview of the newest tick in a course */
    reset_preview();
    CHECK(preview() == 1 && preview_calls == 1 && preview_arg_ok);
    CHECK(ahead_frame.active == 3 && ahead_frame.in[0].buttons == 1 && ahead_frame.in[1].buttons == 2);
    /* every gate */
    reset_preview(); tick = 99, newest = 99;
    CHECK(preview() == 0 && preview_calls == 0);                 /* before SEEDED */
    reset_preview(); newest = 101;
    CHECK(preview() == 0 && preview_calls == 0);                 /* not the newest tick */
    reset_preview(); course = 0;
    CHECK(preview() == 0 && preview_calls == 0);                 /* not in a course */
    reset_preview(); settle_ret = -1;
    CHECK(preview() == 0 && preview_calls == 0);                 /* a film / threads not settled */
    reset_preview(); preview_ret = 0;
    CHECK(preview() == 0 && preview_calls == 1);                 /* wcn_preview says nothing differs */
    /* PLUS (bit 10) or MINUS (bit 11) newly pressed in the previewed frame: refused; other buttons: allowed */
    reset_preview(); next_frame.in[1].buttons |= 1u << 10;
    CHECK(preview() == 0 && preview_calls == 1);
    reset_preview(); next_frame.in[0].buttons |= 1u << 11;
    CHECK(preview() == 0);
    reset_preview(); next_frame.in[0].buttons = 1u << 10, shown[tick % SHOWN].in[0].buttons = 1u << 10;
    CHECK(preview() == 1);                                      /* held from before: not a new press */
    reset_preview(); next_frame.in[0].buttons = 1u << 9;
    CHECK(preview() == 1);                                      /* another button is fine */
    reset_preview(); next_frame.active = 1, next_frame.in[1].buttons = 1u << 10;
    CHECK(preview() == 1);                                      /* inactive player's bits ignored */
    /* pad with and without a preview ahead */
    reset_preview();
    ahead = 0;
    shown[100 % SHOWN].in[0].buttons = 11, shown[100 % SHOWN].in[0].stick[0] = 111;
    shown[99 % SHOWN].active = 1, shown[99 % SHOWN].in[0].buttons = 22, shown[99 % SHOWN].in[0].stick[0] = 222;
    ahead_frame.active = 3, ahead_frame.in[0].buttons = 33, ahead_frame.in[0].stick[0] = 333;
    ahead_frame.in[1].buttons = 44;
    uint64_t number = 0;
    int32_t stick[4] = {0};
    uint64_t buttons = 0;
    CHECK(hos_wonder_coop_pad(0, 0, &number, &buttons, stick) == 1 && number == 100 && buttons == 11 && stick[0] == 111);
    CHECK(hos_wonder_coop_pad(0, 1, &number, &buttons, stick) == 1 && number == 99 && buttons == 22 && stick[0] == 222);
    ahead = 1;
    CHECK(hos_wonder_coop_pad(0, 0, &number, &buttons, stick) == 1 && number == 101 && buttons == 33 && stick[0] == 333);
    CHECK(hos_wonder_coop_pad(1, 0, &number, &buttons, stick) == 1 && number == 101 && buttons == 44);
    CHECK(hos_wonder_coop_pad(0, 1, &number, &buttons, stick) == 1 && number == 100 && buttons == 11 && stick[0] == 111);
    CHECK(hos_wonder_coop_pad(0, 2, &number, &buttons, stick) == 1 && number == 99 && buttons == 22);
    CHECK(hos_wonder_coop_pad(3, 0, &number, &buttons, stick) == 0 && buttons == 0);   /* inactive in the previewed frame */
    CHECK(hos_wonder_coop_pad(4, 0, &number, &buttons, stick) == 0);                     /* no such player */
    tick = 0, ahead = 0;
    CHECK(hos_wonder_coop_pad(0, 1, &number, &buttons, stick) == 0);                     /* more ticks back than there are */
    tick = 30, ahead = 0, shown[30 % SHOWN].active = 1;
    CHECK(hos_wonder_coop_pad(0, 16, &number, &buttons, stick) == 0);                    /* beyond the shown history */
    puts("PASS: preview gates PLUS/MINUS and out-of-course; pad reports the previewed tick+1 ahead");
    return 0;
}
'''


class PreviewGatePad(unittest.TestCase):
    def test_preview_gates_and_pad_ahead(self):
        coop = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
        start = coop.index("/* A picture between two ticks is made with what is pressed by now")
        end = coop.index("/* The start of the game's frame", start)
        preview = coop[start:end]
        start = coop.index("int hos_wonder_coop_pad(uint32_t id")
        end = coop.index("/* Who pressed each button last", start)
        pad = coop[start:end]
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "t.c", Path(tmp) / ("t.exe" if os.name == "nt" else "t")
            src.write_text(HOST + preview + pad + MAIN, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                            "-Wno-unused-variable", "-I", str(ROOT), str(src), "-o", str(exe)], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
