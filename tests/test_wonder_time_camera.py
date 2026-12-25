"""The course camera by game time (nx2/wonder_time_camera.py, host/wonder_time_camera.c): the same camera in real time at every
frame rate, also while the rate changes, and the game's own arithmetic at 60. Compiles the real handlers and the real hook rows
against emulations of the game's arithmetic at the hooked places; no game data."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_time  # noqa: E402
import wonder_time_camera as T  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

HOS = r'''#pragma once
#include <stdint.h>
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; uint8_t n, z, c, v; } Ctx;
uint64_t recomp_load32(Ctx *c, uint64_t a);
uint64_t recomp_load64(Ctx *c, uint64_t a);
'''

SOURCE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hos.h"
#include "wonder_time.h"

void hos_wt_camera_scale(Ctx *, int);
void hos_wt_camera_normalize(Ctx *, int);
void hos_wt_camera_count(Ctx *);
void hos_wt_camera_edge(Ctx *);
void hos_wt_camera_caps(Ctx *);
void hos_wt_camera_follow(Ctx *, int);
void hos_wt_camera_ramp(Ctx *, int);
void hos_wt_camera_move(Ctx *);
void hos_wt_camera_speed(Ctx *);

static WonderTime now;
float hos_wonder_ratio(void) { return now.ratio; }
uint32_t hos_wonder_ticks(void) { return now.ticks; }

static uint8_t mem[0x200];
uint64_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, mem + a, 4); return v; }
uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, mem + a, 8); return v; }

static const int RATES[] = {30, 60, 90, 120, 144, 165, 240, 360, 1000, 0};   /* 0: a different one every update */
static unsigned seed;
static int fps;
static void frame(void) {
    int f = fps;
    if (!f) { seed = seed * 1103515245u + 12345u; f = RATES[(seed >> 16) % 9]; }
    wonder_time_advance(&now, (float)(60.0 / f));
}
static void start(int rate) { memset(&now, 0, sizeof now); seed = 7; fps = rate; }

#define CHECK(x) do { if (!(x)) { printf("line %d: %s (fps %d)\n", __LINE__, #x, fps); exit(1); } } while (0)
#define NEAR(a, b, e) do { double a_ = (a), b_ = (b); if (!(fabs(a_ - b_) <= (e))) { \
    printf("line %d: %.9g != %.9g (fps %d)\n", __LINE__, a_, b_, fps); exit(1); } } while (0)

static float get(Ctx *c, int n) { float v; memcpy(&v, &c->vreg[n][0], 4); return v; }
static void set(Ctx *c, int n, float v) { uint32_t u; memcpy(&u, &v, 4); c->vreg[n][0] = u; }
static uint32_t bits(float v) { uint32_t u; memcpy(&u, &v, 4); return u; }
static float flt(uint64_t u) { uint32_t w = (uint32_t)u; float v; memcpy(&v, &w, 4); return v; }
static float clampf(float v, float lo, float hi) { return v < lo ? lo : v > hi ? hi : v; }

/* 81056a10(k, value, target, {min, max}) */
static void approach(float k, float *value, float target, float lo, float hi) {
    const float v = *value, diff = target - v, s = diff * k;
    float out = target;
    if (s < -hi) out = v - hi;
    else if (s < -lo) out = v + s;
    else if (s < 0) { if (diff <= -lo) out = v - lo; }
    else if (s == 0) return;
    else if (lo <= s) out = s < hi ? v + s : v + hi;
    else if (lo <= diff) out = v + lo;
    *value = out;
}

GENERATED_ROWS

/* every row at ratio 1 leaves every register as the game had it */
static void stock_at_60(void) {
    for (unsigned i = 0; i < sizeof rows / sizeof *rows; i++) {
        Ctx c, was;
        memset(&c, 0, sizeof c);
        for (int n = 0; n < 32; n++) set(&c, n, 0.3f + 0.0137f * n), c.x[n] = 0x3e8000003ca3d70aULL;
        c.x[8] = 3, c.x[19] = 0x40, c.x[29] = 0x100;
        was = c;
        start(60), frame();
        rows[i](&c);
        CHECK(!memcmp(&c, &was, sizeof c));
    }
}

/* the guarded countdowns: C6 4, C5a 10, C4a 60, C4b 120 frames. Ticks 0, 1 and 2 an update */
static void countdowns(void) {
    static const int FRAMES[] = {4, 10, 60, 120};
    unsigned seen = 0;
    for (int i = 0; i < 4; i++) for (int j = 0; j < 10; j++) {
        start(RATES[j]);
        for (int skew = 0; skew < 3; skew++) frame();
        uint32_t left = FRAMES[i];
        double time = 0;
        while (left) {
            frame(), time += now.ratio;
            Ctx c = {0};
            c.x[8] = (uint32_t)(left - 1);
            hos_wt_camera_count(&c);
            CHECK(c.x[8] <= left && c.x[8] >> 32 == 0);
            CHECK(left - c.x[8] == now.ticks || (!c.x[8] && left <= now.ticks));
            seen |= 1u << now.ticks;
            left = (uint32_t)c.x[8];
        }
        NEAR(time, FRAMES[i], 2.001);
    }
    CHECK(seen == 7);
}

/* C2a, C5c, C6b, C7, C8, C10: an amount or limit per update is that much per 60 Hz frame */
static void per_update_amounts(int rate) {
    static const float AMOUNT[] = {0.67f, -0.67f, 0.02f, 0.1375f, 1.5f, -0.84f, 0.2f, 0.04f, 1.0f / 60.0f, 0.05f};
    for (unsigned i = 0; i < sizeof AMOUNT / sizeof *AMOUNT; i++) {
        start(rate);
        double sum = 0, time = 0;
        while (time < 59.999) {
            frame(), time += now.ratio;
            Ctx c = {0};
            set(&c, i & 15, AMOUNT[i]);
            hos_wt_camera_scale(&c, i & 15);
            sum += get(&c, i & 15);
        }
        NEAR(sum, AMOUNT[i] * time, 1e-4 * fabsf(AMOUNT[i]) * time);
    }
    /* C7 edge ramp: the pair is made from the scaled low word, then 81056a10 with k = 1 */
    start(rate);
    float x = 0;
    double time = 0;
    while (time < 29.999) {
        frame(), time += now.ratio;
        Ctx c = {0};
        c.x[8] = bits(0.02f);
        hos_wt_camera_edge(&c);
        CHECK(c.x[8] >> 32 == 0);
        approach(1, &x, 1, flt(c.x[8]), flt(c.x[8]));
    }
    NEAR(x, 0.02 * time, 1e-4);
}

/* C9: blend by 1 - 0.5^step within {1e-4, 0.25} per 60 Hz frame */
static float area_edge(int rate, double frames) {
    start(rate);
    float x = 0;
    double time = 0;
    while (time < frames - 1e-3) {
        frame(), time += now.ratio;
        Ctx c = {0};
        c.x[8] = bits(1e-4f) | (uint64_t)bits(0.25f) << 32;
        hos_wt_camera_caps(&c);
        approach(1 - powf(0.5f, now.ratio), &x, 40, flt(c.x[8]), flt(c.x[8] >> 32));
    }
    return x;
}

/* C3a 80440644-674: x' = min((x + 0.004 step) 1.3, 1) */
static double lead_ramp(int rate, double frames, double *time_out) {
    start(rate);
    float x = 0;
    double time = 0;
    while (time < frames - 1e-3) {
        frame(), time += now.ratio;
        Ctx c = {0};
        set(&c, 2, 0.004f);
        hos_wt_camera_ramp(&c, 2);
        float s0 = fmaf(now.ratio, get(&c, 2), x);
        set(&c, 1, 0.3f);
        hos_wt_camera_ramp(&c, 1);
        s0 = fmaf(s0, get(&c, 1), s0);
        x = s0 > 1 ? 1 : s0;
    }
    *time_out = time;
    return x;
}

/* S3/S3b 8043f56c-f6d4 and e148: the speed +f4 (per 60 Hz frame) approaches the clamped target, then moves the camera */
static void follow(int rate, uint64_t caller, float wanted, double frames, float *speed_out, double *y_out) {
    start(rate);
    float speed = 0;
    double y = 0, time = 0;
    while (time < frames - 1e-3) {
        frame(), time += now.ratio;
        const float r = now.ratio;
        Ctx c = {0};
        c.x[29] = 0x100;
        memcpy(mem + 0x108, &caller, 8);
        c.x[8] = bits(0.001f) | (uint64_t)bits(0.1f) << 32;
        hos_wt_camera_follow(&c, 0);
        set(&c, 0, clampf(wanted * r, -1.5f * r, 1.5f * r));
        hos_wt_camera_follow(&c, 1);
        approach(1 - powf(0.75f, r), &speed, get(&c, 0), flt(c.x[8]), flt(c.x[8] >> 32));
        y += speed * r;
    }
    *speed_out = speed, *y_out = y;
}

/* C2c 80440890: offset and speed of one axis, `limit` 0 returns to 0 */
static void lead_step(float *pos, float *vel, float target, float limit, float top, float accel) {
    const float r = now.ratio;
    Ctx c = {0};
    c.x[19] = 0x40;
    memcpy(mem + 0x44, vel, 4);
    float want = target * 0.25f * r;
    set(&c, 1, want);
    hos_wt_camera_normalize(&c, 1);
    want = get(&c, 1);
    if (fabsf(want) <= 0x1p-23f) { *vel = 0; return; }
    set(&c, 10, accel);
    hos_wt_camera_scale(&c, 10);
    const float a = get(&c, 10);
    if (!(limit > 0x1p-23f)) want *= 0;
    float v = clampf(clampf(want, *vel - a, *vel + a), -top, top);
    set(&c, 1, v), set(&c, 12, limit);
    hos_wt_camera_move(&c);
    const float step = get(&c, 1), old = *pos;
    float to;
    if (limit > 0x1p-23f) to = clampf(old + step, -limit, limit);
    else if (old < 0) to = fminf(old + fabsf(step), 0);
    else if (old > 0) to = fmaxf(old - fabsf(step), 0);
    else to = old;
    *pos = to;
    set(&c, 0, to - old), set(&c, 1, to);
    hos_wt_camera_speed(&c);
    *vel = get(&c, 0);
}

static void lead(int rate, double frames, float limit, float top, float accel, float *pos, float *vel, double *time_out) {
    start(rate);
    double time = 0;
    while (time < frames - 1e-3) {
        frame(), time += now.ratio;
        lead_step(pos, vel, 1000, limit, top, accel);
    }
    *time_out = time;
}

int main(void) {
    stock_at_60();
    countdowns();
    for (int j = 0; j < 10; j++) {
        const int rate = RATES[j];
        per_update_amounts(rate);

        NEAR(area_edge(rate, 60), area_edge(60, 60), 0.3);
        NEAR(area_edge(rate, 180), 40, 0.01);

        double time, ref_time;
        for (int frames = 2; frames <= 14; frames += 2) {
            const double x = lead_ramp(rate, frames, &time), a = 0.004 * 1.3 / 0.3;
            NEAR(x, fmin(a * (pow(1.3, time) - 1), 1), 2e-4);
        }
        CHECK(lead_ramp(rate, 13, &time) < 1 && lead_ramp(rate, 17, &time) == 1);   /* 1 after 15.5 frames */

        /* C3c/d: thresholds on a displacement already divided by the step stay 0.24 and 0.5 */
        start(rate), frame();
        Ctx c = {0};
        set(&c, 1, 0.24f);
        hos_wt_camera_normalize(&c, 1);
        NEAR(get(&c, 1) * now.ratio, 0.24, 1e-7);

        /* C2e: the two-player weight takes a second */
        float weight = 0;
        double t = 0;
        start(rate);
        while (weight < 0.99999f) {
            frame(), t += now.ratio;
            set(&c, 3, 1.0f / 60.0f);
            hos_wt_camera_scale(&c, 3);
            weight += get(&c, 3);
        }
        NEAR(t, 60, 2.001);

        for (int frames = 6; frames <= 48; frames += 6) {
            float speed, ref;
            double y, ref_y;
            follow(rate, 0, 1.2f, frames, &speed, &y);
            const int fps_was = fps;
            start(60);
            follow(60, 0, 1.2f, frames, &ref, &ref_y);
            fps = fps_was;
            /* the caller's frame grid differs by up to one 30 fps update */
            NEAR(speed, ref, 0.11);
            NEAR(y, ref_y, 2.5);
            if (!(frames % 12)) NEAR(speed, ref, 0.02);
        }

        /* C2c without a cap: constant acceleration lands on the game's own a t (t + 1) / 2 */
        float pos = 0, vel = 0;
        lead(rate, 30, 1e6f, 1e6f, 0.01f, &pos, &vel, &time);
        NEAR(pos, 0.01 * time * (time + 1) / 2, 2e-3);
        NEAR(vel, 0.01 * time, 1e-4);

        /* with the speed cap, then the position limit */
        float ref_pos = 0, ref_vel = 0;
        pos = vel = 0;
        lead(60, 60, 1e6f, 0.2f, 0.01f, &ref_pos, &ref_vel, &ref_time);
        lead(rate, 60, 1e6f, 0.2f, 0.01f, &pos, &vel, &time);
        NEAR(vel, ref_vel, 1e-5);
        NEAR(pos, ref_pos + 0.2 * (time - ref_time), 0.05);
        pos = vel = 0;
        lead(rate, 90, 3, 0.2f, 0.01f, &pos, &vel, &time);
        CHECK(pos == 3 && vel == 0);

        /* return to 0 while still moving outwards: the stored speed is the direction moved, never the old one */
        pos = 2, vel = 0.2f;
        start(rate);
        double moved_time = 0;
        while (moved_time < 30) {
            const float before = pos;
            frame(), moved_time += now.ratio;
            lead_step(&pos, &vel, 1000, 0, 0.5f, 0.01f);
            CHECK(pos <= before && pos >= 0 && vel <= 0);
        }
        /* at 60: 0.19 + 0.18 + ... + 0.01 = 1.9 of the 2 */
        NEAR(pos, 0.1, 0.12);
        CHECK(fabsf(vel) < 1e-5f);
    }

    /* S3b: CourseCameraScroll's call keeps its own correction (host/nn_vi.c), every other caller is corrected */
    for (int j = 0; j < 10; j++) {
        start(RATES[j]), frame();
        uint64_t scroll = 0x80134728;
        Ctx c = {0};
        c.x[29] = 0x100, c.x[8] = bits(0.001f) | (uint64_t)bits(0.1f) << 32;
        memcpy(mem + 0x108, &scroll, 8);
        set(&c, 0, 0.3f);
        const Ctx was = c;
        hos_wt_camera_follow(&c, 0);
        hos_wt_camera_follow(&c, 1);
        CHECK(!memcmp(&c, &was, sizeof c));
    }
    puts("ok");
    return 0;
}
'''


class CameraTime(unittest.TestCase):
    def test_rows(self):
        pcs = [pc for pc, _, _ in wonder_time.sites()]
        self.assertEqual(len(pcs), len(set(pcs)), "two hooks after one instruction")
        handlers = (ROOT / "host" / "wonder_time_camera.c").read_text(encoding="utf-8")
        for pc, word, code in T.SITES:
            self.assertEqual(pc & 3, 0)
            self.assertIn("void %s(Ctx *c" % code.split("(")[0], handlers)

    @unittest.skipUnless(CC, "no C compiler")
    def test_trajectories(self):
        rows = "".join("static void row%d(Ctx *c) %s\n" % (i, wonder_time.splice(code).split("   /*")[0])
                       for i, (_, _, code) in enumerate(T.SITES))
        rows += "static void (*const rows[])(Ctx *) = {%s};" % ", ".join("row%d" % i for i in range(len(T.SITES)))
        with tempfile.TemporaryDirectory(prefix="wonder-camera-time-") as d:
            d = Path(d)
            (d / "hos.h").write_text(HOS, encoding="utf-8")
            for name in ("wonder_time.h", "wonder_time_camera.c"):
                shutil.copy(ROOT / "host" / name, d / name)
            (d / "t.c").write_text(SOURCE.replace("GENERATED_ROWS", rows), encoding="utf-8")
            exe = d / ("t.exe" if os.name == "nt" else "t")
            subprocess.run([CC, "-std=c11", "-O2", "-ffp-contract=off", "-Wall", "-Werror", "-Wno-unused-function",
                            str(d / "t.c"), str(d / "wonder_time_camera.c"), "-o", str(exe), "-lm"], check=True)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
