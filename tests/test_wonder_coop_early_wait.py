#!/usr/bin/env python3
"""Subframe rollback's early waiting in host/wonder_coop.c (wait_until): a correction noticed before a picture is made at
most once per picture, as late as still in time; the look happens even when the picture's time has already come (the early
path checked `now >= at` before looking, so a wrong guess at a picture's own moment was ignored until the next one); a
budget spell (spell_until) suppresses attempted corrections; and no look happens with no guesses in flight. Clock and network
stubbed; the scheduler slice is taken from the real source."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

HOST = r'''
/* This extracted scheduler deliberately omits consumers in the full host. Older Linux clang
   doesn't know this optional warning; don't reject an otherwise valid harness under -Werror. */
#ifdef __clang__
#if __has_warning("-Wunused-but-set-global")
#pragma clang diagnostic ignored "-Wunused-but-set-global"
#endif
#endif
#define hos_audio_coop_confirm(sure) (void)(sure)
#define hos_ach_play_confirm(sure) (void)(sure)
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define WC_NEVER 0xffffffffu
enum { PARTS = 16 };
static uint32_t tick, newest;
static int early = 1, part, parts_most = PARTS, rate = 60, cap = 60;
static float shown_part;
static int64_t clock_ns;
static int64_t hos_now_ns(void) { return clock_ns; }
static void hos_sleep_ns(int64_t ns) { if (ns > 0) clock_ns += ns; }
static int64_t hos_vi_frames_later(void) { return 0; }
static int hos_vi_wanted(void) { return cap; }
static int hos_wonder_coop_on(void) { return 1; }
static int wcn_on(void) { return 1; }
static uint32_t g_wrong = WC_NEVER;
static int look_calls, look_waits = -1;
static uint32_t wcn_look(uint32_t *sure, int waits) { (void)sure; look_calls++; look_waits = waits; return g_wrong; }
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
'''
MAIN = r'''
enum { MS = 1000000 };
static void reset(int64_t now, int64_t due_ns) {
    clock_ns = now, due = due_ns, tick = newest = 100, part = 0, shown_part = 0;
    early = 1, rate = 60, parts_most = PARTS;
    corrected = 0, spell_until = 0, replay_cost = 4 * MS, back_cost = 2 * MS, held_back = 0;
    look_calls = 0, look_waits = -1;
}
int main(void) {
    /* before the picture's time: the correction is held until its back time and made once */
    reset(50 * MS, 100 * MS);
    sure = 90, g_wrong = 95;   /* six ticks of 4 ms, the go back's own 2 ms, 1 ms to spare: at 73 ms */
    CHECK(wait_until(100 * MS) == 1);
    CHECK(clock_ns == 73 * MS);
    CHECK(held_back == 1 && corrected == 1);
    CHECK(look_calls >= 2 && look_waits == 0);
    /* one correction per picture: while corrected, wait_until does not look again */
    const int calls = look_calls;
    CHECK(wait_until(100 * MS) == 0);
    CHECK(clock_ns == 100 * MS && look_calls == calls && corrected == 1);
    /* a wrong guess noticed when the picture's own time has already come is still seen at once */
    reset(100 * MS, 50 * MS);
    sure = 90, g_wrong = 95;   /* (its go back was to begin at 23 ms) */
    CHECK(wait_until(50 * MS) == 1);
    CHECK(corrected == 1 && look_calls == 1 && held_back == 0);
    /* no guesses in flight (sure > newest): no look, just wait out the time */
    reset(40 * MS, 100 * MS);
    sure = 101, g_wrong = 95;
    CHECK(wait_until(50 * MS) == 0);
    CHECK(clock_ns == 50 * MS && look_calls == 0);
    /* a budget spell stops attempted corrections until the tick it names */
    reset(10 * MS, 100 * MS);
    sure = 90, g_wrong = 95, spell_until = 105, tick = 100;
    CHECK(wait_until(20 * MS) == 0);
    CHECK(clock_ns == 20 * MS && look_calls == 0);
    reset(10 * MS, 100 * MS);
    sure = 90, g_wrong = 95, spell_until = 105, tick = newest = 106, replay_cost = 4 * MS;
    CHECK(wait_until(20 * MS) == 1);
    CHECK(corrected == 1 && look_calls == 1);
    /* next_picture turns that into -1 (the caller goes back and runs again) */
    reset(100 * MS, 50 * MS);
    sure = 90, g_wrong = 95;
    CHECK(next_picture(1) == -1.0f);
    CHECK(corrected == 1);
    puts("PASS: early wait_until looks before every picture, corrects once, and honours spells");
    return 0;
}
'''


class EarlyScheduler(unittest.TestCase):
    def test_wait_until_early_path(self):
        coop = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
        slice_code = coop[coop.index("static int64_t due, made_at, takes;"):coop.index("/* How long ago the time was")]
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "t.c", Path(tmp) / ("t.exe" if os.name == "nt" else "t")
            src.write_text(HOST + slice_code + MAIN, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function",
                            "-Wno-unused-variable", str(src), "-o", str(exe)], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
