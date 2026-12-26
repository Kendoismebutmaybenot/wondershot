#!/usr/bin/env python3
"""Subframe rollback's preview and hint rules in host/wonder_coop_sync.c: what wc_preview shows before a tick (own latch
only while the next tick's own input is not final yet, remote hints for their tick and after, newest hint wins, seq wraps),
which stick movements wc_poll calls worth telling, and a hint whose tick is now final still contributing its held buttons
but not its stick. Pure sync code; no network, no game."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

TEST = r'''
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)

static int sticks(void) {
    WcSync s;
    wc_start(&s, 1, 0, 1, 0, 0);
    s.early = 1, s.fixed_delay = 1;
    WcInput in = {0};
    CHECK(wc_poll(&s, &in) == 0);                 /* (nothing changed yet) */
    in.stick[0] = 5000;
    CHECK(wc_poll(&s, &in) == 0);                 /* (inside the dead zone: centre) */
    in.stick[0] = 9000;
    CHECK(wc_poll(&s, &in) == 1);                 /* (out of the centre, half way) */
    in.stick[0] = 9100;
    CHECK(wc_poll(&s, &in) == 0);                 /* (same zone) */
    in.stick[0] = 25000;
    CHECK(wc_poll(&s, &in) == 1);                 /* (full) */
    in.stick[1] = 12000;
    CHECK(wc_poll(&s, &in) == 1);                 /* (turned to another of the eight ways) */
    in.stick[2] = 25000;
    CHECK(wc_poll(&s, &in) == 1);                 /* (the right stick's zone too) */
    in.stick[2] = 25000, in.stick[3] = 12000;
    CHECK(wc_poll(&s, &in) == 1);
    in.buttons = 4;
    CHECK(wc_poll(&s, &in) == 1);
    CHECK(wc_poll(&s, &in) == 0);
    return 0;
}

static int preview(void) {
    static WcSync s, a;
    WcFrame p;
    wc_start(&s, 1, 2, 7, 0, 0);
    s.early = 1;
    wc_start(&a, 1, 1, 7, 0, 0);
    a.early = 1, a.fixed_delay = 1;
    WcInput mine = {.buttons = 5, .stick = {111, 222, 0, 0}};
    CHECK(wc_poll(&s, &mine) == 1);
    /* tick 0: own latch is shown (have[slot] == next); no hint yet for player 1 */
    CHECK(wc_preview(&s, &p) == 1);
    CHECK(p.active == 7 && p.in[2].buttons == 5 && p.in[2].stick[0] == 111 && p.in[1].buttons == 0);
    s.ran[WC_HISTORY - 1] = p;
    CHECK(wc_preview(&s, &p) == 0);               /* (same as what the last tick ran with) */
    /* a hint from player 1 for tick 0: reading 2 then 4 in the same tick gives the tick 6 (the short 2 is kept) and
       held 4 (live), with its stick */
    WcInput press = {.buttons = 2, .stick = {100, 200, 0, 0}}, press_held = {.buttons = 4, .stick = {100, 200, 0, 0}};
    uint8_t h[WC_EARLY_SIZE];
    CHECK(wc_poll(&a, &press) == 1 && wc_poll(&a, &press_held) == 1 && wc_write_early(&a, 2, h, sizeof h) == WC_EARLY_SIZE);
    CHECK(wc_read(&s, 1, h, sizeof h) == 1);
    CHECK(s.have[0] == 0 && s.have[1] == 0 && s.have[2] == 0);   /* (a hint is no input) */
    CHECK(wc_preview(&s, &p) == 1);
    CHECK(p.in[1].buttons == 6 && p.in[1].stick[0] == 100 && p.in[1].stick[1] == 200);
    CHECK(p.in[2].buttons == 5 && p.in[0].buttons == 0);
    /* tick 1: own input already final (have[slot] = 2, next = 1), so preview must NOT show live; the hint's held and
       stick carry on */
    s.next = 1, s.have[2] = 2;
    s.log[2][1].buttons = 16, s.log[2][1].stick[0] = 900;
    s.log[0][0].buttons = 0;
    s.log[1][0].buttons = 0, s.log[1][0].stick[0] = 0;
    mine.buttons = 32, mine.stick[0] = 4321;
    wc_poll(&s, &mine);
    CHECK(wc_preview(&s, &p) == 1);
    CHECK(p.in[2].buttons == 16 && p.in[2].stick[0] == 900);   /* (final, not the live reading) */
    CHECK(p.in[1].buttons == 4 && p.in[1].stick[0] == 100);    /* (held buttons, hinted stick still applies) */
    /* a hint whose tick is now the one before the next still gives its held buttons, but its stick is older than the final */
    wc_start(&s, 1, 2, 7, 0, 0);
    s.early = 1, s.fixed_delay = 1;
    s.have[1] = 1, s.next = 1;
    s.log[1][0].stick[0] = -77, s.log[1][0].stick[1] = 88;
    s.log[1][0].buttons = 0;
    WcHint old = {0};
    old.valid = 1, old.tick = 0, old.seq = 1, old.buttons = 2, old.held = 7, old.stick[0] = 100, old.stick[1] = 200;
    s.hint[1] = old;
    CHECK(wc_preview(&s, &p) == 1);
    CHECK(p.in[1].buttons == 7 && p.in[1].stick[0] == -77 && p.in[1].stick[1] == 88);
    /* once the hint's tick is two or more behind have, nothing of it is used */
    s.have[1] = 2, s.next = 2;
    s.log[1][1].buttons = 8, s.log[1][1].stick[0] = 55;
    CHECK(wc_preview(&s, &p) == 1);
    CHECK(p.in[1].buttons == 8 && p.in[1].stick[0] == 55);
    /* early off: the live reading is never shown before its tick */
    wc_start(&s, 1, 2, 7, 0, 0);
    s.fixed_delay = 1;
    s.have[2] = 1, s.log[2][0].buttons = 64;
    mine.buttons = 128;
    wc_input(&s, &mine);
    CHECK(wc_preview(&s, &p) == 1);
    CHECK(p.in[2].buttons == 64);
    return 0;
}

static int hint_order(void) {
    WcSync s, a, a2;
    uint8_t h1[WC_EARLY_SIZE], h2[WC_EARLY_SIZE], h0[WC_EARLY_SIZE];
    wc_start(&s, 5, 2, 7, 0, 0);
    s.early = 1;
    wc_start(&a, 5, 1, 7, 0, 0);
    a.early = 1, a.fixed_delay = 1;
    wc_start(&a2, 5, 1, 7, 0, 0);
    a2.early = 1, a2.fixed_delay = 1;
    WcInput in = {.buttons = 4}, in8 = {.buttons = 8};
    CHECK(wc_poll(&a, &in));
    CHECK(wc_write_early(&a, 2, h1, sizeof h1) == WC_EARLY_SIZE);   /* tick 0, seq 1, buttons 4 */
    CHECK(wc_poll(&a2, &in8));
    a2.seq = 1;                                                      /* (the next seq: 2) */
    CHECK(wc_write_early(&a2, 2, h2, sizeof h2) == WC_EARLY_SIZE);   /* tick 0, seq 2, buttons 8 */
    CHECK(wc_read(&s, 1, h1, sizeof h1) == 1);
    CHECK(s.hint[1].seq == 1 && s.hint[1].buttons == 4);
    CHECK(wc_read(&s, 1, h2, sizeof h2) == 1);
    CHECK(s.hint[1].seq == 2 && s.hint[1].buttons == 8);
    CHECK(wc_read(&s, 1, h1, sizeof h1) == 0);                      /* (older seq is refused) */
    CHECK(s.hint[1].seq == 2 && s.hint[1].buttons == 8);
    /* seq wraps: 65535 then 0 is newer; 65535 again is older */
    wc_start(&s, 5, 2, 7, 0, 0);
    s.early = 1;
    in.buttons = 16;
    CHECK(wc_poll(&a, &in));
    a.seq = 65534;
    CHECK(wc_write_early(&a, 2, h1, sizeof h1) == WC_EARLY_SIZE);   /* seq 65535 */
    a.seq = 65535;
    CHECK(wc_write_early(&a, 2, h2, sizeof h2) == WC_EARLY_SIZE);   /* seq 0 */
    CHECK(wc_read(&s, 1, h1, sizeof h1) == 1);
    CHECK(s.hint[1].seq == 65535);
    CHECK(wc_read(&s, 1, h2, sizeof h2) == 1);
    CHECK(s.hint[1].seq == 0);
    CHECK(wc_read(&s, 1, h1, sizeof h1) == 0);                      /* 65535 is older than 0 */
    CHECK(s.hint[1].seq == 0);
    /* a tick already final is refused */
    s.have[1] = 1;
    CHECK(wc_write_early(&a, 2, h0, sizeof h0) == WC_EARLY_SIZE);   /* tick 0 (a.have still 0) */
    CHECK(wc_read(&s, 1, h0, sizeof h0) == 0);
    CHECK(s.hint[1].seq == 0);
    return 0;
}

int main(void) {
    if (sticks() || preview() || hint_order()) return 1;
    puts("PASS: preview shows latch/final/hints by rule; hints order by tick and seq across wrap");
    return 0;
}
'''


class PreviewHints(unittest.TestCase):
    def test_preview_and_hint_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "t.c", Path(tmp) / ("t.exe" if os.name == "nt" else "t")
            src.write_text(TEST, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT),
                            str(src), "-o", str(exe)], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
