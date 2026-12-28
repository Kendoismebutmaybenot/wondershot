#!/usr/bin/env python3
"""The end of a tick in Online Campaign (host/wonder_coop.c hos_wonder_coop_frame), and the controllers it keeps, without the game.

A tick already known to be wrong is not copied: its check is given first all the same, so no look can make it sure without
one. And the controllers of the ticks: the game reads 16 back, from a tick run again too, with newer ticks already there.
(That going back without the copy gives the same memory: tests/test_wonder_rewind.py.)
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]
COOP = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")

ORDER = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define WC_NEVER 0xffffffffu
enum { SEEDED = 2, WC_PLAYERS = 4, LAP_KEEP, WHOLE = 16666666 };
static uint32_t tick, newest, sure, wrong_is, uncopied;
static int early, over, rate, guesses, kept, course = 1;
static FILE *trace;
static int calm = 100, tired, copies, judged_copies, own = 1;
static int64_t work, copied, lap_at, spent[LAP_KEEP + 1];
static int hos_rewind_on = 1, fail_keep, resume_now;
static struct {
    int guesses, loaded, clear;
    uint32_t judged;
    int64_t keep, clear_from;
    const char *resume;
} strain;
static void judge_cost(void) {}
static int loading(void) { return 0; }
static int judge(int t, int still) {
    (void)still;
    judged_copies = early ? (int)(copied / 1000) : copies;
    if (resume_now) strain.resume = "fits";
    return t;
}
static int rested(const char *why) { (void)why; strain.resume = NULL; return 0; }
static int wcn_guess(int n);
static char done[128];
static void did(const char *what) { strcat(done, what); }
static int wcn_guess(int n) { guesses = n; did("guess "); return 1; }
static int64_t hos_now_ns(void) { return copies ? 1000 : 0; }
static int rate_now(int course) { (void)course; return rate; }
static int wcn_on(void) { return 1; }
static int wcn_guesses(void) { return guesses; }
static uint32_t state_sum(void) { return 7; }
static void wcn_check(uint32_t t, uint32_t sum) { (void)t, (void)sum; did("check "); }
static uint32_t look(void) { did("look "); sure = wrong_is == WC_NEVER ? tick + 1 : wrong_is; return wrong_is; }
static int hos_rewind_keep(uint32_t t, int whole) { (void)t, (void)whole; did("keep "); copies++; return !fail_keep; }
static void hos_rewind_pass(uint32_t t) { (void)t; did("pass "); }
static void prime_course(int course) { (void)course; }
static void state_trace(void) {}
static void hos_threads_wakes(char *out, size_t n) { (void)n; *out = 0; }
#define lap(x) (void)0
static int back_to(uint32_t w) { char t[32]; sprintf(t, "back to before %u ", w); did(t); return 1; }
static int again(void) { did("again"); return 1; }
@SKIPS@
static void frame_end(void) {
    int back = 0; (void)back;
@BLOCK@
}
#define CHECK(x) do { if (!(x)) { printf("line %d: %s: \"%s\"\n", __LINE__, #x, done); return 1; } } while (0)
static const char *ends(int with_early, uint32_t wrong) {
    early = with_early, tick = newest = 100, wrong_is = wrong, done[0] = 0, sure = 90;
    copies = judged_copies = 0, copied = 0;
    frame_end();
    return done;
}
int main(void) {
    guesses = 8, rate = 60;
    const int skips = skips_wrong();
    CHECK(!strcmp(ends(1, WC_NEVER), skips ? "check look keep look " : "check keep look "));
    CHECK(judged_copies == 1);
    /* known wrong: the check first, no copy, and one look's answer is what is gone back from */
    CHECK(!strcmp(ends(1, 97), skips ? "check look back to before 97 again" : "check keep look back to before 97 again"));
    CHECK(uncopied == (skips ? 1u : 0u) && kept == !skips);
    CHECK(!strcmp(ends(1, 100), skips ? "check look back to before 100 again" : "check keep look back to before 100 again"));
    /* without subframe rollback: as before */
    CHECK(!strcmp(ends(0, WC_NEVER), "check keep look "));
    CHECK(!judged_copies);
    CHECK(!strcmp(ends(0, 97), "check keep look back to before 97 again"));
    guesses = 0;   /* (no guesses, 60 FPS: nothing kept either way) */
    CHECK(!strcmp(ends(1, WC_NEVER), skips ? "check look pass look " : "check pass look "));
    tired = resume_now = fail_keep = 1, strain.guesses = 3;
    ends(1, WC_NEVER);
    CHECK(strstr(done, "keep ") && !strstr(done, "guess ") && tired && !kept);
    fail_keep = 0;
    ends(1, WC_NEVER);
    CHECK(strstr(done, "keep guess ") && !tired && kept && guesses == 3);
    /* Menu/map/transition: no rollback checkpoint or fractional guest frames, even at 120.
       Returning to a playable course must restore high-rate presentation and rollback. */
    course = 0; rate = 120; guesses = 8;
    ends(1, WC_NEVER);
    CHECK(!kept && !copies && rate == 60 && strstr(done, "pass ") && strstr(done, "check "));
    course = 1; rate = 120;
    ends(1, WC_NEVER);
    CHECK(kept && copies == 1 && rate == 120 && strstr(done, "keep "));
    puts(skips ? "skips" : "copies");
    return 0;
}
'''

PADS = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "host/wonder_coop_sync.h"
@SHOWN@
static uint32_t tick;
static int ahead;
static WcFrame shown[SHOWN], ahead_frame;
@PAD@
static WcFrame of(uint32_t t) {
    WcFrame f = {0};
    f.active = 1, f.in[0].buttons = t * 7 + 1;
    return f;
}
int main(void) {
    /* up to `newest`, back by as many ticks as any session guesses, run again one by one: every one of the 16 before is there */
    for (uint32_t newest = 40; newest < 200; newest++)
        for (uint32_t back = 1; back <= WC_GUESSES_MAX; back++) {
            memset(shown, 0, sizeof shown);
            for (uint32_t t = 1; t <= newest; t++) shown[t % SHOWN] = of(t);
            for (tick = newest - back + 1; tick <= newest; tick++) {
                shown[tick % SHOWN] = of(tick);
                for (int n = 0; n < 16; n++) {
                    uint64_t number, buttons;
                    int32_t stick[4];
                    if (!hos_wonder_coop_pad(0, n, &number, &buttons, stick) || number != tick - (uint32_t)n || buttons != of(tick - (uint32_t)n).in[0].buttons) {
                        printf("newest %u, run again %u, %d back: %llu\n", newest, tick, n, (unsigned long long)buttons);
                        return 1;
                    }
                }
            }
        }
    puts("ok");
    return 0;
}
'''


QUIESCENCE = r"""
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
static uint32_t tick = 12;
static int timeouts, calls, restores, ended, ahead;
static int shown_part;
static int64_t began, settled;
static int ahead_frame, shown[1];
enum { SHOWN = 1, LAP_QUIET, LAP_SETTLE, LAP_WAIT, LAP_ASIDE };
#define WC_NEVER UINT32_MAX
static int over, running = 1, late_waits;
static int matched(const char *name) { (void)name; return 1; }
#define loads_and_workers matched
#define frame_and_picture matched
static int64_t hos_threads_settle(int (*which)(const char *), int64_t limit, const char **busy) {
    (void)which; (void)limit; *busy = "worker";
    return ++calls <= timeouts ? -1 : 1;
}
static int still;
static void hos_threads_parked_still(int on) { still = on; }
#define hos_log(...) (void)0
#define hos_threads_aside(...) (void)0
#define hos_threads_hold_classes(...) (void)0
#define hos_threads_hold(...) (void)0
#define hos_threads_late(...) (void)0
#define hos_audio_by_ticks() (void)0
#define hos_audio_coop_begin(t) (void)(t)
#define hos_audio_coop_end(t) (void)(t)
#define hos_audio_tick_frame(...) 0
#define lap(...) (void)0
static void wcn_leave(void) {}
static void ends(void) { ended++; }
static void step_set(float part) { (void)part; }
static int hos_threads_late_waits(void) { return late_waits--; }
static uint32_t tick_sure(void) { return WC_NEVER; }
static int back_to(uint32_t t) { (void)t; return 0; }
static int again(void) { return 0; }
static void trace_picture(int part, int64_t from, const int *f) { (void)part; (void)from; (void)f; }
static int hos_rewind_back(uint32_t t) { (void)t; assert(calls > timeouts && !still); restores++; return 1; }
@SETTLE@
@QUIET@
@ABORT@
static void picture(void) {
@PICTURE@
}
static void whole(void) {
@WHOLE@
    assert(calls > timeouts);
}
int main(int argc, char **argv) {
    (void)argv;
    if (argc > 1 && argv[1][0] == 'w') {
        whole();
        assert(calls == 2 && !ended && running);
        timeouts = 100, calls = 0;
        whole();
        assert(calls == 2 && ended == 1 && !running && settled < 0);
    } else if (argc > 1) {
        timeouts = 100, settled = -1;
        settle_late();
        assert(settled < 0);
    } else {
        timeouts = 1;
        picture();
        assert(restores == 1 && calls == 2 && !ended);
        timeouts = 100, calls = 0;
        picture();
        assert(restores == 1 && ended == 1);
    }
    puts("ok");
    return 0;
}
"""


def between(start, end):
    return COOP[COOP.index(start):COOP.index(end)]


def build(folder, code):
    c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
    c.write_text(code, encoding="utf-8")
    subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(ROOT), str(c), "-o", str(exe)], check=True)
    return str(exe)


class CoopKeepTests(unittest.TestCase):
    def test_worker_timeout_vetoes_restore_and_stays_an_error(self):
        settle = between("/* A timed-out worker", "int hos_wonder_coop_loaded")
        quiet = between("static int quiet(", "static void presses_note(void);")
        picture = between("        if (!quiet())", "        const int64_t took = hos_now_ns() - began;")
        abort = between("static void abort_workers(void)", "/* Back to before `wrong`")
        whole = between("        settle();", "        trace_picture(0,")
        code = QUIESCENCE.replace("@SETTLE@", settle).replace("@QUIET@", quiet).replace("@PICTURE@", picture)
        code = code.replace("@ABORT@", abort).replace("@WHOLE@", whole)
        with tempfile.TemporaryDirectory() as folder:
            exe = build(folder, code)
            for args in ([], ["late"], ["whole"]):
                with self.subTest(args=args):
                    done = subprocess.run([exe, *args], capture_output=True, text=True, timeout=10)
                    self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stdout + done.stderr)

    def test_a_tick_known_wrong_is_not_copied(self):
        code = ORDER.replace("@SKIPS@", between("static int skips_wrong(void) {", "/* Waits until this tick's guesses are known"))
        code = code.replace("@BLOCK@", between("        rate = tick < newest ? rate : rate_now(course);", "        laps();"))
        with tempfile.TemporaryDirectory() as folder:
            exe = build(folder, code)
            for switch, says in ((None, "skips"), ("1", "skips"), ("0", "copies")):
                env = dict(os.environ)
                env.pop("HOS_COOP_KEEP_LATE", None)
                if switch:
                    env["HOS_COOP_KEEP_LATE"] = switch
                done = subprocess.run([exe], capture_output=True, text=True, timeout=60, env=env)
                self.assertEqual((done.returncode, done.stdout.strip()), (0, says), done.stdout + done.stderr)

    def test_the_controllers_of_sixteen_ticks_are_there_in_a_tick_run_again(self):
        shown = next(row for row in COOP.splitlines() if row.startswith("enum { SHOWN"))
        pad = between("/* The controller of player `id` `back` ticks ago", "/* Who pressed each button last")
        code = PADS.replace("@SHOWN@", shown).replace("@PAD@", pad)
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([build(folder, code)], capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stdout)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
