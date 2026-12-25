"""Game-free test of host/wonder_time_actors.c (nx2/wonder_time_actors.py).

Each scenario models the guest instructions around a hook, runs the real handler where the lift splices it, and compares the
result in real time with 60 fps at 30..1000 fps and with a rate that changes mid-run. At 60 fps every handler must leave the
registers and memory alone.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_time_actors as A  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")
if not CC and Path("C:/Games/wondershot/tools/llvm-mingw/bin/clang.exe").exists():
    CC = "C:/Games/wondershot/tools/llvm-mingw/bin/clang.exe"

HOS = r'''#pragma once
#include <stdint.h>
#include <string.h>
typedef struct { uint64_t x[32], vreg[32][2]; uint8_t n, z, c, v; } Ctx;
static uint8_t mem[0x8000];
static uint64_t recomp_load8(Ctx *c, uint64_t p);
/* two guest globals live outside the small arena */
static uint8_t *at(uint64_t p) {
    if (p == 0x83B30200ULL) return mem + 0x7000;
    return mem + p;
}
static uint64_t recomp_load8(Ctx *c, uint64_t p) { (void)c; return *at(p); }
static uint64_t recomp_load32(Ctx *c, uint64_t p) { (void)c; uint32_t v; memcpy(&v, at(p), 4); return v; }
static uint64_t recomp_load64(Ctx *c, uint64_t p) { (void)c; uint64_t v; memcpy(&v, at(p), 8); return v; }
static void recomp_store32(Ctx *c, uint64_t p, uint64_t v) { (void)c; uint32_t w = (uint32_t)v; memcpy(at(p), &w, 4); }
static void recomp_store8(Ctx *c, uint64_t p, uint64_t v) { (void)c; *at(p) = (uint8_t)v; }
#define recomp_store32_sp recomp_store32
float hos_wonder_ratio(void);
uint32_t hos_wonder_ticks(void);
float hos_wonder_phase(void);
'''

MAIN = r'''
#include "wonder_time_actors.c"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static WonderTime now;
float hos_wonder_ratio(void) { return now.ratio; }
uint32_t hos_wonder_ticks(void) { return now.ticks; }
float hos_wonder_phase(void) { return (float)now.phase; }

static const int FPS[] = {30, 60, 90, 120, 144, 165, 240, 360, 1000, 0 /* changing */};
#define NFPS ((int)(sizeof FPS / sizeof *FPS))
static int cur_fps, frame_no;
static double elapsed;   /* seconds of game time */

static void start(int fps) {
    memset(&now, 0, sizeof now);
    memset(mem, 0, sizeof mem);
    cur_fps = fps, frame_no = 0, elapsed = 0;
}
static void frame(void) {
    static const int mix[] = {60, 240, 30, 144, 1000, 90, 60, 165};
    const int fps = cur_fps ? cur_fps : mix[(frame_no / 7) % 8];
    wonder_time_advance(&now, 60.0f / (float)fps);
    elapsed += 1.0 / fps;
    frame_no++;
}
static void setf(Ctx *c, int n, float v) { uint32_t b; memcpy(&b, &v, 4); c->vreg[n][0] = b; }
static float getf(Ctx *c, int n) { float v; uint32_t b = (uint32_t)c->vreg[n][0]; memcpy(&v, &b, 4); return v; }
static float memf(uint64_t p) { float v; memcpy(&v, mem + p, 4); return v; }
static void memsf(uint64_t p, float v) { memcpy(mem + p, &v, 4); }
static void near(const char *what, double got, double want, double tol) {
    if (fabs(got - want) > tol) {
        fprintf(stderr, "%s at %d fps: %.4f, want %.4f\n", what, cur_fps, got, want);
        exit(1);
    }
}

/* a +1.0 timer compared with a delay (P3, N6) */
static double delay_time(int fps) {
    start(fps);
    float t = 0;
    for (;;) {
        frame();
        Ctx c = {0};
        setf(&c, 1, 1.0f);
        hos_wt_actor_rate(&c, 1);
        t += getf(&c, 1);
        if (t > 40) return elapsed;
    }
}
/* K: fadd then the handler; 1.0 stays the clamp */
static double timer_time(int fps) {
    start(fps);
    for (;;) {
        frame();
        Ctx c = {0};
        c.x[19] = 0x100;
        setf(&c, 0, memf(0x120) + 1.0f);
        setf(&c, 1, 1.0f);
        hos_wt_actor_timer(&c, 19);
        assert(getf(&c, 1) == 1.0f);
        memsf(0x120, getf(&c, 0));
        if (memf(0x120) >= 49) return elapsed;
    }
}
/* N1 ramp, N4 approach: a constant per frame toward a target */
static double ramp_time(int fps, float step) {
    start(fps);
    float v = 0;
    for (;;) {
        frame();
        Ctx c = {0};
        setf(&c, 2, step);
        hos_wt_actor_rate(&c, 2);
        v += getf(&c, 2);
        if (v >= 1.0f - 1e-4f) return elapsed;
    }
}
/* a rate added once an update (N1's ramp) */
static double turned(int fps) {
    start(fps);
    double angle = 0;
    while (elapsed < 3.0 - 1e-9) {
        frame();
        Ctx c = {0};
        setf(&c, 2, 0.05f);
        hos_wt_actor_rate(&c, 2);
        angle += getf(&c, 2);
    }
    return angle / elapsed;
}
/* N1 hold: count = max(count - 1, 0) */
static double hold_time(int fps) {
    start(fps);
    int32_t count = 30;
    for (;;) {
        frame();
        Ctx c = {0};
        c.x[9] = (uint32_t)(count - 1);
        c.x[8] = count > 0 ? (uint32_t)(count - 1) : 0;
        hos_wt_actor_hold(&c);
        count = (int32_t)c.x[8];
        assert(count >= 0);
        if (!count) return elapsed;
    }
}
/* N2, N7: add #1, then compared with a limit */
static double count_time(int fps, int limit) {
    start(fps);
    uint32_t count = 0;
    for (;;) {
        frame();
        Ctx c = {0};
        c.x[8] = count + 1;
        hos_wt_actor_count(&c, 8);
        count = (uint32_t)c.x[8];
        if ((int)count > limit) return elapsed;
    }
}
/* N8: latch when the old count is >= 6 */
static double latch_time(int fps) {
    start(fps);
    uint32_t count = 0;
    for (;;) {
        frame();
        Ctx c = {0};
        c.x[8] = count;
        c.x[9] = count + 1;
        hos_wt_actor_latch(&c);
        count = (uint32_t)c.x[9];
        if ((int32_t)c.x[8] >= 6) return elapsed;
    }
}
/* N9: 300 frames, then a check every frame (it fails, count = 1) */
static int polls(int fps, double seconds, double *first) {
    start(fps);
    int32_t count = 300;
    int n = 0;
    while (elapsed < seconds - 1e-9) {
        frame();
        Ctx c = {0};
        const uint32_t a = (uint32_t)count, r = a - 1;
        c.x[8] = r;
        c.z = r == 0, c.n = r >> 31, c.v = ((a ^ 1) & (a ^ r)) >> 31;
        hos_wt_actor_poll(&c);
        if (c.n != c.v) continue;
        count = (int32_t)c.x[8];
        if (!c.z) continue;
        if (!n++) *first = elapsed;
        count = 1;
    }
    return n;
}
/* N5: the whole counter half of BlinkModel */
static int blinks(int fps, double seconds, int visible, int hidden) {
    start(fps);
    const uint64_t node = 0x200;
    int on = 1, toggles = 0;
    while (elapsed < seconds - 1e-9) {
        frame();
        Ctx c = {0};
        c.x[19] = node;
        const int32_t period = on ? visible : hidden;
        const int32_t count = (int32_t)recomp_load32(&c, node + 0x2c) + 1;
        recomp_store32(&c, node + 0x2c, (uint32_t)count);
        c.x[9] = (uint32_t)period;
        c.x[10] = (uint32_t)(count / period);
        c.x[8] = (uint32_t)(count - count / period * period);
        hos_wt_actor_blink(&c);
        if ((uint32_t)c.x[8]) continue;
        recomp_store32(&c, node + 0x2c, 0);
        hos_wt_actor_blink_carry(&c);
        on = !on, toggles++;
    }
    return toggles;
}
/* B3: each counter adds w8 while the condition holds */
static double slept(int fps, float scale) {
    start(fps);
    uint32_t total = 0;
    while (elapsed < 4.0 - 1e-9) {
        frame();
        const float step = hos_wonder_ratio() * scale;
        Ctx c = {0};
        setf(&c, 0, step);
        c.x[8] = (uint32_t)(int)floorf(step + 0.5f);
        hos_wt_actor_sleep_frames(&c);
        total += (uint32_t)c.x[8];
    }
    return total / elapsed;
}
/* B6: position + velocity * (1 / updates per second) */
static void per_second(void) {
    for (int i = 0; i < NFPS; i++) {
        start(FPS[i]);
        for (int k = 0; k < 200; k++) {
            frame();
            const float step = hos_wonder_ratio();
            Ctx c = {0};
            setf(&c, 0, step);
            c.x[8] = (int)step ? (uint32_t)(60 / (int)step) : 0;   /* sdiv: x / 0 = 0 */
            hos_wt_actor_per_second(&c);
            assert((int32_t)c.x[8] > 0);
            near("updates per second", (double)c.x[8], 60.0 / step, 0.51);
        }
    }
}
/* SF: offset + (floor(clock - start) % period), then the fraction */
static void sync_frame(void) {
    for (int i = 0; i < NFPS; i++) {
        start(FPS[i]);
        const uint64_t clock = 0x300, table = 0x400;
        double frames = 100;
        const uint32_t began = 100, period = 90;
        uint64_t p = table;
        memcpy(mem + 0x7000, &p, 8);
        p = clock;
        memcpy(mem + table + 0x48, &p, 8);
        memcpy(mem + clock + 0x38, &began, 4);
        for (int k = 0; k < 900; k++) {
            frame();
            frames += hos_wonder_ratio();
            memcpy(mem + clock + 0x30, &frames, 8);
            Ctx c = {0};
            setf(&c, 0, (float)((uint32_t)(frames - began) % period));
            hos_wt_actor_sync_frame(&c);
            const double want = fmod(frames - began, period);
            if (hos_wonder_ratio() != 1) near("sync frame", getf(&c, 0), want, 1e-3);
            else near("sync frame whole", getf(&c, 0), floor(want), 0);
        }
    }
}
/* B4: the ring of Hebimushi, modelled on 81533d50 and 81534520. The head runs on a curve at 0.15 units a 60 Hz frame; a segment
   k entries back has to be where the head was k frames of game time ago, whatever the frame rate. */
enum { ACTOR = 0x1000, STACK = 0x6000, CONFIG = 0x6800, RING_N = 810, SEGMENTS = 7 };
static const int LAGS[SEGMENTS] = {1, 2, 5, 9, 17, 40, 120};
typedef struct { double p[3]; } Point;
static double teleport_at, stop_at;

static Point path(double t) {
    if (t > stop_at) t = stop_at;
    Point v = {{4 * cos(t * 0.0375), 4 * sin(t * 0.0375), 0.5 * sin(t * 0.02)}};
    if (t >= teleport_at) v.p[0] += 50;
    return v;
}
static double apart(Point a, Point b) {
    return sqrt(pow(a.p[0] - b.p[0], 2) + pow(a.p[1] - b.p[1], 2) + pow(a.p[2] - b.p[2], 2));
}
static Point point_at(uint64_t at_) {
    Point v = {{memf(at_), memf(at_ + 4), memf(at_ + 8)}};
    return v;
}
static uint32_t mem32(uint64_t at_) { uint32_t v; memcpy(&v, mem + at_, 4); return v; }
static void mem32s(uint64_t at_, uint32_t v) { memcpy(mem + at_, &v, 4); }
static uint64_t slot(uint32_t i) { return ACTOR + 0x20 + 12 * (uint64_t)(i % RING_N); }
static void put_head(Point v) { for (int i = 0; i < 3; i++) memsf(ACTOR + 0x36c8 + 4 * i, (float)v.p[i]); }

static void body_start(int fps) {
    start(fps);
    const uint64_t config = CONFIG;
    memcpy(mem + ACTOR + 0x37c0, &config, 8);
    memsf(CONFIG, 0.25f);
    mem[ACTOR + 0x36d4] = 1;
    for (int k = 0; k < RING_N; k++)
        for (int i = 0; i < 3; i++) memsf(slot(k) + 4 * i, (float)path(0).p[i]);
    put_head(path(0));
}
/* one update of the actor; 0 = the game's "head has not moved" return */
static int body_update(double t) {
    const float step = hos_wonder_ratio();
    Ctx c = {0};
    c.x[20] = ACTOR;
    c.x[1] = (uint32_t)(int)step;
    hos_wt_actor_body_frames(&c);
    assert((uint32_t)c.x[1] == hos_wonder_ticks());
    put_head(path(t));
    const uint32_t newest = mem32(ACTOR + 0x3730);
    if (!memcmp(mem + slot(newest), mem + ACTOR + 0x36c8, 12)) return 0;
    c.x[9] = mem[ACTOR + 0x36e5];
    c.x[10] = newest;
    hos_wt_actor_body_ring(&c);
    const int two = mem[ACTOR + 0x3734];
    uint32_t to = (uint32_t)c.x[10];
    if ((uint32_t)c.x[9] == 1) {
        to += two ? 2 : 1;
        mem32s(ACTOR + 0x3730, to);
    } else mem[ACTOR + 0x36e5] = 1;
    memcpy(mem + slot(to), mem + ACTOR + 0x36c8, 12);
    memsf(ACTOR + 0x2618 + 4 * (to % RING_N), memf(CONFIG));
    mem[ACTOR + 0x32c0 + to % RING_N] = mem[ACTOR + 0x36d4];
    if (to >= 2 && two)
        for (int i = 0; i < 3; i++) memsf(slot(to - 1) + 4 * i, (memf(slot(to) + 4 * i) + memf(slot(to - 2) + 4 * i)) * 0.5f);
    mem[ACTOR + 0x3734] = (int)step == 2;
    return 1;
}
/* 81534520: the entry `lag` behind the newest, as the offset from the head */
static Point segment(int lag) {
    const uint32_t newest = mem32(ACTOR + 0x3730);
    const int32_t entry = (int32_t)newest - lag;
    const uint64_t from = slot(entry < 0 ? 0 : (uint32_t)entry);
    for (int i = 0; i < 3; i++) memsf(STACK + 0x50 + 4 * i, memf(from + 4 * i) - memf(ACTOR + 0x36c8 + 4 * i));
    memsf(STACK + 0x68, memf(ACTOR + 0x2618 + 4 * ((entry < 0 ? 0 : entry) % RING_N)));
    Ctx c = {0};
    c.x[19] = ACTOR, c.x[24] = (uint32_t)entry, c.x[31] = STACK;
    if (entry >= 0) hos_wt_actor_body_read(&c);
    assert(memf(STACK + 0x68) == 0.25f);
    Point v = {{0}};
    for (int i = 0; i < 3; i++) v.p[i] = (double)memf(STACK + 0x50 + 4 * i) + memf(ACTOR + 0x36c8 + 4 * i);
    return v;
}
/* 81534f30: a fractional lag, between entry trunc(lag) and the one before it */
static Point segment_at(float lag) {
    Ctx c = {0};
    c.x[0] = ACTOR;
    setf(&c, 0, lag);
    hos_wt_actor_body_lag(&c);
    const float l = getf(&c, 0);
    const uint32_t i = mem32(ACTOR + 0x3730) - (uint32_t)(int)l;
    const Point a = point_at(slot(i)), b = point_at(slot(i - 1));
    Point v;
    for (int k = 0; k < 3; k++) v.p[k] = a.p[k] + (l - (int)l) * (b.p[k] - a.p[k]);
    return v;
}
/* `scale`: a time scale (slow motion); `slack`: extra error allowed, for a run that drops to exactly 60 fps between other rates */
static void body(int fps, float scale, double slack) {
    body_start(fps);
    teleport_at = stop_at = 1e18;
    double t = 0;
    Point before[SEGMENTS];
    int seen = 0;
    while (t < 420) {
        frame_no++;
        const int rate = cur_fps ? cur_fps : (int[]){240, 30, 144, 1000, 90, 165, 120, 45}[(frame_no / 7) % 8];
        const float ratio = slack > 0 && (frame_no / 31) % 3 == 0 ? 1.0f : 60.0f / (float)rate * scale;
        wonder_time_advance(&now, ratio);
        t += now.ratio;
        const int ran = body_update(t);
        assert(ran);
        if (t < 180) continue;
        const double tol = 0.01 + slack;
        for (int k = 0; k < SEGMENTS; k++) {
            const Point v = segment(LAGS[k]);
            near("segment", apart(v, path(t - LAGS[k])), 0, tol);
            /* above 60 fps every segment moves on every update */
            if (seen && now.ratio < 0.999f && slack == 0) assert(apart(v, before[k]) > 0.15 * now.ratio * 0.5);
            before[k] = v;
        }
        near("segment between entries", apart(segment_at(7.4f), path(t - 7.4)), 0, tol);
        seen = 1;
    }
}
/* the head stops: the body comes to rest where the 60 fps one does, to a frame. A warp: no segment is ever shown between the
   two places. */
static void body_cuts(int fps) {
    for (int warp = 0; warp < 2; warp++) {
        body_start(fps);
        teleport_at = warp ? 200.3 : 1e18;
        stop_at = warp ? 1e18 : 200.3;
        double t = 0;
        Point shown[SEGMENTS] = {{{0}}}, last[SEGMENTS] = {{{0}}};
        int still = 0;
        while (t < 300) {
            frame();
            t += now.ratio;
            if (body_update(t)) {
                for (int k = 0; k < SEGMENTS; k++) shown[k] = segment(LAGS[k]);
            } else still++;
            if (t < 150) continue;
            for (int k = 0; k < SEGMENTS; k++) {
                if (warp) {
                    Point back = shown[k];
                    back.p[0] -= back.p[0] > 25 ? 50 : 0;
                    near("warp: on the path", sqrt(back.p[0] * back.p[0] + back.p[1] * back.p[1]), 4, 0.02);
                }
                if (!warp && still > 2) assert(apart(shown[k], last[k]) < 1e-6);
                last[k] = shown[k];
            }
        }
        if (!warp) {
            assert(still > 2);
            for (int k = 0; k < SEGMENTS; k++) near("rest", apart(shown[k], path(ceil(stop_at) - LAGS[k])), 0, 0.16);
        }
    }
}

/* 60 fps (and a whole-frame tick) is the game's own arithmetic */
static void whole_frames(void) {
    start(60);
    frame();
    assert(hos_wonder_ratio() == 1 && hos_wonder_ticks() == 1);
    srand(1);
    for (size_t i = 0; i < sizeof mem; i++) mem[i] = (uint8_t)rand();
    static uint8_t before[sizeof mem];
    Ctx c;
    for (int k = 0; k < 2000; k++) {
        for (size_t i = 0; i < sizeof c; i++) ((uint8_t *)&c)[i] = (uint8_t)rand();
        c.x[19] = 0x100, c.x[20] = ACTOR, c.x[0] = ACTOR;
        const Ctx was = c;
        memcpy(before, mem, sizeof mem);
        hos_wt_actor_rate(&c, 1);
        hos_wt_actor_timer(&c, 19);
        hos_wt_actor_poll(&c);
        hos_wt_actor_hold(&c);
        hos_wt_actor_count(&c, 8);
        hos_wt_actor_latch(&c);
        hos_wt_actor_blink(&c);
        hos_wt_actor_blink_carry(&c);
        hos_wt_actor_sleep_frames(&c);
        setf(&c, 0, 1.0f);
        hos_wt_actor_per_second(&c);
        c.vreg[0][0] = was.vreg[0][0];
        hos_wt_actor_sync_frame(&c);
        hos_wt_actor_body_frames(&c);
        hos_wt_actor_body_ring(&c);
        hos_wt_actor_body_read(&c);
        hos_wt_actor_body_lag(&c);
        assert(!memcmp(&c, &was, sizeof c));
        assert(!memcmp(before, mem, sizeof mem));
    }
}

int main(void) {
    whole_frames();
    const double d = delay_time(60), t = timer_time(60), up = ramp_time(60, 0.15f), slow = ramp_time(60, 0.1f),
                 h = hold_time(60), n2 = count_time(60, 45), hip = count_time(60, 5), l = latch_time(60), a = turned(60);
    double first60 = 0;
    const int p60 = polls(60, 8.0, &first60);
    const int b60 = blinks(60, 10.0, 8, 5), odd = blinks(60, 10.0, 3, 1), one = blinks(60, 10.0, 1, 1);
    for (int i = 0; i < NFPS; i++) {
        const int fps = FPS[i];
        /* one update of the run plus one 60 Hz frame */
        const double tol = 1.0 / (fps ? fps : 30) + 1.0 / 60 + 1e-6;
        cur_fps = fps;
        near("delay", delay_time(fps), d, tol);
        near("timer", timer_time(fps), t, tol);
        near("ramp up", ramp_time(fps, 0.15f), up, tol);
        near("approach", ramp_time(fps, 0.1f), slow, tol);
        near("turn rate", turned(fps), a, a * 0.01);
        near("hold", hold_time(fps), h, tol);
        near("count", count_time(fps, 45), n2, tol);
        near("hip drop", count_time(fps, 5), hip, tol);
        near("latch", latch_time(fps), l, tol);
        double first = 0;
        const int p = polls(fps, 8.0, &first);
        near("first poll", first, first60, tol);
        /* (below 60 fps a check still runs at most once an update) */
        if (fps >= 60) near("polls", p, p60, 3);
        else near("polls", p, 3.0 * (fps ? fps : 60), fps ? 3 : 60);
        /* (a toggle that falls inside a 30 fps update waits for its end; the overshoot is carried) */
        near("blinks", blinks(fps, 10.0, 8, 5), b60, 1);
        near("short blinks", blinks(fps, 10.0, 3, 1), odd, fps == 30 || !fps ? odd * 0.1 : 2);
        if (fps >= 60) near("every-frame blinks", blinks(fps, 10.0, 1, 1), one, 3);
        near("sleep count", slept(fps, 1.0f), 60, 1);
        near("sleep count, slowed", slept(fps, 0.5f), 60, 1);
        near("sleep count, paused", slept(fps, 0.0f), 0, 0);
        body(fps, 1, 0);
        body_cuts(fps);
    }
    cur_fps = 120, body(120, 0.5f, 0);
    cur_fps = 0, body(0, 1, 0.15);
    per_second();
    sync_frame();
    puts("ok");
    return 0;
}
'''


class ActorTimeTests(unittest.TestCase):
    def test_sites(self):
        self.assertEqual(len({pc for pc, _, _ in A.SITES}), len(A.SITES))
        source = (ROOT / "host" / "wonder_time_actors.c").read_text(encoding="utf-8")
        for _, _, code in A.SITES:
            self.assertIn("void %s(" % re.match(r"(\w+)\(c", code)[1], source)

    @unittest.skipUnless(CC, "requires a C compiler")
    def test_real_time(self):
        with tempfile.TemporaryDirectory(prefix="actor-time-") as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text(HOS, encoding="utf-8")
            # beside the fake hos.h, so the real sources' quoted include finds it
            for name in ("wonder_time_actors.c", "wonder_time.h"):
                shutil.copy(ROOT / "host" / name, tmp / name)
            (tmp / "main.c").write_text('#include "hos.h"\n#include "wonder_time.h"\n' + MAIN, encoding="utf-8")
            exe = tmp / "test.exe"
            subprocess.run([CC, "-std=c11", "-O1", "-Wall", "-Wno-unused-function", "-I", str(tmp),
                            str(tmp / "main.c"), "-o", str(exe)] + ([] if os.name == "nt" else ["-lm"]), check=True)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)
