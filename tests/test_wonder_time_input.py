"""Game-free regression for Wonder's input histories: the REAL host/wonder_time_input.c against a fake Ctx and memory.

The fixture repeats the stock code around the hooks: the 10-entry ring push of f_802928f0 / f_80292c60 and the reader of
f_80293440 (a press counts while the newer entries' time is under the window). Every frame-rate cap has to find a press for as
long as 60 fps does.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_time_input as I  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

HOS = r'''#pragma once
#include <stddef.h>
#include <stdint.h>
typedef struct { uint64_t x[32]; uint8_t n, z, c, v; uint64_t vreg[32][2]; } Ctx;
uint32_t recomp_load32(Ctx *c, uint64_t p);
uint64_t recomp_load64(Ctx *c, uint64_t p);
uint8_t recomp_load8(Ctx *c, uint64_t p);
void recomp_store32(Ctx *c, uint64_t p, uint32_t v);
'''

MAIN = r'''#include "hos.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void hos_wt_input_3e8(Ctx *), hos_wt_input_push(Ctx *), hos_wt_input_done_x8(Ctx *), hos_wt_input_done_x0(Ctx *);

static float ratio = 1;
float hos_wonder_ratio(void) { return ratio; }
static uint8_t mem[0x2000];
uint32_t recomp_load32(Ctx *c, uint64_t p) { (void)c; uint32_t v; memcpy(&v, mem + p, 4); return v; }
uint64_t recomp_load64(Ctx *c, uint64_t p) { (void)c; uint64_t v; memcpy(&v, mem + p, 8); return v; }
uint8_t recomp_load8(Ctx *c, uint64_t p) { (void)c; return mem[p]; }
void recomp_store32(Ctx *c, uint64_t p, uint32_t v) { (void)c; memcpy(mem + p, &v, 4); }

#define OBJ 0x100
#define RING (OBJ + 0x3e8)
#define BUF 0x1000
#define ARG 0x1800
static int32_t w(uint64_t p) { return (int32_t)recomp_load32(0, p); }
static void sw(uint64_t p, uint32_t v) { recomp_store32(0, p, v); }
static float f(uint64_t p) { float v; memcpy(&v, mem + p, 4); return v; }
static void sf(uint64_t p, float v) { memcpy(mem + p, &v, 4); }

/* the game's push; `inl` is f_802928f0's inline copy, else f_80292c60 */
static void push(Ctx *c, int inl, int pressed, float dur, int hooked) {
    int count = w(RING + 0x10), cap = w(RING + 8);
    if (inl) {
        float d = dur;
        memcpy(&c->vreg[8][0], &d, 4);
        c->x[19] = OBJ, c->x[0] = (uint64_t)pressed, c->x[9] = (uint32_t)count;
        if (hooked) hos_wt_input_3e8(c);
        count = (int)c->x[9];
    } else {
        mem[ARG] = (uint8_t)pressed, sf(ARG + 4, dur);
        c->x[0] = RING, c->x[1] = ARG, c->x[9] = (uint32_t)count;
        if (hooked) hos_wt_input_push(c);
        count = (int)c->x[9];
    }
    if (count >= cap) {
        if (count - 1 >= 0) count--, sw(RING + 0x10, (uint32_t)count);
        if (count >= cap) return;
    }
    int head = w(RING + 0xc);
    sw(RING + 0x10, (uint32_t)(count + 1));
    if (head < 1) head = cap;
    const int at = head - 1 - (head > cap ? cap : 0);
    sw(RING + 0xc, (uint32_t)(head - 1));
    sw(BUF + 8 * at, (uint32_t)pressed), sf(BUF + 8 * at + 4, dur);
    if (inl) c->x[8] = BUF + 8 * at;
    else c->x[0] = BUF + 8 * at;
    if (hooked) (inl ? hos_wt_input_done_x8 : hos_wt_input_done_x0)(c);
}

static int found(float window) {
    int count = w(RING + 0x10), k = w(RING + 0xc), cap = w(RING + 8);
    float age = 0;
    for (; count; count--, k++) {
        const int at = k - (cap <= k ? cap : 0);
        if (!(age < window)) return 0;
        if (mem[BUF + 8 * at] & 1) return 1;
        age += f(BUF + 8 * at + 4);
    }
    return 0;
}

static void reset(void) {
    memset(mem, 0, sizeof mem);
    const uint64_t buf = BUF;
    memcpy(mem + RING, &buf, 8);
    sw(RING + 8, 10);
}

/* argv: inline hooked fps... ; several rates switch every 7 updates.
   For each window and each update a press can fall on: whether it is seen in that update, and for how long it stays seen. */
int main(int argc, char **argv) {
    const int inl = atoi(argv[1]), hooked = atoi(argv[2]);
    int rates[16], n = 0;
    for (int i = 3; i < argc; i++) rates[n++] = atoi(argv[i]);
    const float windows[] = {2, 3, 4, 8, 10};
    Ctx c;
    memset(&c, 0, sizeof c);
    for (int k = 0; k < 5; k++) {
        double shortest = 1e9, longest = 0;
        int lost = 0, again = 0;
        for (int at = 40; at < 120; at++) {
            reset();
            double t = 0, pressed_at = -1, last = -1;
            int gone = 0;
            for (int u = 0; u < 3000 && (pressed_at < 0 || t < pressed_at + 20); u++) {
                const float r = 60.0f / rates[(u / 7) % n];
                t += r, ratio = r;
                push(&c, inl, u == at, r, hooked);
                if (u == at) pressed_at = t, lost += !found(windows[k]);
                if (pressed_at >= 0) {
                    if (found(windows[k])) again += gone, last = t - pressed_at;
                    else gone = 1;
                }
            }
            if (last < shortest) shortest = last;
            if (last > longest) longest = last;
        }
        printf("%d %.4f %.4f %d %d\n", (int)windows[k], shortest, longest, lost, again);
    }
    /* what one update leaves in the ring, for the bit-for-bit check */
    reset();
    for (int u = 0; u < 57; u++) {
        const float r = 60.0f / rates[(u / 7) % n];
        ratio = r, push(&c, inl, u % 13 == 5, r, hooked);
    }
    unsigned long long h = 1469598103934665603ULL;
    for (int i = 0; i < (int)sizeof mem; i++)
        if (i < ARG) h = (h ^ mem[i]) * 1099511628211ULL;
    printf("mem %llu\n", h);
    return 0;
}
'''

CAPS = (60, 90, 120, 144, 165, 240, 360, 1000)
MIXED = ((240, 60, 120), (1000, 144, 60), (120, 165, 360))


@unittest.skipUnless(CC, "no C compiler")
class WonderInputTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        shutil.copy(ROOT / "host" / "wonder_time_input.c", d / "wonder_time_input.c")
        shutil.copy(ROOT / "host" / "wonder_time.h", d / "wonder_time.h")
        (d / "hos.h").write_text(HOS)
        (d / "main.c").write_text(MAIN)
        cls.exe = d / ("t.exe" if os.name == "nt" else "t")
        subprocess.run([CC, "-O2", "-std=c11", "-Wall", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                        str(d / "main.c"), str(d / "wonder_time_input.c"), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_rates(self, inl, rates, hooked=1):
        out = subprocess.run([str(self.exe), str(inl), str(hooked), *map(str, rates)], check=True, capture_output=True,
                             text=True).stdout.split("\n")
        rows = {}
        for line in out:
            vals = line.split()
            if len(vals) == 5:
                rows[int(vals[0])] = (float(vals[1]), float(vals[2]), int(vals[3]), int(vals[4]))
            elif vals:
                rows["mem"] = vals[1]
        return rows

    def test_stock_loses_the_window_at_240(self):
        stock = self.run_rates(1, (240,), hooked=0)
        for window in (3, 4, 8, 10):
            self.assertLess(stock[window][1], 2.5)

    def test_window_lasts_the_same_time_at_every_rate(self):
        for inl in (0, 1):
            for rates in [(r,) for r in CAPS] + list(MIXED):
                got = self.run_rates(inl, rates)
                longest_update = 60.0 / min(rates)
                for window in (2, 3, 4, 8, 10):
                    shortest, longest, lost, again = got[window]
                    with self.subTest(inline=inl, fps=rates, window=window):
                        self.assertEqual((lost, again), (0, 0))  # seen in its own update, never back after it ran out
                        self.assertLess(longest, window + 1e-3)
                        # the last update inside the window; ten entries with a press in one of them hold nine frames
                        self.assertGreaterEqual(shortest, min(window, 9) - longest_update - 1e-3)

    def test_whole_frames_are_the_game_own(self):
        for inl in (0, 1):
            for fps in (60, 30, 20):
                self.assertEqual(self.run_rates(inl, (fps,)), self.run_rates(inl, (fps,), hooked=0))

    def test_sites(self):
        self.assertEqual(len({pc for pc, _, _ in I.SITES}), len(I.SITES))


if __name__ == "__main__":
    unittest.main()
