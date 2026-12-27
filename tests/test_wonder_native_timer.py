"""Native f_800fd8c0 60-frame countdown above 60 FPS.

f_800fd8c0 takes the whole-frame delta from f_800fdb60; when that is zero and
a player exists it falls back to (uint)step clamped to at least 1. At every cap
above 60 the raw step is under 1, is cut to 0 and clamped to 1, so the 60-frame
countdown expires after 60 render updates instead of 60 game frames (1 s).
The fix carries fractional updates when the clock record is missing/stalled and
does not add a fallback tick while the record has fractional progress (the
whole-frame delta path already counts its crossings).

Compiles the real host helper/wrapper from host/nn_vi.c (stock model before the
fix) and models the f_800fd8c0 countdown and f_800fdb60 clock at 60, 90, 120,
144, 165, 240, variable and uncapped 360/1000 FPS. No game data is used.

  python -m unittest tests.test_wonder_native_timer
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
import oot_patches as P  # noqa: E402

LIFTED_FALLBACK = r'''void f_800fd8c0(Ctx *__restrict A64_NOESC c) {
L_800fdb34:;
    uint64_t _b=2560ULL;
    uint32_t x8_=recomp_fp_to_int(recomp_load32(c,(x8_+16ULL)));
    if (fc_ && !fz_) { x0_ = _r; }
{ A64_POLL(c); goto L_800fd918; }
}
'''

HARNESS = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <assert.h>
typedef int SRWLOCK;
#define AcquireSRWLockExclusive(l) ((void)(l))
#define ReleaseSRWLockExclusive(l) ((void)(l))
static int fps_now;
@HELPER_HEADER@
static float current_step;
@LOAD_FUNCS@
@WRAPPER@
/* Guest layout mapped by the low-level readers above. */
static uint8_t timer_buf[0x200], objects[0x2000], hi[0x10000], mid[0x10000];
static uint32_t timer_last, timer_countdown;
static double clock_time;
static uint32_t clock_start;
static int clock_has_q = 1;
static uint8_t *guest_ptr(uint64_t a);
static void write32(uint64_t a, uint32_t v) { memcpy(guest_ptr(a), &v, 4); }
static void write64(uint64_t a, uint64_t v) { memcpy(guest_ptr(a), &v, 8); }
static uint8_t *guest_ptr(uint64_t a) {
    if (a >= 0x1000 && a < 0x1200) return timer_buf + (a - 0x1000);
    if (a >= 0x2000 && a < 0x4000) return objects + (a - 0x2000);
    if (a >= 0x83bb0000ULL && a < 0x83bc0000ULL) return hi + (a - 0x83bb0000ULL);
    if (a >= 0x83b30000ULL && a < 0x83b40000ULL) return mid + (a - 0x83b30000ULL);
    return 0;
}
static uint32_t recomp_load32(void *c, uint64_t a) { (void)c; uint32_t v = 0; uint8_t *p = guest_ptr(a); if (p) memcpy(&v, p, 4); return v; }
static uint64_t recomp_load64(void *c, uint64_t a) { (void)c; uint64_t v = 0; uint8_t *p = guest_ptr(a); if (p) memcpy(&v, p, 8); return v; }
static void setup_guests(void) {
    memset(timer_buf, 0, sizeof timer_buf);
    memset(objects, 0, sizeof objects);
    memset(hi, 0, sizeof hi);
    memset(mid, 0, sizeof mid);
    /* time object pointer at 0x83bb9a00 -> objects at 0x2000; step at +0x10 */
    write64(0x83bb9a00ULL, 0x2000);
    /* clock manager pointer at 0x83b30200 -> 0x2100; q array pointer at +0x48 -> 0x3000 */
    write64(0x83b30200ULL, 0x2100);
    if (clock_has_q) write64(0x2100 + 0x48, 0x3000); else write64(0x2100 + 0x48, 0);
    write32(0x1000 + 8, 0);       /* slot 0 */
    timer_last = 0; timer_countdown = 60;
    clock_time = 0.0; clock_start = 0;
}
static float step_for(int fps, int u) {
    if (fps == -1) {
        static const float mixed[] = {0.25f, 60.0f/144, 60.0f/240, 0.5f, 60.0f/360, 60.0f/1000, 1.0f, 60.0f/165};
        return mixed[u % 8];
    }
    return 60.0f / (float)fps;
}
/* Updated each update by the test, as the engine time object publishes it. */
@WRAPPER_READER@
/* f_800fdb60's integer delta from the per-slot double clock. */
static uint32_t clock_delta(void) {
    uint32_t bits32; memcpy(&bits32, &current_step, 4); write32(0x2000 + 0x10, bits32);
    if (!clock_has_q) return 0;
    double t = clock_time;
    uint64_t bits; memcpy(&bits, &t, 8); write64(0x3000, bits);
    write32(0x3008, clock_start);
    double diff = t - (double)clock_start;
    if (t <= (double)clock_start) diff = 0.0;
    uint32_t whole = (uint32_t)diff;
    uint32_t delta = whole >= timer_last ? whole - timer_last : 0;
    timer_last = whole;
    write32(0x1000, timer_last);
    return delta;
}
static int expires_after(int fps, double *elapsed_frames, int *updates) {
    setup_guests();
    fps_now = fps > 0 ? fps : 1000;   /* (the mixed-step test is a high-cap session) */
    double elapsed = 0.0;
    for (int u = 0; u < 200000; u++) {
        float step = step_for(fps, u);
        current_step = step;
        elapsed += step;
        if (clock_has_q) clock_time += (double)step;
        uint32_t delta = clock_delta();
        if (delta == 0) delta = hos_wonder_native_timer_fallback(0x1000);
        int32_t left = (int32_t)(timer_countdown - delta);
        if (left > 0) timer_countdown = (uint32_t)left;
        else {
            timer_countdown = 60;
            *elapsed_frames = elapsed;
            *updates = u + 1;
            return 1;
        }
    }
    return 0;
}
int main(void) {
    static const int rates[] = {60, 90, 120, 144, 165, 240, -1, 360, 1000};
    int bad = 0;
    for (int mode = 0; mode < 2; mode++) {
        clock_has_q = !mode;
        for (unsigned k = 0; k < sizeof rates / sizeof *rates; k++) {
            double frames = 0; int updates = 0;
            if (!expires_after(rates[k], &frames, &updates)) { printf("no expiry %d\n", rates[k]); bad = 1; continue; }
            double seconds = frames / 60.0;
            if (frames < 58.5 || frames > 61.5 || seconds < 0.97 || seconds > 1.03) {
                printf("%s %d FPS: expired after %d updates / %.2f game frames (%.3f s)\n",
                       mode ? "no-clock" : "clock", rates[k], updates, frames, seconds);
                bad = 1;
            }
        }
    }
    /* A stalled clock need not be stopped on an integer boundary. */
    clock_has_q = 1;
    setup_guests();
    fps_now = 240;
    current_step = 0.25f;
    clock_time = 0.25;
    clock_delta();
    unsigned total = 0;
    for (int i = 0; i < 241; i++) total += hos_wonder_native_timer_fallback(0x1000);
    if (total != 60) bad = 1;
    if (!bad) puts("PASS: f_800fd8c0 countdown lasts 60 game frames at every rate");
    return bad;
}
'''


def helper_header():
    p = ROOT / 'host' / 'wonder_fallback_timer.h'
    return '#include "wonder_fallback_timer.h"' if p.exists() else ''


def wrapper_text():
    src = (ROOT / 'host' / 'nn_vi.c').read_text(encoding='utf-8')
    m = re.search(r'uint32_t hos_wonder_native_timer_fallback\(uint64_t timer\) \{.*?\n\}\n', src, re.S)
    if not m or not (ROOT / 'host' / 'wonder_fallback_timer.h').exists():
        return 'uint32_t hos_wonder_native_timer_fallback(uint64_t timer) { ' \
               '(void)timer; uint32_t r = (uint32_t)current_step; if (r < 2) r = 1; return r; }\n'
    return ('static WonderFallbackCarry wonder_fallback_state;\nstatic SRWLOCK wonder_fallback_lock;\n'
            + m.group(0) + '\n')


def load_funcs():
    return ('static uint8_t *guest_ptr(uint64_t a);\n'
            'static uint32_t recomp_load32(void *c, uint64_t a);\n'
            'static uint64_t recomp_load64(void *c, uint64_t a);\n')


def compiler():
    env = os.environ.get('WONDER_TEST_CC')
    if env:
        return env
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    return None


class NativeTimerTests(unittest.TestCase):
    def test_countdown_lasts_one_second(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        src = HARNESS.replace('@HELPER_HEADER@', helper_header()).replace('@LOAD_FUNCS@', load_funcs())
        src = src.replace('@WRAPPER@', wrapper_text()).replace('@WRAPPER_READER@', '')
        with tempfile.TemporaryDirectory(prefix='wonder-native-timer-') as d:
            path, exe = Path(d) / 't.c', Path(d) / 't.exe'
            path.write_text(src, encoding='utf-8')
            cmd = [cc, '-std=gnu11', '-O2', '-I', str(ROOT / 'host'), str(path), '-o', str(exe)]
            if os.name != 'nt':
                cmd.append('-lm')
            subprocess.run(cmd, check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            print(r.stdout)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)

    def test_patch_shape_and_idempotence(self):
        fn = getattr(P, 'patch_wonder_native_timer', None)
        if fn is None:
            self.fail('native timer patch is missing')
        out, n = fn(LIFTED_FALLBACK)
        self.assertEqual(n, 1)
        self.assertIn('hos_wonder_native_timer_fallback(x19_)', out)
        self.assertEqual(fn(out), (out, 0))
        broken = LIFTED_FALLBACK.replace('_b=2560ULL', '_b=2559ULL')
        same, count = fn(broken)
        self.assertEqual(count, 0)
        self.assertEqual(same, broken)


if __name__ == '__main__':
    unittest.main(verbosity=2)
