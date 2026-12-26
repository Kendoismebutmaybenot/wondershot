"""Online co-op (host/wonder_coop_sync.c): a PC that stops guessing for a while must not lose a wrong guess it was just told of,
and a datagram cut off in its state sums is refused. No game code or game files."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

TEST = r'''
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static WcSync a, b;
static void tick(WcSync *s, uint32_t buttons, WcFrame *out) {
    const WcInput in = {.buttons = buttons};
    wc_input(s, &in);
    wc_tick(s, out);
}
static void tell(WcSync *from, WcSync *to) {
    uint8_t d[WC_PACKET_MAX];
    const unsigned n = wc_write(from, to->slot, d, sizeof d);
    wc_read(to, from->slot, d, n);
}
int main(void) {
    WcFrame f;
    /* `a` runs ticks ahead of what `b` presses; then it learns of the press, and stops guessing before it looked for it */
    for (int ahead = 1; ahead <= 4; ahead++) {
        wc_start(&a, 7, 0, 3, 1, 0), wc_start(&b, 7, 1, 3, 1, 0);
        a.guesses = b.guesses = WC_GUESSES, a.fixed_delay = b.fixed_delay = 1;
        for (int i = 0; i < ahead; i++) tick(&a, 8, &f);
        for (int i = 0; i < ahead; i++) tick(&b, 4, &f);
        tell(&b, &a);
        for (int k = 0; k < 3; k++) CHECK(!wc_guess(&a, 0));   /* (asked every tick until it can be) */
        CHECK(a.guesses == WC_GUESSES);
        CHECK(wc_wrong(&a) == 1);
        int again = 0;
        while (wc_again(&a, &f)) { CHECK(f.in[0].buttons == 8 && f.in[1].buttons == 4); again++; }
        CHECK(again == ahead);
        CHECK(wc_wrong(&a) == WC_NEVER && a.sure == a.next);
        CHECK(wc_guess(&a, 0) && !a.guesses);
        /* the next tick is the next one, not one of those before */
        tick(&b, 5, &f), tell(&b, &a);
        const uint32_t next = a.next;
        tick(&a, 9, &f);
        CHECK(a.next == next + 1 && f.in[0].buttons == 9 && f.in[1].buttons == 5);
    }
    /* cut off anywhere, a datagram is refused or gives no more than it holds; in its sums it is refused */
    wc_start(&a, 7, 0, 3, 1, 0), wc_start(&b, 7, 1, 3, 1, 0);
    a.guesses = b.guesses = WC_GUESSES;
    for (uint32_t t = 1; t < 9; t++) {
        tick(&b, t, &f), tell(&a, &b), tick(&a, t, &f), tell(&b, &a);
        while (wc_wrong(&b) != WC_NEVER) while (wc_again(&b, &f)) wc_check(&b, b.at - 1, (b.at - 1) * 77);   /* (each run gives its own) */
        wc_check(&b, t, t * 77);
    }
    uint8_t d[WC_PACKET_MAX];
    const unsigned n = wc_write(&b, 0, d, sizeof d);
    /* 'W' 'C' version frozen, session, ran, have and drop of four, spare guesses redo, the number of sums */
    const unsigned head = 4 + 4 + 4 + 4 * 8 + 3;
    CHECK(n > head + 1 && d[head] > 0 && d[head] <= 4);
    for (unsigned cut = head + 1; cut < head + 1 + d[head] * 8u; cut++) {
        const WcPeer was = a.peer[1];
        CHECK(!wc_read(&a, 1, d, cut));
        CHECK(!memcmp(&was, &a.peer[1], sizeof was));
    }
    CHECK(wc_read(&a, 1, d, n));
    puts("no wrong guess lost, no cut off sums taken");
    return 0;
}
'''


# the real exchange, its reading and its "who is gone" run by hand on a clock of the test's own (no thread, no socket)
HINTS = r'''
#include <winsock2.h>
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int64_t clock_ns;
static int64_t hos_now_ns(void) { return clock_ns; }
void hos_vi_frame_later(int64_t ns) { (void)ns; }
static void hos_sleep_ns(int64_t ns) { (void)ns; }
#include "host/wonder_coop_net.c"
static WcSync other;
static uint8_t queued[WC_PACKET_MAX];
static unsigned waiting;
static void send_nothing(int to, const void *data, unsigned n) { (void)to, (void)data, (void)n; }
static int receive(void *data, unsigned cap, int *from) {
    const int n = (int)waiting;
    (void)cap;
    if (!n) return -1;
    memcpy(data, queued, waiting), waiting = 0, *from = 1;
    return n;
}
/* 1: the other player is still in after 30 s of it sending only hints (`full`: its datagrams as ever) */
static int still_there(int full) {
    wire = (WcLink){send_nothing, receive, NULL};
    wc_start(&stream, 9, 0, 3, 1, 0), wc_start(&other, 9, 1, 3, 1, 0);
    stream.early = other.early = 1, stream.guesses = other.guesses = WC_GUESSES;
    state = WCN_PLAYING, met = 0, started = clock_ns;
    memset(heard, 0, sizeof heard);
    for (int step = 0; step < 300; step++) {
        WcInput in = {.buttons = (uint32_t)step & 1};
        clock_ns += 100000000;
        if (step == 0 || full) waiting = wc_write(&other, 0, queued, sizeof queued);
        else wc_poll(&other, &in), waiting = wc_write_early(&other, 0, queued, sizeof queued);
        if (stream.frozen >> 1 & 1) break;   /* (gone: nothing more is taken from it) */
        if (!waiting || !read_all(clock_ns)) return -1;
        look(clock_ns);
    }
    return !(stream.frozen >> 1 & 1) && wc_active(&stream, 1);
}
int main(void) {
    const int full = still_there(1), hints = still_there(0);
    printf("in after 30 s: %d with its datagrams, %d with hints only\n", full, hints);
    return !(full == 1 && hints == 0);
}
'''


class Guess(unittest.TestCase):
    def test_guess(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / "t.c", Path(folder) / "t.exe"
            source.write_text(TEST, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            print(done.stdout.strip())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


    @unittest.skipUnless(os.name == "nt", "Windows' headers")
    def test_hints_are_no_sign_of_life(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / "t.c", Path(folder) / "t.exe"
            source.write_text(HINTS, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-DHOS_H", "-I", str(ROOT), str(source), str(ROOT / "host" / "wonder_coop_sync.c"), "-o", str(program), "-lws2_32"], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            print(done.stdout.strip())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    options, rest = parser.parse_known_args()
    CC = options.cc
    unittest.main(argv=[sys.argv[0], *rest])
