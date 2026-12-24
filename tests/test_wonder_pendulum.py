"""Wonder pendulum (issue #42) must advance fractionally above 60 FPS, in 60 Hz time.

Compiles a synthetic fixture of QueryAssistantPendulum (f_817f35f0) with nx2/oot_patches.py's transformation and
host/nn_vi.c's real helper. The fixture models the course clock at +0x30 accumulating fractional 60 Hz steps, the
verified truncation at 0x817f3650, the integer start/stop offset and signed remainder, and the s11 conversion at
0x817f369c. Before the patch it falls back to the stock whole-frame conversion, which fails the timing assertions at
120/137/240 for every parameter pair; the old 130/95-only guard also fails every other pair.

  python -m unittest tests.test_wonder_pendulum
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
sys.path.insert(0, str(ROOT / 'nx2'))
import oot_patches as P

STOCK = r'''#include "a64.h"
void f_817f35f0(Ctx *__restrict A64_NOESC c) {
    c->x[30] = 0x817f364cULL; f_80047c80(c);
    c->x[8]=recomp_fp_to_int(c->vreg[0][0]&UINT64_MAX,64,32,1,3,c->fpcr,&c->fpsr);
    {
        float half = fixture_half;
        uint32_t half_bits;
        memcpy(&half_bits, &half, 4);
        a64_vset64(c->vreg[0], 0);
        c->vreg[0][0] = half_bits;
        c->x[9] = (uint64_t)(uint32_t)fixture_stop;
        const int32_t period = 200 * ((int32_t)half + (int32_t)fixture_stop);
        const int32_t whole = (int32_t)(uint32_t)c->x[8];
        const int32_t start = fixture_follow ? whole : fixture_start_offset;
        int32_t w = whole - start + fixture_stop_offset;
        w = w % period;
        c->x[8] = (uint64_t)(uint32_t)w;
    }
    { uint64_t _r=recomp_fixed_to_fp(c->x[8],32,32,0,1,c->fpcr,&c->fpsr); a64_vset64(c->vreg[11],0); c->vreg[11][0]=_r; }
}
'''

PREAMBLE = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <assert.h>
#define A64_NOESC
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(l) ((void)(l))
#define ReleaseSRWLockExclusive(l) ((void)(l))
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; uint64_t fpcr, fpsr; } Ctx;
typedef struct { uint8_t pad[0x30]; double clock; } CourseClock;
static CourseClock fixture_course;
static float fixture_half = 130.0f;
static int fixture_stop = 95;
static int fixture_start_offset = 0;
static int fixture_stop_offset = 0;
static int fixture_fps = 60;
static int fixture_follow = 0;   /* (StartFrame rewritten to floor(clock) every frame: stopped/re-anchored graph) */
static uint64_t fixture_key = 1;
static int fps_max(void) { return fixture_fps; }
static int fps_step(void) { return fixture_fps; }
static void a64_vset64(uint64_t *d, uint64_t v) { d[0] = v; d[1] = 0; }
static uint64_t recomp_fp_to_int(uint64_t bits, unsigned fp_bits, unsigned int_bits, unsigned is_signed,
                                 unsigned rmode, uint64_t fpcr, uint64_t *fpsr) {
    (void)fp_bits; (void)int_bits; (void)is_signed; (void)rmode; (void)fpcr; (void)fpsr;
    double value;
    memcpy(&value, &bits, sizeof value);
    const int32_t whole = (int32_t)value;
    return (uint32_t)whole;
}
static uint64_t recomp_fixed_to_fp(uint64_t bits, unsigned fp_bits, unsigned int_bits, unsigned fbits,
                                   unsigned is_signed, uint64_t fpcr, uint64_t *fpsr) {
    (void)fp_bits; (void)int_bits; (void)fbits; (void)is_signed; (void)fpcr; (void)fpsr;
    const float value = (float)(int32_t)(uint32_t)bits;
    uint32_t out;
    memcpy(&out, &value, sizeof out);
    return out;
}
static void f_80047c80(Ctx *c) {
    const CourseClock *course = (const CourseClock *)(uintptr_t)c->x[0];
    uint64_t bits;
    memcpy(&bits, &course->clock, sizeof bits);
    c->vreg[0][0] = bits;
}
'''

MAIN = r'''
static const int kRates[] = {60, 75, 90, 100, 120, 137, 144, 165, 200, 240};
static const int kRatesCount = (int)(sizeof kRates / sizeof kRates[0]);

/* Parameter pairs seen on QueryAssistantPendulum placements, plus arbitrary pairs and the
   old 130/95 guard's neighbours. Every pair takes the same shared-path fractional fix. */
static const struct { float half; int stop; } kPairs[] = {
    {130.0f, 95}, {120.0f, 90}, {120.0f, 120}, {120.0f, 150}, {120.0f, 60},
    {60.0f, 360}, {150.0f, 0}, {90.0f, 0}, {120.0f, 0}, {160.0f, 10},
    {145.0f, 5}, {100.0f, 50}, {240.0f, 120}, {90.0f, 60}, {60.0f, 40},
    {120.0f, 95}, {130.0f, 90}, {131.0f, 95}, {130.0f, 94}, {37.0f, 11},
};
static const int kPairsCount = (int)(sizeof kPairs / sizeof kPairs[0]);

static void defaults(void) {
    fixture_course.clock = 0.0;
    fixture_half = 130.0f;
    fixture_stop = 95;
    fixture_start_offset = 0;
    fixture_stop_offset = 0;
    fixture_fps = 60;
    fixture_follow = 0;
    fixture_key++;
}
static int fixture_period(void) { return 200 * ((int)fixture_half + fixture_stop); }
static double expected_phase(double d0, int fps) {
    const int period = fixture_period();
    const int offset = fixture_stop_offset - fixture_start_offset;
    const int whole = (int)d0;
    int r = (whole + offset) % period;
    if (fps > 60)
        return (double)r + (d0 - (double)whole);
    return (double)r;
}
static float read_phase(Ctx *c) {
    c->x[0] = (uint64_t)(uintptr_t)&fixture_course;
    c->x[19] = fixture_key;
    f_817f35f0(c);
    const uint32_t bits = (uint32_t)c->vreg[11][0];
    float out;
    memcpy(&out, &bits, sizeof out);
    return out;
}
static float phase(Ctx *c, double d0) {
    fixture_course.clock = d0;
    return read_phase(c);
}
static int close_phase(float got, double want) {
    const float wantf = (float)want;
    float diff = got - wantf;
    if (diff < 0.0f) diff = -diff;
    const float mag = wantf < 0.0f ? -wantf : wantf;
    return diff <= 1.0e-4f + 1.0e-6f * mag;
}
static int close_time(float got, float want, int period) {
    return close_phase(got, (double)want) ||
           close_phase(got, (double)want + (double)period) ||
           close_phase(got, (double)want - (double)period);
}
static void expect_phase(Ctx *c, double d0, int fps, const char *where) {
    const float got = phase(c, d0);
    const double want = expected_phase(d0, fps);
    if (!close_phase(got, want)) {
        fprintf(stderr, "FAIL %s: fps=%d half=%.1f stop=%d d0=%.9f got=%.9f want=%.9f\n",
                where, fps, (double)fixture_half, fixture_stop, d0, (double)got, want);
        assert(0);
    }
}
#ifdef HAS_PENDULUM_HELPER
static void check_helper_guards(Ctx *c) {
    /* The helper restores once, consumes its saved fraction, ignores invalid/non-finite clocks, and leaves <=60 caps stock. */
    fixture_fps = 137;
    c->vreg[11][0] = 0x40e00000u; /* 7.0f */
    uint64_t d_bits;
    double d0 = 3.25;
    memcpy(&d_bits, &d0, sizeof d_bits);
    const uint64_t guard_key = 0x12345ULL;
    hos_wonder_pendulum_note(d_bits, 3);
    hos_wonder_pendulum_restore(c, guard_key, 7);
    uint32_t got_bits = (uint32_t)c->vreg[11][0];
    float got;
    memcpy(&got, &got_bits, sizeof got);
    if (!close_phase(got, 7.25)) {
        fprintf(stderr, "FAIL helper restore fraction\n");
        assert(0);
    }
    hos_wonder_pendulum_restore(c, guard_key, 7);
    got_bits = (uint32_t)c->vreg[11][0];
    memcpy(&got, &got_bits, sizeof got);
    if (!close_phase(got, 7.25)) {
        fprintf(stderr, "FAIL helper restore consumed twice\n");
        assert(0);
    }
    const uint64_t invalid[] = {
        0xbfe0000000000000ULL, /* -0.5 */
        0x41e0000000000000ULL, /* 2147483648.0 */
        0x7ff8000000000000ULL, /* NaN */
        0x7ff0000000000000ULL, /* +infinity */
    };
    for (int i = 0; i < 4; i++) {
        c->vreg[11][0] = 0x40e00000u;
        hos_wonder_pendulum_note(invalid[i], 0);
        hos_wonder_pendulum_restore(c, guard_key, 0);
        if (c->vreg[11][0] != 0x40e00000u) {
            fprintf(stderr, "FAIL helper accepted invalid clock %d\n", i);
            assert(0);
        }
    }
    /* A cap of 60 uses the stock conversion and drops the saved fraction. */
    c->vreg[11][0] = 0x40e00000u;
    d0 = 3.5;
    memcpy(&d_bits, &d0, sizeof d_bits);
    fixture_fps = 60;
    hos_wonder_pendulum_note(d_bits, 3);
    hos_wonder_pendulum_restore(c, guard_key, 7);
    if (c->vreg[11][0] != 0x40e00000u) {
        fprintf(stderr, "FAIL helper changed 60 fps conversion\n");
        assert(0);
    }
    fixture_fps = 137;
    hos_wonder_pendulum_restore(c, guard_key, 7);
    if (c->vreg[11][0] != 0x40e00000u) {
        fprintf(stderr, "FAIL helper fraction leaked across cap\n");
        assert(0);
    }
    defaults();
}
#endif
static void check_equal_time_to_60(Ctx *c) {
    float reference[24];
    defaults();
    fixture_fps = 60;
    fixture_course.clock = 0.0;
    const int period = fixture_period();
    c->x[0] = (uint64_t)(uintptr_t)&fixture_course;
    for (int k = 1; k < 24; k++) {
        for (int u = 0; u < 60; u++) {
            fixture_course.clock += 1.0;
            read_phase(c);
        }
        reference[k] = read_phase(c);
    }
    for (int i = 0; i < kRatesCount; i++) {
        const int fps = kRates[i];
        const double step = 60.0 / (double)fps;
        defaults();
        fixture_fps = fps;
        fixture_course.clock = 0.0;
        c->x[0] = (uint64_t)(uintptr_t)&fixture_course;
        for (int k = 1; k < 24; k++) {
            for (int u = 0; u < fps; u++) {
                fixture_course.clock += step;
                read_phase(c);
            }
            const float got = read_phase(c);
            if (!close_time(got, reference[k], period)) {
                fprintf(stderr, "FAIL equal time: fps=%d second=%d got=%.9f want=%.9f\n",
                        fps, k, (double)got, (double)reference[k]);
                assert(0);
            }
        }
    }
}
static void check_linear_steps(Ctx *c) {
    for (int i = 0; i < kRatesCount; i++) {
        const int fps = kRates[i];
        const double step = 60.0 / (double)fps;
        defaults();
        fixture_fps = fps;
        double d0 = 20.0;
        float prev = phase(c, d0);
        for (int n = 0; n < 25; n++) {
            d0 += step;
            const float got = phase(c, d0);
            const float delta = got - prev;
            if (!close_phase(delta, step)) {
                fprintf(stderr, "FAIL step: fps=%d n=%d delta=%.9f want=%.9f\n", fps, n, (double)delta, step);
                assert(0);
            }
            prev = got;
        }
    }
}
static void check_hold(Ctx *c) {
    for (int i = 0; i < kRatesCount; i++) {
        const int fps = kRates[i];
        defaults();
        fixture_fps = fps;
        double d0 = 33.25;
        const float first = phase(c, d0);
        expect_phase(c, d0, fps, "hold start");
        for (int n = 0; n < 30; n++) {
            const float again = read_phase(c);
            if (!close_phase(again, first)) {
                fprintf(stderr, "FAIL hold: fps=%d n=%d got=%.9f want=%.9f\n", fps, n, (double)again, (double)first);
                assert(0);
            }
        }
        d0 = (double)fixture_period() - 0.25;
        const float wrap_first = phase(c, d0);
        expect_phase(c, d0, fps, "hold wrap");
        for (int n = 0; n < 30; n++) {
            const float again = read_phase(c);
            if (!close_phase(again, wrap_first)) {
                fprintf(stderr, "FAIL hold wrap: fps=%d n=%d got=%.9f want=%.9f\n", fps, n, (double)again, (double)wrap_first);
                assert(0);
            }
        }
    }
}
static void check_wrap_and_offsets(Ctx *c) {
    static const int pairs[][2] = {{37, 12}, {5, 30}, {-11, 20}, {0, 17}};
    for (int i = 0; i < kRatesCount; i++) {
        const int fps = kRates[i];
        defaults();
        fixture_fps = fps;
        const int period = fixture_period();
        const double around[] = {
            (double)period - 1.75, (double)period - 0.75, (double)period - 0.25, (double)period,
            (double)period + 0.25, (double)period + 0.75,
            2.0 * (double)period - 0.5, 2.0 * (double)period + 0.5
        };
        for (int k = 0; k < (int)(sizeof around / sizeof around[0]); k++)
            expect_phase(c, around[k], fps, "wrap");
        for (int p = 0; p < (int)(sizeof pairs / sizeof pairs[0]); p++) {
            fixture_start_offset = pairs[p][0];
            fixture_stop_offset = pairs[p][1];
            const double at[] = {0.25, 1.5, 40.0, 40.5, (double)period - 0.25, 2.0 * (double)period + 0.5};
            for (int k = 0; k < (int)(sizeof at / sizeof at[0]); k++)
                expect_phase(c, at[k], fps, "offset");
        }
        fixture_start_offset = 0;
        fixture_stop_offset = 0;
    }
}
static void check_parameter_matrix(Ctx *c) {
    static const int rates[] = {60, 120, 137, 240};
    for (int p = 0; p < kPairsCount; p++) {
        defaults();
        fixture_half = kPairs[p].half;
        fixture_stop = kPairs[p].stop;
        const int period = fixture_period();
        for (int r = 0; r < 4; r++) {
            fixture_fps = rates[r];
            const double samples[] = {
                0.25, 1.25, 40.25, 130.5, (double)period - 0.25,
                (double)period + 0.5, 2.0 * (double)period + 0.75
            };
            for (int k = 0; k < (int)(sizeof samples / sizeof samples[0]); k++)
                expect_phase(c, samples[k], rates[r], "parameter matrix");
        }
    }
    defaults();
}
static void check_jitter(Ctx *c) {
    static const int rates[] = {60, 75, 90, 120, 137, 144, 165, 240};
    for (int p = 0; p < kPairsCount; p++) {
        for (int r = 0; r < (int)(sizeof rates / sizeof rates[0]); r++) {
            defaults();
            fixture_half = kPairs[p].half;
            fixture_stop = kPairs[p].stop;
            fixture_fps = rates[r];
            const double ideal = 60.0 / (double)rates[r];
            double d0 = 12.0;
            for (int n = 0; n < 180; n++) {
                const double jitter = (n % 3 == 0) ? 1.013 : 0.993;
                d0 += ideal * jitter;
                const float got = phase(c, d0);
                const double want = expected_phase(d0, rates[r]);
                if (!close_phase(got, want)) {
                    fprintf(stderr, "FAIL jitter: pair=%.1f/%d fps=%d n=%d d0=%.9f got=%.9f want=%.9f\n",
                            (double)fixture_half, fixture_stop, rates[r], n, d0, (double)got, want);
                    assert(0);
                }
            }
        }
    }
    defaults();
}
static void check_negative_controls(Ctx *c) {
    defaults();
    fixture_fps = 60;
    float got = phase(c, 42.75);
    if (got != 42.0f) {
        fprintf(stderr, "FAIL 60 fractional: got=%.9f\n", (double)got);
        assert(0);
    }
    fixture_fps = 30;
    got = phase(c, 42.75);
    if (got != 42.0f) {
        fprintf(stderr, "FAIL 30 fractional: got=%.9f\n", (double)got);
        assert(0);
    }
    fixture_half = 120.0f;
    fixture_stop = 90;
    fixture_fps = 60;
    got = phase(c, 42.75);
    if (got != 42.0f) {
        fprintf(stderr, "FAIL 120/90 60 fractional: got=%.9f\n", (double)got);
        assert(0);
    }
    fixture_fps = 30;
    got = phase(c, 42.75);
    if (got != 42.0f) {
        fprintf(stderr, "FAIL 120/90 30 fractional: got=%.9f\n", (double)got);
        assert(0);
    }
    defaults();
    fixture_fps = 137;
    got = phase(c, 40.25);
    if (!close_phase(got, 40.25)) {
        fprintf(stderr, "FAIL matching parameters 137: got=%.9f\n", (double)got);
        assert(0);
    }
    /* The captured fraction is consumed once and does not leak into the next conversion. */
    fixture_course.clock = 40.75;
    got = read_phase(c);
    if (!close_phase(got, 40.75)) {
        fprintf(stderr, "FAIL first 137: got=%.9f\n", (double)got);
        assert(0);
    }
    fixture_course.clock = 41.0;
    got = read_phase(c);
    if (!close_phase(got, 41.0)) {
        fprintf(stderr, "FAIL second 137: got=%.9f\n", (double)got);
        assert(0);
    }
    /* Cap transitions retain stock whole frames at 60 and smooth fractions above 60. */
    fixture_fps = 60;
    got = phase(c, 40.75);
    if (got != 40.0f) {
        fprintf(stderr, "FAIL 60 after 137: got=%.9f\n", (double)got);
        assert(0);
    }
    fixture_fps = 120;
    got = phase(c, 40.75);
    if (!close_phase(got, 40.75)) {
        fprintf(stderr, "FAIL 120 after 60: got=%.9f\n", (double)got);
        assert(0);
    }
    fixture_fps = 60;
    got = phase(c, 40.75);
    if (got != 40.0f) {
        fprintf(stderr, "FAIL 60 after 120: got=%.9f\n", (double)got);
        assert(0);
    }
    defaults();
}
static void check_multiple_swings(Ctx *c) {
    for (int i = 0; i < kRatesCount; i++) {
        const int fps = kRates[i];
        const double step = 60.0 / (double)fps;
        defaults();
        fixture_fps = fps;
        const double target = 3.0 * 2 * (fixture_half + fixture_stop) + 7.5;
        fixture_course.clock = 0.0;
        c->x[0] = (uint64_t)(uintptr_t)&fixture_course;
        long updates = 0;
        while (fixture_course.clock < target) {
            fixture_course.clock += step;
            const float got = read_phase(c);
            const double want = expected_phase(fixture_course.clock, fps);
            if (!close_phase(got, want)) {
                fprintf(stderr, "FAIL swing: fps=%d update=%ld d0=%.9f got=%.9f want=%.9f\n",
                        fps, updates, fixture_course.clock, (double)got, want);
                assert(0);
            }
            updates++;
        }
        printf("%d FPS: %ld updates, %.3f course frames\n", fps, updates, fixture_course.clock);
    }
}
/* IsekiPendulumShaft/AssistantPendulum/ObjectPendulumBurner rewrite StartFrame to GetCourseTotalFrame every frame
   while stopped: the whole clock advances but the QueryAssistantPendulum remainder is constant. Adding d0's fraction
   then sawtooths 0, .5, 0, .5 at 120 Hz (and 0, .25, .5, .75 at 240), toggling AngularVelocity/Swing/Stop and shaking
   bound Shoomps. The steady stopped phase must stay constant with zero direction transitions after the initial anchor. */
static void check_stationary_reanchored(Ctx *c) {
    static const int rates[] = {60, 120, 137, 240};
    static const int stops[] = {0, 65, 95};
    for (int p = 0; p < kPairsCount; p++) {
        for (int r = 0; r < 4; r++) {
            for (int s = 0; s < 3; s++) {
                defaults();
                fixture_half = kPairs[p].half;
                fixture_stop = kPairs[p].stop;
                fixture_stop_offset = stops[s];
                fixture_follow = 1;
                fixture_fps = rates[r];
                const int period = fixture_period();
                const double want = (double)(fixture_stop_offset % period);
                const double step = 60.0 / (double)rates[r];
                fixture_course.clock = 0.0;
                read_phase(c);
                /* Warm up through the first whole-clock edges so the re-anchored state is identified. */
                while (fixture_course.clock < 2.0) {
                    fixture_course.clock += step;
                    read_phase(c);
                }
                float prev = read_phase(c);
                for (int n = 0; n < rates[r] * 3; n++) {
                    const double jitter = (n % 3 == 0) ? 1.013 : 0.993;
                    fixture_course.clock += step * jitter;
                    const float got = read_phase(c);
                    if (!close_phase(got, want)) {
                        fprintf(stderr, "FAIL stopped: pair=%.1f/%d fps=%d stop=%d n=%d d0=%.9f got=%.9f want=%.9f\n",
                                (double)fixture_half, fixture_stop, rates[r], fixture_stop_offset, n,
                                fixture_course.clock, (double)got, want);
                        assert(0);
                    }
                    if ((got > prev ? 1 : got < prev ? -1 : 0) != 0) {
                        fprintf(stderr, "FAIL stopped transition: pair=%.1f/%d fps=%d stop=%d n=%d %.9f -> %.9f\n",
                                (double)fixture_half, fixture_stop, rates[r], fixture_stop_offset, n,
                                (double)prev, (double)got);
                        assert(0);
                    }
                    prev = got;
                }
            }
        }
    }
    defaults();
}
/* Active Course052_Sub5-like movement (StartFrame fixed, or StopFrame accumulating) must keep the #42 fractional
   phase, including 0-1 fractional frames between whole clock edges, jitter and natural wraps. */
static void check_active_fractional_not_frozen(Ctx *c) {
    static const int rates[] = {60, 120, 137, 240};
    static const struct { float half; int stop; } pairs[] = {{130.0f, 95}, {120.0f, 90}, {120.0f, 0}};
    for (int p = 0; p < 3; p++) {
        for (int r = 0; r < 4; r++) {
            const int fps = rates[r];
            const double step = 60.0 / (double)fps;
            defaults();
            fixture_half = pairs[p].half;
            fixture_stop = pairs[p].stop;
            fixture_fps = fps;
            fixture_follow = 0;
            fixture_start_offset = 41;
            fixture_stop_offset = 7;
            const int period = fixture_period();
            fixture_course.clock = 20.0;
            long frac_frames = 0;
            long wraps = 0;
            double prev = 0.0;
            int have_prev = 0;
            for (int n = 0; n < fps * 6; n++) {
                const double jitter = (n % 5 == 0) ? 1.011 : (n % 7 == 0 ? 0.989 : 1.0);
                fixture_course.clock += step * jitter;
                const float got = read_phase(c);
                const double want = expected_phase(fixture_course.clock, fps);
                if (!close_phase(got, want)) {
                    fprintf(stderr, "FAIL active: pair=%.1f/%d fps=%d n=%d d0=%.9f got=%.9f want=%.9f\n",
                            (double)fixture_half, fixture_stop, fps, n, fixture_course.clock, (double)got, want);
                    assert(0);
                }
                const int32_t whole = (int32_t)fixture_course.clock;
                const double frac = fixture_course.clock - (double)whole;
                if (fps > 60 && frac > 0.01 && frac < 0.99) frac_frames++;
                if (have_prev && (int)(fixture_course.clock / (double)period) !=
                                (int)((fixture_course.clock - step * jitter) / (double)period)) wraps++;
                prev = got;
                have_prev = 1;
            }
            if (fps > 60 && frac_frames == 0) {
                fprintf(stderr, "FAIL active fractional frames not exercised\n");
                assert(0);
            }
            (void)prev; (void)wraps;
        }
    }
    defaults();
}
/* Interleave the lower platform and a held door shaft on the same course clock.
   After release, the shaft must resume fractional movement on the first changed tick. */
static void check_room_nodes(Ctx *c) {
    const int rates[] = {60, 120, 137, 240};
    for (int i = 0; i < 4; ++i) {
        defaults();
        const uint64_t lower = fixture_key;
        fixture_fps = rates[i];
        for (int n = 0; n < 10 * fixture_fps; ++n) {
            const double clock = n * 60.0 / fixture_fps;
            fixture_key = lower;
            fixture_half = 130;
            fixture_stop = 95;
            fixture_follow = 0;
            fixture_start_offset = 0;
            expect_phase(c, clock, fixture_fps, "lower platform");
            fixture_key = lower + 1;
            fixture_half = 120;
            fixture_stop = 90;
            fixture_follow = clock < 120;
            fixture_start_offset = 119;
            if (fixture_follow) {
                float held = phase(c, clock);
                if (clock >= 1) assert(held == 0.0f);
            } else {
                expect_phase(c, clock, fixture_fps, "released door shaft");
            }
        }
    }
}

int main(void) {
    Ctx c;
    memset(&c, 0, sizeof c);
    /* Check between whole frames first. Integer-second samples alone miss the fractional-step defect. */
    defaults();
    int failures = 0;
    for (int i = 0; i < kRatesCount; ++i) {
        if (kRates[i] <= 60) continue;
        fixture_fps = kRates[i];
        const double elapsed = 60.0 / fixture_fps;
        const float got = phase(&c, elapsed);
        if (!close_phase(got, elapsed)) {
            fprintf(stderr, "FAIL first update at %d FPS: got %.6f, expected %.6f\n", fixture_fps, got, elapsed);
            failures++;
        }
    }
    if (failures) return 1;
    check_equal_time_to_60(&c);
    check_linear_steps(&c);
    check_hold(&c);
    check_wrap_and_offsets(&c);
    check_parameter_matrix(&c);
    check_jitter(&c);
#ifdef HAS_PENDULUM_HELPER
    check_helper_guards(&c);
#endif
    check_negative_controls(&c);
    check_multiple_swings(&c);
    check_stationary_reanchored(&c);
    check_active_fractional_not_frozen(&c);
    check_room_nodes(&c);
    puts("PASS: pendulum phase follows fractional 60 Hz time at 60-240 FPS for all parameter pairs; "
         "half steps, holds, wraps, offsets, jitter, 60/30 stock controls and stopped re-anchored clocks stay still");
    return 0;
}
'''


def compiler():
    env = os.environ.get('WONDER_TEST_CC')
    if env:
        return env
    for name in ('clang', 'gcc', 'cc'):
        path = shutil.which(name)
        if path:
            return path
    local = ROOT.parent / 'longshot-tools/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


def host_helper():
    src = (ROOT / 'host' / 'nn_vi.c').read_text(encoding='utf-8')
    m = re.search(r'static __thread struct \{ double frac; int32_t whole; int saved; \} wonder_pendulum_state;.*?'
                  r'\nvoid hos_wonder_pendulum_restore\(Ctx \*c, uint64_t key, uint32_t remainder\) \{.*?\n\}\n', src, re.S)
    return m.group(0) if m else None


OLD_HELPER = r'''#define HAS_PENDULUM_HELPER 1
/* The unconditional fraction restoration before the stopped-clock latch: adds d0's fraction even while the graph's
   StartFrame rewrite holds the whole remainder fixed, so a stopped pendulum sawtooths every frame at >60 FPS. */
static __thread struct { double frac; int32_t whole; int saved; } wonder_pendulum_state;
void hos_wonder_pendulum_note(uint64_t d0_bits, uint32_t whole_bits) {
    double d0;
    memcpy(&d0, &d0_bits, sizeof d0);
    const int valid = d0 >= 0.0 && d0 < 2147483648.0;
    wonder_pendulum_state.saved = valid;
    wonder_pendulum_state.whole = (int32_t)whole_bits;
    wonder_pendulum_state.frac = valid ? d0 - (double)(int32_t)whole_bits : 0.0;
}
void hos_wonder_pendulum_restore(Ctx *c, uint64_t key, uint32_t remainder) {
    (void)key;
    (void)remainder;
    const int saved = wonder_pendulum_state.saved;
    double frac = wonder_pendulum_state.frac;
    wonder_pendulum_state.saved = 0;
    wonder_pendulum_state.frac = 0.0;
    if (!saved || fps_max() <= 60) return;
    uint32_t bits = (uint32_t)c->vreg[11][0];
    float value;
    memcpy(&value, &bits, sizeof value);
    value = (float)((double)value + frac);
    memcpy(&bits, &value, sizeof bits);
    c->vreg[11][0] = bits;
}
'''


def build_source(old_helper=False):
    patch = getattr(P, 'patch_wonder_pendulum', None)
    fixture = STOCK
    helper = ''
    if patch is not None:
        if old_helper:
            helper = OLD_HELPER
        else:
            helper = host_helper()
            if not helper:
                raise AssertionError('host/nn_vi.c has no pendulum helper')
            helper = '#define HAS_PENDULUM_HELPER 1\n' + helper
        fixture = patch(STOCK)
    body = fixture.replace('#include "a64.h"\n', '', 1)
    return PREAMBLE + '\n' + helper + '\n' + body + '\n' + MAIN


HAS_PATCH = hasattr(P, 'patch_wonder_pendulum')


class PendulumTests(unittest.TestCase):
    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_patch_idempotent_and_hooked(self):
        out = P.patch_wonder_pendulum(STOCK)
        body = out[out.index(P.WONDER_PENDULUM_HEAD):]
        self.assertEqual(body.count('hos_wonder_pendulum_note('), 1)
        self.assertEqual(body.count('hos_wonder_pendulum_restore('), 1)
        self.assertIn('hos_wonder_pendulum_restore(c, c->x[19], (uint32_t)c->x[8]);', body)
        self.assertEqual(out.count('extern void hos_wonder_pendulum_note'), 1)
        self.assertEqual(out.count('extern void hos_wonder_pendulum_restore'), 1)
        self.assertEqual(P.patch_wonder_pendulum(out), out)
        self.assertLess(body.index(P.WONDER_PENDULUM_CALL), body.index('hos_wonder_pendulum_note('))
        self.assertLess(body.index('hos_wonder_pendulum_note('), body.index('hos_wonder_pendulum_restore('))
        self.assertLess(body.index('recomp_fp_to_int(c->vreg[0][0]'), body.index('hos_wonder_pendulum_note('))
        self.assertEqual(P.patch_wonder_pendulum('#include "a64.h"\n'), '#include "a64.h"\n')
        self.assertIn('hos_wonder_pendulum_restore(', P.patch_file(STOCK, 'test.c')[0])

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_changed_anchors_refuse(self):
        altered = (
            ('call return', '0x817f364cULL', '0x817f3650ULL'),
            ('double cast', 'UINT64_MAX,64,32,1,3', 'UINT64_C(0xffffffff),32,32,1,3'),
            ('conversion', 'c->vreg[11][0]=_r;', 'c->vreg[10][0]=_r;'),
        )
        for name, old, new in altered:
            with self.subTest(anchor=name):
                with self.assertRaises(RuntimeError):
                    P.patch_wonder_pendulum(STOCK.replace(old, new, 1))
        with self.assertRaises(RuntimeError):
            P.patch_wonder_pendulum(STOCK.replace(P.WONDER_PENDULUM_CONVERT, P.WONDER_PENDULUM_CONVERT * 2, 1))

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_existing_declarations_are_not_duplicated(self):
        for declaration in (P.WONDER_PENDULUM_NOTE_DECL, P.WONDER_PENDULUM_RESTORE_DECL):
            fixture = STOCK.replace(P.WONDER_PENDULUM_HEAD, declaration + P.WONDER_PENDULUM_HEAD)
            patched = P.patch_wonder_pendulum(fixture)
            self.assertEqual(patched.count(P.WONDER_PENDULUM_NOTE_DECL), 1)
            self.assertEqual(patched.count(P.WONDER_PENDULUM_RESTORE_DECL), 1)

    def test_fractional_phase_matches_course_clock(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory(prefix='wonder-pendulum-') as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(build_source(), encoding='utf-8')
            cmd = [cc, '-std=gnu11', '-O2', src, '-o', exe] + ([] if os.name == 'nt' else ['-lm'])
            build = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('PASS', run.stdout)
            print(run.stdout, end='')

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_stationary_regression_fails_with_old_helper(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory(prefix='wonder-pendulum-old-') as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(build_source(old_helper=True), encoding='utf-8')
            cmd = [cc, '-std=gnu11', '-O2', src, '-o', exe] + ([] if os.name == 'nt' else ['-lm'])
            build = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([exe], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('FAIL stopped', run.stderr)


if __name__ == '__main__':
    unittest.main()
