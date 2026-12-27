#!/usr/bin/env python3
"""Online Campaign's lab mode with no guesses (host/wonder_coop_net.c read_all): a PC playing alone with HOS_COOP_GUESS=0
and HOS_COOP_LAB=... must not hold its own inputs back for ever while a tick waits. It did, with the game's own waits: the scripted
player's input waited for this one's. No game, no script file."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

TEST = r'''
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int64_t clock_ns;
static int64_t hos_now_ns(void) { clock_ns += 1000; return clock_ns; }
static void hos_sleep_ns(int64_t ns) { clock_ns += ns > 0 ? ns : 1; }
void hos_vi_frame_later(int64_t ns) { (void)ns; }
#include "host/wonder_coop_net.c"

static void script(WcFrame *f, uint32_t tick) {
    memset(f, 0, sizeof *f);
    f->active = 3;
    f->in[0].buttons = tick & 1 ? 1u : 0u;
    f->in[1].buttons = tick > 100 ? 0u : 1u;
}
int main(void) {
    /* HOS_COOP_GUESS=0 alone, with waits (certain): the script supplies the other player's input one tick at a time.
       Before the fix, read_all held every input back (have stayed equal to next) and wcn_frame waited for ever. */
    wcn_lab_alone(2, 0, 1, script);
    WcInput local = {0};
    WcFrame out;
    uint32_t sure = 0;
    wcn_look(&sure, 1);   /* (the game's wait-for-loads look sets alone.now: the case that froze) */
    for (int t = 0; t < 12; t++) {
        local.buttons = (uint32_t)(t & 1);
        const int got = wcn_frame(fill_local, &out, 1);
        if (got != 1) { printf("tick %d: wcn_frame returned %d\n", t, got); return 1; }
        if (!(out.active & 3)) { printf("tick %d: active %u\n", t, out.active); return 1; }
    }
    /* Ordinary confirmed scene waits still wake the scripted transport but do not repeatedly
       poison the network delay estimator with a fake loading interval. Real load waits do. */
    wcn_look(&sure, WC_CERTAIN_LOAD);
    const uint32_t last_load = stream.loads;
    stream.next++;
    wcn_look(&sure, WC_CERTAIN_SCENE);
    if (!alone.now || stream.loads != last_load) return 2;
    wcn_look(&sure, WC_CERTAIN_LOAD);
    if (stream.loads != stream.next) return 3;
    /* guesses: the scripted others are late, so the first ticks are guessed and then corrected */
    wcn_lab_alone(2, 2, 1, script);
    int saw_again = 0;
    for (int t = 0; t < 30; t++) {
        local.buttons = (uint32_t)(t & 1);
        int got = wcn_frame(fill_local, &out, 0);
        if (got == 2) {
            uint32_t sure = 0;
            if (wcn_look(&sure, 0) == WC_NEVER) { printf("got 2 but wcn_look has none\n"); return 1; }
            for (WcFrame f; wcn_again(&f);) saw_again++;
            got = wcn_frame(fill_local, &out, 0);
        }
        if (got != 1) { printf("guessing tick %d: wcn_frame returned %d\n", t, got); return 1; }
    }
    if (!saw_again) { printf("the late script never made a wrong guess\n"); return 1; }
    puts("PASS: alone with no guesses runs; with guesses the late script corrects");
    return 0;
}
'''
# (fill_local is declared after the source is included; put its definition before main)
TEST = TEST.replace('static void script(WcFrame *f, uint32_t tick) {',
                    'static void fill_local(WcInput *in) { static int n; memset(in, 0, sizeof *in); in->buttons = (uint32_t)(n++ & 1); }\n'
                    'static void script(WcFrame *f, uint32_t tick) {')


class LabAlone(unittest.TestCase):
    def test_alone_no_guesses_does_not_wait_for_ever(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "t.c", Path(tmp) / ("t.exe" if os.name == "nt" else "t")
            src.write_text(TEST, encoding="utf-8")
            cmd = [CC, "-std=gnu11", "-O1", "-D_GNU_SOURCE", "-DHOS_H", "-I", str(ROOT), str(src),
                   str(ROOT / "host" / "wonder_coop_sync.c"), "-o", str(exe),
                   "-lws2_32" if os.name == "nt" else "-lpthread"]
            if os.name != "nt":
                cmd[1:1] = ["-I", str(ROOT / "host" / "posix")]
                cmd += [str(ROOT / "host" / "posix" / "win32_posix.c"), "-pthread", "-ldl", "-lm"]
            subprocess.run(cmd, check=True)
            try:
                r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
            except subprocess.TimeoutExpired:
                self.fail("alone with guesses=0 froze waiting for an input it held back (Park freeze)")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
