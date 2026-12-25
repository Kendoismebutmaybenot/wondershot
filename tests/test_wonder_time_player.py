"""Game-free regression for Wonder's player timing: the REAL host/wonder_time_player.c against a fake Ctx and memory.

The fixture repeats the stock code around each hook (f_80b45c70's velocity, clamp, extra gravity and launch override; the
rigid deactivator's counter; the float and integer counts) and compares each frame-rate cap with 60 fps in game time.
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
import wonder_time_player as P  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

HOS = r'''#pragma once
#include <stddef.h>
#include <stdint.h>
typedef struct { uint64_t x[32]; uint8_t n, z, c, v; uint64_t vreg[32][2]; } Ctx;
uint32_t recomp_load32(Ctx *c, uint64_t p);
uint8_t recomp_load8(Ctx *c, uint64_t p);
void recomp_store32(Ctx *c, uint64_t p, uint32_t v);
'''

MAIN = r'''#include "hos.h"
#include "wonder_rewind.h"
#include "wonder_time.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void hos_wt_player_begin(Ctx *), hos_wt_player_gravity(Ctx *), hos_wt_player_velocity(Ctx *), hos_wt_player_count(Ctx *),
    hos_wt_player_step(Ctx *), hos_wt_player_sleep_count(Ctx *), hos_wt_player_sleep_test(Ctx *);

static uint8_t mem[0x1000];
static WonderTime T;
uint32_t recomp_load32(Ctx *c, uint64_t p) { (void)c; uint32_t v; memcpy(&v, mem + p, 4); return v; }
uint8_t recomp_load8(Ctx *c, uint64_t p) { (void)c; return mem[p]; }
void recomp_store32(Ctx *c, uint64_t p, uint32_t v) { (void)c; memcpy(mem + p, &v, 4); }
float hos_wonder_ratio(void) { return T.ratio; }
uint32_t hos_wonder_ticks(void) { return T.ticks; }
uint64_t hos_wonder_tick_total(void) { return T.total; }
void hos_rewind_host(void *at, size_t size) { (void)at; (void)size; }

static float f(uint64_t p) { float v; memcpy(&v, mem + p, 4); return v; }
static void sf(uint64_t p, float v) { memcpy(mem + p, &v, 4); }

#define OBJ 0x100
#define INFO 0x200
#define SP 0x300

/* argv: mode hooked fps... ; several rates switch every 7 updates */
static int rates[16], nrates;
static void advance(Ctx *c, int update) {
    /* The movers are on other threads than the update's start: some run before it (the serial then steps by 0 and 2). */
    static int late;
    const int skip = (update * 7 + update / 5) % 6 == 0;
    wonder_time_advance(&T, 60.0f / rates[(update / 7) % nrates]);
    if (late) hos_wt_player_begin(c);
    if (!skip) hos_wt_player_begin(c);
    late = skip;
}

/* The gravity the game picks from the current speed, in blocks per 60 Hz frame (read off the 60 fps in-game traces). */
static float phase(float v, int held) {
    if (v > 0.1f) return held ? 0.003984375f : 0.01125f;
    if (held) return v > 0.0625f ? 0.015625f : v > 0.0156f ? 0.01875f : v > -0.0156f ? 0.001875f : 0.02125f;
    return v > 0.0625f ? 0.015625f : v > 0.0156f ? 0.02125f : v > -0.0125f ? 0.015625f : 0.02125f;
}

/* modes: 0 jump written outside the mover (as the traces show), 1 walk off a ledge after running, 2 a launch inside the mover
   (byte +0x65), 3 the jump with the button let go. release: the game time it is let go at. */
static void jump(int hooked, int mode, double release) {
    Ctx c;
    memset(&c, 0, sizeof c);
    double t = 0, y = 0, apex = 0, floor = mode == 1 ? -6.0 : 0.0;
    float v = 0, low = 0;
    const float s = 1.0f / 60; /* seconds per 60 Hz frame; the game's speeds are in blocks per second */
    const int ground = 9;      /* updates on the ground first, the vertical speed zeroed by the collision */
    int next = 1;
    for (int u = 0; u < 40000; u++) {
        advance(&c, u);
        const float r = T.ratio, dt = r * s;
        const int air = u - ground;
        const float per_tick = phase(v * s, t < release - 1e-4);
        const float grav = -per_tick * 3600;
        sf(INFO + 0x18, 0), sf(INFO + 0x1c, grav), sf(INFO + 0x20, 0);
        sf(INFO + 0x24, 0), sf(INFO + 0x28, 1), sf(INFO + 0x2c, 0);
        sf(INFO + 0x44, dt);
        c.x[19] = OBJ, c.x[20] = INFO, c.x[31] = SP;
        if (air < 0) v = 0; /* the collision */
        if ((mode == 0 || mode == 3) && air == 0) {
            v = 0.223f * 60; /* written after the mover: this update only moves by it */
        } else {
            const int launch = mode == 2 && air == 0;
            mem[OBJ + 0x65] = launch;
            sf(SP, 0), sf(SP + 4, v + grav * dt), sf(SP + 8, 0);
            if (hooked) hos_wt_player_gravity(&c);
            if (launch) sf(SP + 4, 0.223f * 60);
            if (hooked) hos_wt_player_velocity(&c);
            v = f(SP + 4);
            if (v < -15.0f) v = -15.0f; /* the fall's limit, after the mover */
        }
        if (air < (mode == 1 ? -1 : 0)) continue; /* the ledge: the last ground update's movement is the fall's first */
        if (v < low) low = v;
        const double before = y, t0 = t;
        y += (double)v * s * r, t += r;
        while (next <= t + 1e-4) { /* the height at each 60 Hz tick */
            printf("y %d %.6f\n", next, before + (double)v * s * (next - t0));
            next++;
        }
        if (y > apex) apex = y;
        if (y <= floor && t > 1) {
            printf("apex %.6f\nair %.4f\nterminal %.9f\n", apex, t0 + (before - floor) / -(v * s), low / 60);
            return;
        }
    }
}

/* Counts: print the game time at which each window ends. */
static void windows(void) {
    Ctx c;
    memset(&c, 0, sizeof c);
    double t = 0;
    uint32_t hold = 0, count = 0, tests = 0, tests16 = 0;
    float grace = 0;
    int grace_done = 0, hold_done = 0;
    for (int u = 0; t < 600 - 1e-4; u++) {
        advance(&c, u);
        t += T.ratio;
        c.x[8] = hold + 1;
        hos_wt_player_count(&c);
        hold = (uint32_t)c.x[8];
        if (!hold_done && hold >= 30) printf("hold %.3f\n", t), hold_done = 1;

        float one = 1;
        memcpy(&c.vreg[1][0], &one, 4);
        hos_wt_player_step(&c);
        memcpy(&one, &c.vreg[1][0], 4);
        grace += one;
        if (!grace_done && grace > 5) printf("grace %.3f\n", t), grace_done = 1;

        const uint32_t masks[2] = {3, 15};
        for (int k = 0; k < 2; k++) {
            c.x[8] = count;
            c.x[9] = count + 1;
            hos_wt_player_sleep_count(&c);
            const uint32_t next = (uint32_t)c.x[9];
            c.x[8] = masks[k];
            c.z = (next & masks[k]) == 0;
            hos_wt_player_sleep_test(&c);
            if (c.z) *(k ? &tests16 : &tests) += 1;
            if (k) count = next & 0xff;
        }
    }
    printf("tests %u %u\n", tests, tests16);
}

int main(int argc, char **argv) {
    for (int i = 3; i < argc; i++) rates[nrates++] = atoi(argv[i]);
    const int mode = atoi(argv[1]), hooked = atoi(argv[2]);
    if (mode == 9) windows();
    else jump(hooked, mode == 4 ? 0 : mode, mode == 1 || mode == 2 ? 1e9 : atof(getenv("RELEASE")));
    return 0;
}
'''

CAPS = (90, 120, 144, 165, 240, 360, 1000)
MIXED = ((240, 90, 144), (120, 165, 1000, 360), (90, 144, 1000, 120), (90, 110, 130, 170, 200, 250, 95))
# through 60: an update of one frame cannot move a step's edge back, so the height can stay off by the part of a frame it was in
MIXED_60 = ((240, 60, 120), (90, 144, 1000, 60), (120, 165, 90, 360, 60))
# heights at whole ticks from the in-game traces: a standing jump, button held / let go on tick 5
HELD_60 = {1: 0.2230, 10: 2.0507, 32: 5.1600, 44: 5.4672, 58: 3.8560, 72: 0.3560}
SHORT_60 = {11: 2.0813, 20: 2.7488, 33: 1.0334}  # that run's launch is one tick before the held one's
HELD_240 = {1: 0.2215, 32: 5.1078, 44: 5.3679, 58: 3.7791, 72: 0.2791}
SHORT_240 = {10: 1.9404, 19: 2.7402, 32: 1.2167}


@unittest.skipUnless(CC, "no C compiler")
class WonderPlayerTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        # beside copies, so that "hos.h" is the fixture's
        for name in ("wonder_time_player.c", "wonder_time.h", "wonder_rewind.h"):
            shutil.copy(ROOT / "host" / name, d / name)
        (d / "hos.h").write_text(HOS)
        (d / "main.c").write_text(MAIN)
        cls.exe = d / ("t.exe" if os.name == "nt" else "t")
        libs = [] if os.name == "nt" else ["-lm"]
        subprocess.run([CC, "-O2", "-std=c11", "-Wall", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                        str(d / "main.c"), str(d / "wonder_time_player.c"), "-o", str(cls.exe), *libs], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_mode(self, mode, rates, hooked=1, release=None):
        release = release if release is not None else 4.5 if mode == 3 else 45.5
        out = subprocess.run([str(self.exe), str(mode), str(hooked), *map(str, rates)], check=True, capture_output=True,
                             text=True, env={**os.environ, "RELEASE": str(release)}).stdout
        res = {"y": {}}
        for line in out.splitlines():
            key, *vals = line.split()
            if key == "y":
                res["y"][int(vals[0])] = float(vals[1])
            else:
                res[key] = [float(v) for v in vals]
        return res

    def test_stock_matches_the_traces(self):
        for mode, heights in ((0, HELD_60), (3, SHORT_60)):  # let go: tick 6 at 60 fps
            got = self.run_mode(mode, (60,), hooked=0)["y"]
            for tick, height in heights.items():
                self.assertAlmostEqual(got[tick], height, delta=0.003, msg=(mode, tick))
        # HOS_WONDER_TIME=0 at 240
        for mode, release, heights in ((0, 46, HELD_240), (3, 5, SHORT_240)):
            got = self.run_mode(mode, (240,), hooked=0, release=release)["y"]
            for tick, height in heights.items():
                self.assertAlmostEqual(got[tick], height, delta=0.003, msg=(240, mode, tick))

    def test_60fps_is_the_stock_arithmetic(self):
        for mode in range(5):
            self.assertEqual(self.run_mode(mode, (60,)), self.run_mode(mode, (60,), hooked=0), mode)

    # held, fall after running on the ground, launch inside the mover, button let go, one gravity path
    def check(self, rates_list, within):
        for mode in range(5):
            # let go on a tick's edge: between two, the height is between theirs (test_letting_go_counts_from_its_update)
            base = 5.0 if mode == 3 else 46.0
            refs = [self.run_mode(mode, (60,), release=base + d) for d in ((-1, 0, 1) if mode in (0, 3, 4) else (0,))]
            for rates in rates_list:
                got = self.run_mode(mode, rates, release=base)
                ref = min(refs, key=lambda r: max(abs(got["y"][k] - r["y"][k]) for k in r["y"] if k in got["y"]))
                worst = max(abs(got["y"][k] - ref["y"][k]) for k in ref["y"] if k in got["y"])
                with self.subTest(mode=mode, fps=rates):
                    self.assertLess(worst, within)
                    self.assertAlmostEqual(got["apex"][0], ref["apex"][0], delta=within)
                    self.assertEqual(got["terminal"], [-0.25])

    # held, fall after running on the ground, launch inside the mover, button let go, one gravity path
    def test_every_rate_matches_60fps(self):
        self.check([(c,) for c in CAPS] + list(MIXED), 0.01)

    def test_letting_go_counts_from_its_update(self):
        at_60 = [self.run_mode(3, (60,), release=k)["apex"][0] for k in range(4, 10)]
        for fps in (240, 1000):
            tops = [self.run_mode(3, (fps,), release=4 + k / 4)["apex"][0] for k in range(17)]
            with self.subTest(fps=fps):
                # let go on the update right after a step it waits for the next one, as at 60 fps; else it counts at once
                self.assertGreaterEqual(len({round(t, 2) for t in tops}), 11, tops)
                for k, top in enumerate(tops):
                    self.assertTrue(at_60[k // 4] - 0.01 <= top <= at_60[k // 4 + 1] + 0.01, (k, top, at_60))

    def test_rate_changes_through_60fps(self):
        self.check(MIXED_60, 0.1)

    def test_windows(self):
        ref = self.run_mode(9, (60,))
        self.assertEqual(ref["hold"], [30.0])
        self.assertEqual(ref["grace"], [6.0])
        self.assertEqual(ref["tests"], [150.0, 37.0])
        for rates in [(c,) for c in CAPS] + list(MIXED):
            got = self.run_mode(9, rates)
            with self.subTest(fps=rates):
                self.assertAlmostEqual(got["hold"][0], 30, delta=2.0)
                self.assertAlmostEqual(got["grace"][0], 6, delta=2.0)
                self.assertAlmostEqual(got["tests"][0], 150, delta=1)
                self.assertAlmostEqual(got["tests"][1], 37, delta=1)

    def test_sites(self):
        self.assertEqual(len({pc for pc, _, _ in P.SITES}), len(P.SITES))


if __name__ == "__main__":
    unittest.main()
