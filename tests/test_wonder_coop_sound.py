"""In an online session the game's sound is mixed by the ticks (host/nn_audio.c, tick_play): 800 samples each, put in a ring
the device's own clock takes from. The real functions: the pitch does not waver at 60 ticks a second, a slow game is played
slower with hardly a gap, and one that stands still fades out. No sound device, no game data."""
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
AUDIO = (ROOT / "host" / "nn_audio.c").read_text(encoding="utf-8")
COOP = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")


def between(source, first, last):
    at = source.index(first)
    return source[at:source.index(last, at)]


CODE = r'''
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define FRAME 240
#define RATE 48000
#define OUT_MAX_CH 6
'''

CHECK = r'''
static int64_t made;
static double at_ns, tick_at;
static int16_t out[FRAME * 2];
static void tick(uint32_t tick) {   /* a sine of 400 Hz */
    for (uint32_t n = @FRAMES@; n; n--)
        for (int f = 0; f < FRAME; f++, made++, tick_put++)
            for (int ch = 0; ch < 2; ch++) tick_ring[tick_put % TICK_RING][ch] = (int16_t)(12000 * sin(made * 400 * 2 * 3.14159265358979 / 48000));
}
/* seconds of sound with so many ticks in each: its 5 ms with nothing left, and how often the wave crossed zero upwards */
static void play(double seconds, double ticks, int *dry, int *waves) {
    static uint32_t n;
    static int16_t before;
    *dry = *waves = 0;
    const double end = at_ns + seconds;
    for (; at_ns < end; at_ns += 0.005) {
        while (ticks > 0 && tick_at <= at_ns) tick(n++), tick_at += 1 / ticks;
        if (!(ticks > 0)) tick_at = at_ns;
        tick_play(out, 2);
        *dry += tick_dry;
        for (int f = 0; f < FRAME; f++) {
            assert(out[2 * f] == out[2 * f + 1]);
            *waves += before < 0 && out[2 * f] >= 0;
            before = out[2 * f];
        }
    }
}
int main(void) {
    int dry, waves;
    uint64_t frames = 0;
    for (uint32_t tick = 0; tick < 60000; tick++) frames += @FRAMES@;
    assert(frames == 200000);   /* 1000 s of ticks: 1000 s of sound */
    tick_play(out, 2);          /* the device's channels are known from the first block on */
    play(1, 60, &dry, &waves);
    play(20, 60, &dry, &waves);
    assert(!dry && waves >= 7999 && waves <= 8001);   /* the pitch as it is */
    play(20, 59.7, &dry, &waves);
    assert(!dry && waves > 7900 && waves <= 8001);
    play(3, 40, &dry, &waves);
    play(20, 40, &dry, &waves);
    assert(dry < 40 && waves > 5000 && waves < 5700);   /* two thirds as fast, and as good as no gap */
    play(1, 0, &dry, &waves);
    for (int f = 0; f < FRAME; f++) assert(!out[2 * f]);   /* the game stands still: silence */
    play(3, 60, &dry, &waves);
    play(10, 60, &dry, &waves);
    assert(!dry && waves >= 3990 && waves <= 4010);
    for (int i = 0; i < 40; i++) tick(i);   /* many at once: not 700 ms late from then on */
    play(1, 60, &dry, &waves);
    assert(tick_put - tick_got < 4 * TICK_AIM);
    /* A bursty confirmation stream gives the mixer the correct 60 ticks/s overall, but
       the inputs arrive four to seven ticks at a time after a varying delay. This is an
       independent synthetic 400Hz signal, not a recording of the game. */
    tick_got = tick_put;
    tick_dry = 1; tick_aim = TICK_AIM; tick_level = TICK_AIM;
    tick_gap = tick_stable = 0; tick_last_put = tick_put;
    memset(&tick_stats, 0, sizeof tick_stats);
    const int gaps[] = {70, 110, 50, 95, 80, 105, 90, 120};
    int due = 0, next = 0;
    uint32_t number = 0;
    for (int ms = 0; ms < 60000; ms += 5) {
        if (ms >= due) {
            while ((int)(number * 1000ULL / 60) <= ms) tick(number++);
            due += gaps[next++ % (sizeof gaps / sizeof *gaps)];
        }
        tick_play(out, 2);
        if (ms == 5000) memset(&tick_stats, 0, sizeof tick_stats);
    }
    printf("burst: dry %.2f ms, rate error %.2f%%, target %.2f ms, dropped %.2f ms\n",
           tick_stats.dry / 48.0, 100.0 * tick_stats.rate_error / tick_stats.played, tick_aim / 48.0,
           tick_stats.dropped / 48.0);
    assert(tick_stats.dry < RATE / 5 && tick_stats.rate_error / tick_stats.played < .025);
    assert(tick_stats.dropped == 0 && tick_aim <= TICK_AIM_MAX);
    /* The adaptive reserve returns to normal after a clean link, rather than permanently
       introducing additional latency. A layout change clears fractional and prior samples. */
    play(170, 60, &dry, &waves);
    assert(tick_aim == TICK_AIM && !dry);
    tick_play(out, 1);
    assert(tick_aim == TICK_AIM && tick_dry && tick_part == 0);
    puts("ok");
    return 0;
}
'''


class Sound(unittest.TestCase):
    def test_the_ring_between_ticks_and_the_device(self):
        ring = between(AUDIO, "enum { TICK_RING", "/* One frame of the game's sound")
        frames = between(COOP, "(uint32_t)((tick + 1ULL)", "; n && settled")
        with tempfile.TemporaryDirectory() as folder:
            c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
            c.write_text(CODE + ring + CHECK.replace("@FRAMES@", frames), encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused", str(c), "-o", str(exe), "-lm"], check=True)
            done = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual((done.stdout.strip().splitlines()[-1:], done.returncode), (["ok"], 0), done.stdout + done.stderr)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
