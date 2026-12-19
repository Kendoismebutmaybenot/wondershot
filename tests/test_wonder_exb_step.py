"""A logic graph's frame counter, counter += CastToInt(StepRate()), must count above 60 FPS (issue #37, Roy's Showdown).

Compiles host/nn_vi.c's hos_exb_step_begin / _end / _int (what the patched StepRate and CastToInt( Int, Float ) call) with
host/frame_whole.h and runs the ship's fade-out expression (BossRoyDVShip.root: MaxFrame 26) at 60-240 FPS. Without the fix
the step (0.25 at 240) is cut to 0 and IsEnd never comes; with it the fade ends after 26 frames of 60 Hz time.

  python -m unittest tests.test_wonder_exb_step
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

# (the two natives as the lift writes them)
LIFTED = '''#include "a64.h"
void f_82445000(Ctx *__restrict A64_NOESC c) {
    { { uint64_t _v=recomp_load32(c,(c->x[0]+0ULL)); a64_vset64(c->vreg[0],_v); } }
    c->x[8]=recomp_fp_to_int(c->vreg[0][0]&UINT64_C(0xffffffff),32,32,1,3,c->fpcr,&c->fpsr);
    recomp_store32(c,c->x[0] + 0,c->x[8]);
return;
}
void f_82449730(Ctx *__restrict A64_NOESC c) {
    c->x[8]=recomp_load64(c,c->x[8] + 48);
    { { uint64_t _v=0; memcpy(&_v,&c->vreg[0][0],4); recomp_store32(c,(c->x[19]+0ULL),_v); } }
return;
}
'''


def host_functions():
    src = (ROOT / 'host' / 'nn_vi.c').read_text(encoding='utf-8')
    m = re.search(r'static FrameWhole exb_whole_state;.*?\nint64_t hos_exb_step_int\(.*?\n}\n', src, re.S)
    return m.group(0) if m else None


HARNESS = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <assert.h>
#include "frame_whole.h"
typedef int SRWLOCK;
#define AcquireSRWLockExclusive(l) ((void)(l))
#define ReleaseSRWLockExclusive(l) ((void)(l))
static SRWLOCK frame_whole_lock;
static int carry_on;
static int carry_fractions(void) { return carry_on; }
static void whole_seen(uint32_t a, uint32_t t, uint32_t w, int c) { (void)a; (void)t; (void)w; (void)c; }
static unsigned char memory[8192];
#define GP(x) (memory + (x))
HOST
/* Element_Expression of BossRoyDVShip.root (expr 1): the updates until IsEnd, or -1 after 4 s. Two ships at once (a, b). */
static int fade_updates(int fps, int fixed) {
    carry_on = fps != 60;   /* (the frames' own time is the step above 60) */
    float step = 60.0f / fps;
    uint32_t bits; memcpy(&bits, &step, 4);
    int counter[2] = {0, 0};
    uint64_t scratch = 0x1000, ctx[2] = {0x2000, 0x3000};
    for (int u = 1; u <= fps * 4; u++) {
        for (int s = 0; s < 2; s++) {
            hos_exb_step_begin(scratch, ctx[s], 0);            /* StepRate( Float ) */
            hos_exb_step_end(bits);
            int64_t w = fixed ? hos_exb_step_int(scratch, bits, 0) : -1;   /* CastToInt( Int, Float ) */
            counter[s] += w >= 0 ? (int)w : (int)step;
        }
        if (counter[0] >= 26 && counter[1] >= 26) return u;
    }
    return -1;
}
/* ObjectBlockLiftUpdateBlockNum's EXB expression casts StepRate() directly to an integer, then subtracts that
   integer from a blackboard frame counter outside the expression. Fine at 60, stock truncation gives zero every
   frame above 60; the carried whole frames must still decrement at the 60 Hz rate through an integer subtract. */
static int block_updates(int fps, int fixed, int start_count) {
    carry_on = fps != 60;
    float step = 60.0f / fps;
    uint32_t bits; memcpy(&bits, &step, 4);
    const uint64_t scratch = 0x1000 + (uint64_t)fps * 16, ctx = 0x4000 + (uint64_t)fps * 16;
    int count = start_count;
    for (int u = 1; u <= fps * 5; u++) {
        hos_exb_step_begin(scratch, ctx, 0);              /* StepRate( Float ) */
        hos_exb_step_end(bits);
        int64_t w = fixed ? hos_exb_step_int(scratch, bits, 0) : -1;   /* CastFloatToInt( Int, Float ) */
        count -= w >= 0 ? (int)w : (int)step;
        if (count <= 0) return u;
    }
    return -1;
}
/* Build just the EXB instructions around the cast. Four counters share one scratch address. */
static int tick(int pc, int n, int fps, int down, int scaled, int timestamp) {
    unsigned char *call = GP(pc), *op = call + (scaled ? 16 : 8);
    memcpy(call - 16, timestamp ? "\x02\x03\x02\x06" : "\x1b\x03\0\0", 4);
    if (timestamp) memcpy(call - 8, "\x1b\x05", 2);  /* CastIntToFloat before StepRate */
    if (scaled) {
        memcpy(call - 16, "\x02\x03\x02\0\x0c\0\x01\0", 8);
        memcpy(call + 8, "\x07\x05\x02\x02\x0c\0\x10\0", 8);
    }
    op[0] = down ? 6 : 5;
    op[1] = 5;
    op[2] = op[3] = 2;
    op[4] = op[10] = scaled ? 8 : 0;
    op[6] = op[4] + 4;
    float step = 60.f / fps, result = n + (down ? -step : step);
    uint32_t bits;
    memcpy(&bits, &step, 4);
    hos_exb_step_begin(100 + (scaled ? 8 : 4), 32, pc);
    hos_exb_step_end(bits);
    memcpy(&bits, &result, 4);
    int64_t fixed = hos_exb_step_int(100, bits, pc + (scaled ? 24 : 16));
    /* The int-store + CastIntToFloat predecessor (EnemyRaceHanachanBody's absolute timestamp shape) stays stock:
       its owner is SetS32ToBlackboard WinAnimeStartFrame from GetCourseTotalFrameNotMerge, not a feedback countdown. */
    if (timestamp || fps == 60 || !carry_on) assert(fixed == -1);
    return fixed < 0 ? (int)result : (int)fixed;
}
static void test_counters(void) {
    int rates[] = {60, 120, 137, 240};
    for (int i = 0; i < 4; i++) {
        int fps = rates[i], a = 0, b = 0, boost = 10, lock = 30;
        carry_on = fps != 60;
        for (int j = 1; j <= fps; j++) {
            a = tick(128, a, fps, 0, 0, 0);
            b = tick(192, b, fps, 0, 0, 0);
            if (boost) boost = tick(256, boost, fps, 1, 1, 0);
            if (lock) lock = tick(320, lock, fps, 1, 0, 0);
            assert(a == b && a == j * 60 / fps);
            assert(boost == (a < 10 ? 10 - a : 0));
            assert(lock == (a < 30 ? 30 - a : 0));
            assert(tick(384, 100, fps, 1, 0, 1) == 99);
        }
    }
    assert(tick(448, 5, 240, 1, 0, 0) == 5);
    for (int i = 0; i < 3; ++i) assert(tick(448, 10, 240, 1, 0, 0) == 10);
    assert(tick(448, 10, 240, 1, 0, 0) == 9);
    carry_on = 0;
    assert(tick(448, 9, 240, 1, 0, 0) == 8);
}

int main(void) {
    test_counters();
    assert(fade_updates(60, 0) == 26);
    assert(fade_updates(240, 0) == -1);                  /* the bug: the fade never ends */
    /* Direct CastFloatToInt(StepRate()) followed by an integer subtract (block lift): the stock cast stalls above 60. */
    assert(block_updates(60, 0, 30) == 30);
    assert(block_updates(120, 0, 30) == -1);
    assert(block_updates(240, 0, 30) == -1);
    int rates[] = {60, 75, 90, 120, 137, 144, 165, 240};
    for (int i = 0; i < 8; i++) {
        int u = fade_updates(rates[i], 1);
        double ms = 1000.0 * u / rates[i];
        printf("%d FPS: fade ends after %d updates (%.0f ms)\n", rates[i], u, ms);
        assert(u > 0 && ms > 420 && ms < 450);           /* 26 frames of 60 Hz: 433 ms */
        int b = block_updates(rates[i], 1, 100);
        double bms = 1000.0 * b / rates[i];
        printf("%d FPS: block lift subtracts 100 frames in %d updates (%.0f ms)\n", rates[i], b, bms);
        assert(b > 0 && bms > 1650 && bms < 1685);       /* 100 frames of 60 Hz: 1667 ms */
    }
    /* any other cast is the game's own */
    hos_exb_step_begin(0x1000, 0x2000, 0); float half = 0.5f; uint32_t hb; memcpy(&hb, &half, 4); hos_exb_step_end(hb);
    assert(hos_exb_step_int(0x1004, hb, 0) == -1);
    hos_exb_step_begin(0x1000, 0x2000, 0); float quarter = 0.25f; memcpy(&hb, &quarter, 4); hos_exb_step_end(hb);
    assert(hos_exb_step_int(0x1000, hb ^ 0x80000000u, 0) == -1);   /* a cast of different float bits is not StepRate */
    puts("PASS: fade/block lift stuck above 60 without the fix; 60 Hz time kept at 60-240 FPS with it");
}
'''


def compiler():
    env = os.environ.get('WONDER_TEST_CC')
    if env:
        return env
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    local = ROOT.parent / 'longshot-tools/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


class ExbStepTests(unittest.TestCase):
    def test_patch_applies_once(self):
        out, n = P.patch_exb_step_cast(LIFTED)
        self.assertEqual(n, 2)
        self.assertIn('hos_exb_step_begin(c->x[0], c->x[1], c->x[30] == 0x8004bef4ULL', out)
        self.assertIn('hos_exb_step_end((uint32_t)_v);', out)
        self.assertIn('hos_exb_step_int(c->x[0]', out)
        self.assertEqual(out.count('extern int64_t hos_exb_step_int'), 1)
        self.assertEqual(P.patch_exb_step_cast(out), (out, 0))

    def test_changed_function_left_alone(self):
        changed = LIFTED.replace('32,32,1,3', '32,32,1,2', 1)
        out, n = P.patch_exb_step_cast(changed)
        self.assertEqual(n, 1)
        self.assertNotIn('hos_exb_step_int(c->x[0]', out)

    def test_fade_ends_above_60(self):
        cc, host = compiler(), host_functions()
        if not cc or not host:
            self.skipTest('no C compiler' if not cc else 'no host functions')
        with tempfile.TemporaryDirectory() as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(HARNESS.replace('HOST', host), encoding='utf-8')
            subprocess.run([cc, '-std=gnu11', '-O1', '-I', str(ROOT / 'host'), src, '-o', exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()
