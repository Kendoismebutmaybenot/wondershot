#!/usr/bin/env python3
"""Online Campaign's subframe poller (host/wonder_coop_net.c poller): hints sent to the others, rate limited per tick, while
the game thread reads the pad under the same reading lock. Cut from the real source and driven on a clock of its own; no
game, no network. Also checks HOS_COOP_EARLY=0 leaves the poller off and HOS_COOP_STICK=0 passes the stick as read."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

TEST = r'''
#include <windows.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int64_t clock_ns;
static int64_t hos_now_ns(void) { return clock_ns; }
static jmp_buf leave;
static int sleeps_left;
static void hos_sleep_ns(int64_t ns) {
    clock_ns += ns > 0 ? ns : 1;
    if (--sleeps_left <= 0) longjmp(leave, 1);
}
static int64_t later;
void hos_vi_frame_later(int64_t ns) { later += ns; }
static HANDLE stub_CreateThread(void *a, SIZE_T s, LPTHREAD_START_ROUTINE fn, void *arg, DWORD f, DWORD *id) {
    (void)a, (void)s, (void)fn, (void)arg, (void)f, (void)id;
    return NULL;
}
static BOOL stub_CloseHandle(HANDLE h) { (void)h; return 1; }
static void stub_Sleep(DWORD ms) { (void)ms; }
#define CreateThread stub_CreateThread
#define CloseHandle stub_CloseHandle
#define Sleep stub_Sleep
#include "host/wonder_coop_net.c"

static void env(const char *name, const char *value) {
#ifdef _WIN32
    _putenv_s(name, value);
#else
    if (value && *value) setenv(name, value, 1); else unsetenv(name);
#endif
}
enum { MAXS = 64 };
static struct { int64_t at; unsigned size; uint8_t data[64]; } got[MAXS];
static int ngot;
static int64_t sent_at;
static void fake_send(int to, const void *data, unsigned n) {
    (void)to;
    if (ngot < MAXS && n <= 64) {
        got[ngot].at = clock_ns, got[ngot].size = n;
        memcpy(got[ngot].data, data, n);
        ngot++;
    }
}
static int fake_receive(void *data, unsigned cap, int *from) { (void)data, (void)cap, (void)from; return -1; }
static const WcLink fake_link = {fake_send, fake_receive, NULL};
static int reading_no;
static void poll_buttons(WcInput *in) {
    memset(in, 0, sizeof *in);
    in->buttons = (uint32_t)(1u << (4 + (reading_no++ & 1)));
}
static void poll_noisy(WcInput *in) {
    memset(in, 0, sizeof *in);
    in->buttons = 0;
    in->stick[0] = (int16_t)(reading_no++ & 1 ? 120 : 0);   /* (a trembling centre: held by wc_steady) */
    in->stick[1] = 0;
}
static uint32_t u32(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static int drive(int iterations) {
    sleeps_left = iterations;
    if (setjmp(leave) == 0) {
        poller(NULL);
        return 0;
    }
    return 1;
}
int main(void) {
    env("HOS_COOP_EARLY", "1"), env("HOS_COOP_STICK", "1");
    clock_ns = 0;
    wcn_start(&fake_link, 77, 0, 3, 0, 8);
    if (!wcn_early(poll_buttons)) { printf("early did not turn on\n"); return 1; }
    ngot = 0, reading_no = 0;
    if (!drive(20)) return 1;
    WcCounts c;
    wcn_counts(&c);
    if (c.hints_sent != 4 || ngot != 4) { printf("hints sent %u, seen %d (want 4: the per-tick cap)\n", c.hints_sent, ngot); return 1; }
    for (int i = 0; i < ngot; i++) {
        const uint8_t *d = got[i].data;
        if (got[i].size != WC_EARLY_SIZE || d[0] != 'W' || d[1] != 'E' || d[2] != WC_VERSION) { printf("hint %d malformed (size %u)\n", i, got[i].size); return 1; }
        if (u32(d + 3) != 77 || u32(d + 7) != 1) { printf("hint %d wrong session/tick\n", i); return 1; }
        if (i && got[i].at - got[i - 1].at < 2000000) { printf("hints %d and %d only %lld ns apart\n", i - 1, i, (long long)(got[i].at - got[i - 1].at)); return 1; }
    }
    /* next tick: the cap starts again */
    stream.have[0] = 2;
    ngot = 0;
    if (!drive(10)) return 1;
    wcn_counts(&c);
    if (c.hints_sent != 8 || ngot != 4) { printf("next tick: hints sent %u, seen %d (want 4 more)\n", c.hints_sent, ngot); return 1; }
    /* the stick: trembling centre is held steady, and with HOS_COOP_STICK=0 passed as read */
    env("HOS_COOP_STICK", "1");
    wcn_start(&fake_link, 78, 0, 3, 0, 8);
    if (!wcn_early(poll_noisy)) return 1;
    reading_no = 0;
    if (!drive(6)) return 1;
    wcn_counts(&c);
    if (c.sticks_kept == 0) { printf("steadying did not hold the trembling stick\n"); return 1; }
    env("HOS_COOP_STICK", "0");
    wcn_start(&fake_link, 79, 0, 3, 0, 8);
    if (!wcn_early(poll_noisy)) return 1;
    if (!drive(6)) return 1;
    wcn_counts(&c);
    if (c.sticks_kept != 0 || c.sticks_taken != 0) { printf("HOS_COOP_STICK=0 still steadied the stick\n"); return 1; }
    /* HOS_COOP_EARLY=0: not on, no poller */
    env("HOS_COOP_EARLY", "0");
    wcn_start(&fake_link, 80, 0, 3, 0, 8);
    if (wcn_early(poll_buttons)) { printf("HOS_COOP_EARLY=0 still turned early on\n"); return 1; }
    puts("PASS: poller hints are bounded, 2 ms apart and per tick, and STICK/EARLY switches work");
    return 0;
}
'''


class EarlyNetTests(unittest.TestCase):
    def test_poller_hints_and_switches(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "t.c", Path(tmp) / ("t.exe" if os.name == "nt" else "t")
            src.write_text(TEST, encoding="utf-8")
            cmd = [CC, "-std=gnu11", "-O1", "-D_GNU_SOURCE", "-DHOS_H", "-I", str(ROOT), str(src),
                   str(ROOT / "host" / "wonder_coop_sync.c"), "-o", str(exe),
                   "-lws2_32" if os.name == "nt" else "-lpthread"]
            if os.name != "nt":
                cmd[1:1] = ["-I", str(ROOT / "host" / "posix")]
            subprocess.run(cmd, check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
