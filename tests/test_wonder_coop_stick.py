#!/usr/bin/env python3
"""Online Campaign's steady stick (host/wonder_coop_sync.c wc_steady), without the game.

What goes into the stream is what was read, or a value held from before that no threshold of the game tells apart from it:
checked against the thresholds worked out here a second time, in floating point, over dense and random sweeps. Then two PCs
that share the real sync code over a delayed network, their players' sticks trembling: the ticks run again, with and without.
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]

TEST = r'''
#include "host/wonder_coop_sync.c"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (%d %d -> %d %d)\n", __LINE__, #x, x_in, y_in, x_out, y_out); exit(1); } } while (0)
static int x_in, y_in, x_out, y_out;
static uint32_t rng = 2463534242u;
static uint32_t draw(void) { rng ^= rng << 13, rng ^= rng >> 17, rng ^= rng << 5; return rng; }
static const double PI = 3.14159265358979323846;

/* the game's classes, the plain way: its eight ways, the angle rounded to 15 degrees, the length's bands, x and y */
typedef struct { int centre, way, round, band, past; } Class;
static Class game(int ix, int iy) {
    double x = ix / 32767.0, y = iy / 32767.0;
    const double len = sqrt(x * x + y * y);
    if (len > 1) x /= len, y /= len;
    const double capped = len > 1 ? 1 : len;
    Class c = {0};
    if (capped < 0.25) { c.centre = 1; return c; }
    double turn = atan2(iy, ix) * 180 / PI;
    if (turn < 0) turn += 360;
    c.way = (int)floor((turn + 22.5) / 45) % 8;
    c.round = (int)floor((turn + 7.5) / 15) % 24;
    c.band = (capped >= 0.3) + (capped >= 0.45) + (capped >= 0.5) + (capped >= 0.9);
    c.past = (fabs(x) > 0.65) | (fabs(x) > 0.7) << 1 | (fabs(y) > 0.65) << 2 | (y < -0.7) << 3 | (y <= -0.3) << 4;
    return c;
}
static int alike(Class a, Class b) { return a.centre == b.centre && a.way == b.way && a.round == b.round && a.band == b.band && a.past == b.past; }

static WcSticks stick;
static long readings;
/* one reading, for both sticks: the left one comes out with the game's class of what went in, on this very reading; the right
   one untouched */
static void one(int x, int y) {
    WcInput in = {0x5, {(int16_t)x, (int16_t)y, (int16_t)x, (int16_t)y}};
    wc_steady(&stick, &in);
    x_in = x, y_in = y, readings++;
    x_out = in.stick[2], y_out = in.stick[3];
    CHECK(x_out == x && y_out == y && in.buttons == 0x5);
    x_out = in.stick[0], y_out = in.stick[1];
    if (game(x, y).centre) { CHECK(!x_out && !y_out); return; }
    CHECK(fabs((double)x_out - x) <= 0.08 * 32767 && fabs((double)y_out - y) <= 0.08 * 32767);
    CHECK(alike(game(x_out, y_out), game(x, y)));
}
static int clip(double v) { return v > 32767 ? 32767 : v < -32768 ? -32768 : (int)lround(v); }
static void polar(double turn, double len) { one(clip(cos(turn * PI / 180) * len * 32767), clip(sin(turn * PI / 180) * len * 32767)); }

static void sweeps(void) {
    for (int y = -32768; y <= 32767; y += 89)            /* every class after its neighbour, small steps: the held value is tried */
        for (int x = -32768; x <= 32767; x += 89) one(x, y);
    static const int ends[] = {-32768, -32767, -32766, -1, 0, 1, 32766, 32767};
    for (int i = 0; i < 8; i++) for (int k = 0; k < 8; k++) one(ends[i], ends[k]);
    static const double lens[] = {0.25, 0.3, 0.45, 0.5, 0.65, 0.7, 0.9, 1.0};
    for (int s = 0; s < 24; s++)                          /* both sides of every edge of the length and of the angle */
        for (int l = 0; l < 8; l++)
            for (int a = -40; a <= 40; a++)
                for (int b = -12; b <= 12; b++) polar(7.5 + s * 15 + a * 0.01, lens[l] + b * 0.0001);
    static const double axes[] = {0.65, 0.7, -0.65, -0.7, 0.3, -0.3};
    for (int i = 0; i < 6; i++)
        for (int d = -40; d <= 40; d++)
            for (int o = -32767; o <= 32767; o += 331) one(clip(axes[i] * 32767) + d, o), one(o, clip(axes[i] * 32767) + d);
    for (int i = 0; i < 3000000; i++) one((int)(draw() % 65536) - 32768, (int)(draw() % 65536) - 32768);
    int x = 0, y = 0;                                     /* a stick wandering */
    for (int i = 0; i < 3000000; i++) {
        x = clip(x + (int)(draw() % 1201) - 600), y = clip(y + (int)(draw() % 1201) - 600);
        one(x, y);
    }
}

/* no delay: a push, a threshold crossed by one unit, a release, each on its own reading */
static void at_once(void) {
    WcSticks s = {0};
    static const int steps[][2] = {{0, 0}, {32767, 0}, {0, 0}, {16383, 0}, {16384, 0}, {16383, 0}, {0, -9830}, {0, -9831}, {20000, 20000}};
    for (unsigned i = 0; i < sizeof steps / sizeof *steps; i++) {
        WcInput in = {0, {(int16_t)steps[i][0], (int16_t)steps[i][1], 0, 0}};
        wc_steady(&s, &in);
        x_in = steps[i][0], y_in = steps[i][1], x_out = in.stick[0], y_out = in.stick[1];
        CHECK(x_out == x_in && y_out == y_in);
    }
}

/* 2% of noise round a point well inside its class: one value */
static void quiet(void) {
    static const double points[][2] = {{0, 0.03}, {0, 0.2}, {33.75, 1.0}, {33.75, 0.6}, {11.25, 0.55}, {213.75, 0.62}, {0, 1.0}, {90, 0.55}, {45, 0.55}, {180, 1.0}};
    for (unsigned p = 0; p < sizeof points / sizeof *points; p++) {
        WcSticks s = {0};
        int first_x = 0, first_y = 0;
        for (int i = 0; i < 100000; i++) {
            const double a = points[p][0] * PI / 180, r = points[p][1] * 32767;
            WcInput in = {0, {(int16_t)clip(cos(a) * r + (int)(draw() % 1311) - 655), (int16_t)clip(sin(a) * r + (int)(draw() % 1311) - 655), 0, 0}};
            wc_steady(&s, &in);
            if (!i) first_x = in.stick[0], first_y = in.stick[1];
            x_in = first_x, y_in = first_y, x_out = in.stick[0], y_out = in.stick[1];
            CHECK(x_out == first_x && y_out == first_y);
        }
        x_in = x_out = (int)p, y_in = y_out = 0;
        CHECK(s.taken <= 1 && !s.edges);
    }
}

/* Two PCs, steps of 1/60 s, what one sends is at the other three steps on; four readings by the poll thread and one for the
   tick each step, every one with its own noise of 2% */
enum { STEPS = 3600, NET = 512, AWAY = 3 };
static WcSync pc[2];
static struct { int to, from; unsigned size, at; uint8_t data[WC_PACKET_MAX]; } net[NET];
static void post(int from, unsigned now, int early) {
    for (int i = 0; i < NET; i++)
        if (!net[i].size) {
            net[i].size = early ? wc_write_early(&pc[from], !from, net[i].data, sizeof net[i].data) : wc_write(&pc[from], !from, net[i].data, sizeof net[i].data);
            net[i].from = from, net[i].to = !from, net[i].at = now + AWAY;
            return;
        }
}
static int play(double turn, double len, int noise, int steady, unsigned *gobacks, unsigned *edges) {
    static uint32_t ran_sum[2][STEPS + 16];
    WcSticks s[2] = {0};
    int again = 0;
    memset(net, 0, sizeof net), *gobacks = *edges = 0;
    for (int i = 0; i < 2; i++) wc_start(&pc[i], 7, i, 3, 0, 0), pc[i].guesses = WC_GUESSES, pc[i].early = 1;
    for (unsigned now = 0; now < STEPS; now++) {
        for (int i = 0; i < NET; i++)
            if (net[i].size && net[i].at <= now) wc_read(&pc[net[i].to], net[i].from, net[i].data, net[i].size), net[i].size = 0;
        for (int i = 0; i < 2; i++) {
            WcFrame f;
            for (int r = 0; r < 5; r++) {
                const double a = turn * PI / 180, far = len * 32767;
                const int shake = 2 * noise + 1;
                WcInput in = {0, {(int16_t)clip(cos(a) * far + (int)(draw() % (unsigned)shake) - noise), (int16_t)clip(sin(a) * far + (int)(draw() % (unsigned)shake) - noise), 0, 0}};
                if (in.stick[0] == -32768) in.stick[0] = -32767;
                if (steady) wc_steady(&s[i], &in);
                if (r == 4) wc_input(&pc[i], &in);
                else if (wc_poll(&pc[i], &in)) post(i, now, 1);
            }
            const uint32_t wrong = wc_wrong(&pc[i]);
            if (wrong != WC_NEVER) {
                ++*gobacks;
                while (wc_again(&pc[i], &f)) again++, ran_sum[i][pc[i].at - 1] = (uint16_t)f.in[0].stick[0] * 31u + (uint16_t)f.in[1].stick[0];
            }
            if (wc_tick(&pc[i], &f) == WC_OK) ran_sum[i][pc[i].next - 1] = (uint16_t)f.in[0].stick[0] * 31u + (uint16_t)f.in[1].stick[0];
            post(i, now, 0);
        }
    }
    for (uint32_t t = 0; t < pc[0].sure && t < pc[1].sure; t++)
        if (ran_sum[0][t] != ran_sum[1][t]) { printf("tick %u differs\n", t); exit(1); }
    if (pc[0].next < STEPS - 60 || pc[0].sure < STEPS - 60) { printf("stuck at %u %u\n", pc[0].next, pc[0].sure); exit(1); }
    *edges = s[0].edges + s[1].edges;
    return again;
}

int main(void) {
    sweeps();
    at_once();
    quiet();
    printf("%ld readings checked; differing left stick readings: %u held, %u taken\n", readings, stick.kept, stick.taken);
    enum { TWO = 655, ONE = 328 };   /* noise: 2% and 1% of full */
    static const struct { const char *what; double turn, len; int noise, still; } held[] = {
        {"at rest, 2%", 0, 0, TWO, 1},
        {"full along an axis, 2%", 0, 1.0, TWO, 1},
        {"half (0.55) along an axis, 2%", 90, 0.55, TWO, 1},
        {"full on a diagonal, 2% (x on its 0.7)", 45, 1.0, TWO, 0},
        {"half (0.55) on a diagonal, 2%", 45, 0.55, TWO, 1},
        {"exactly 0.5, along an axis, 2%", 0, 0.5, TWO, 0},
        {"full, 2 degrees off the axis, 1%", 2, 1.0, ONE, 1},
        {"full, 3 degrees off the axis, 1%", 93, 1.0, ONE, 1},
        {"full, 4 degrees off the axis, 1%", 184, 1.0, ONE, 1},
        {"full, 3 degrees off a diagonal, 1%", 48, 1.0, ONE, 1},
    };
    printf("ticks run again (go backs), two PCs, %d ticks each:\n", STEPS);
    for (unsigned k = 0; k < sizeof held / sizeof *held; k++) {
        unsigned off_backs, on_backs, edges, none;
        const int off = play(held[k].turn, held[k].len, held[k].noise, 0, &off_backs, &none);
        const int on = play(held[k].turn, held[k].len, held[k].noise, 1, &on_backs, &edges);
        printf("  %-40s off %5d (%4u)   on %5d (%4u), %u readings taken for an edge\n", held[k].what, off, off_backs, on, on_backs, edges);
        if (held[k].still ? on > 20 : on > off) { printf("too many\n"); return 1; }
        if (off < STEPS) { printf("the trembling stick was no trouble\n"); return 1; }
    }
    puts("ok");
    return 0;
}
'''


class CoopStickTests(unittest.TestCase):
    def test_the_stick_is_steady_and_reads_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "stick.c", Path(tmp) / ("stick.exe" if os.name == "nt" else "stick")
            source.write_text(TEST, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT), str(source), "-o", str(program),
                            *([] if os.name == "nt" else ["-lm"])], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=180)
            print(result.stdout, end="")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
