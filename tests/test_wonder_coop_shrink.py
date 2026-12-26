#!/usr/bin/env python3
"""A player's input delay shrinks (Auto, or after a spell or a load): no press, release or stick flick made meanwhile is lost or
merged with another (host/wonder_coop_sync.c wc_input). The real code, no game.

A shorter delay leaves a tick's reading out. It did so for as many readings as the delay shrank by, whatever they said, so a
release and a press made within them were one press.
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]

HARNESS = r'''
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (early %d, delay %d to %d, pattern %d, at %d)\n", __LINE__, #x, early, from, to, pattern, at); return 1; } } while (0)
enum { N = 400, DROP = 20 };
static int early, from, to, pattern, at;
static uint32_t rng;
static uint32_t draw(uint32_t below) { rng ^= rng << 13, rng ^= rng >> 17, rng ^= rng << 5; return rng % below; }
/* what a reading says: the buttons, and where each stick points as far as the game could tell */
static uint64_t says(const WcInput *in) {
    return (uint64_t)in->buttons << 32 | wc_stick_class(in->stick[0], in->stick[1]) << 16 | wc_stick_class(in->stick[2], in->stick[3]);
}
/* patterns: 0 a change every other reading (as fast as a release and press can be seen), 1 taps of one reading with quiet between,
   2 stick flicks, 3 random, 4 every reading different, 5 and 6 a one-tick crossing of the half-stick threshold each way */
static void reading(int n, WcInput *in) {
    memset(in, 0, sizeof *in);
    if (pattern == 0) in->buttons = n / 2 & 1;
    else if (pattern == 1) in->buttons = n % 5 == 0 ? 3 : 0;
    else if (pattern == 2) in->stick[0] = n % 4 == 0 ? 32000 : 0, in->stick[3] = n % 7 == 0 ? -32000 : 0;
    else if (pattern == 3) {
        static WcInput was;
        if (!n) memset(&was, 0, sizeof was);
        if (!draw(3)) was.buttons ^= 1u << draw(3);
        if (!draw(6)) was.stick[0] = (int16_t)(((int)draw(3) - 1) * 32000);
        *in = was;
    } else if (pattern == 4) in->buttons = n & 1;
    else in->stick[0] = (n == DROP) == (pattern == 5) ? 17000 : 16000;
}
int main(void) {
    static const int drops[][2] = {{4, 0}, {4, 2}, {3, 2}, {2, 0}, {8, 1}, {1, 0}};
    for (early = 0; early <= 1; early++)
    for (unsigned d = 0; d < sizeof drops / sizeof *drops; d++)
    for (pattern = 0; pattern <= 6; pattern++)
    for (int seed = 1; seed <= (pattern == 3 ? 50 : 1); seed++) {
        WcSync s;
        static uint64_t read[N], kept[N + 16];
        from = drops[d][0], to = drops[d][1], rng = (uint32_t)seed * 2654435761u | 1;
        wc_start(&s, 1, 0, 1, 1, from), s.early = early, s.fixed_delay = 1;   /* (alone: the delay is what is set here) */
        int reached = 0, logged = 1;
        for (at = 0; at < N; at++) {
            WcInput in;
            reading(at, &in);
            if (at == DROP) s.delay = to;
            if (early) wc_poll(&s, &in);
            const uint32_t was = s.have[0];
            wc_input(&s, &in);
            read[at] = says(&in);
            for (uint32_t t = was; t < s.have[0]; t++) kept[logged++] = says(&AT(s.log[0], t));
            /* never more delay than there was */
            CHECK((int)(s.have[0] - s.next) - 1 <= from);
            if (at >= DROP && !reached && s.held == to) reached = at - DROP + 1;
            WcFrame f;
            CHECK(wc_tick(&s, &f) == WC_OK);
        }
        /* the same changes in the same order (what was read at the very end may still be on its way) */
        uint64_t a[N + 16], b[N + 16], last = 0;
        int na = 0, nb = 0;
        for (int i = 0; i < N; i++) if (read[i] != last) a[na++] = last = read[i];
        last = 0;
        for (int i = 0; i < logged; i++) if (kept[i] != last) b[nb++] = last = kept[i];
        CHECK(nb == na || nb == na - 1);
        for (at = 0; at < nb; at++) CHECK(a[at] == b[at]);
        at = N;
        /* and the new delay comes: at once where nothing changes, within a few readings a tick where there are quiet ones. With
           every reading a change there is no tick to leave out: the old delay stays for as long */
        if (pattern != 4) CHECK(reached > 0 && reached <= (from - to) * (pattern == 3 ? 12 : 4) + 4);
        else CHECK(!reached && s.held == from);
    }
    puts("ok");
    return 0;
}
'''


class CoopShrinkTests(unittest.TestCase):
    def test_a_shorter_delay_loses_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "shrink.c", Path(tmp) / ("shrink.exe" if os.name == "nt" else "shrink")
            source.write_text(HARNESS, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stdout + done.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
