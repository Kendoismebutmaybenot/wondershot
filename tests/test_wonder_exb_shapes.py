"""EXB cast shapes above 60 FPS: multiplied StepRate and beat-synced frame offsets.

Compiles the real exb_step / exb_counter logic from host/nn_vi.c with
host/frame_whole.h. Covers:
- EnemyJugemuCloud: CastToInt(5 * StepRate()) carries whole units per expression.
- LastBoss BGM sync: CastFloatToInt(beatRatio * 30 + StepRate()) matches the
  60 FPS integer frame at every cap.
- KoopaRhythm BGM sync: CastFloatToInt(beatRatio * 60 + 2 * StepRate()) matches
  the 60 FPS integer frame at every cap.
Rates: 60, 90, 120, 144, 165, 240, mixed variable and uncapped 360/1000.
No game data is used.

  python -m unittest tests.test_wonder_exb_shapes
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

HARNESS = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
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

static uint32_t fb(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }
static float bf(uint32_t b) { float f; memcpy(&f, &b, 4); return f; }
static void put32(uint64_t at, uint32_t b) { memcpy(GP(at), &b, 4); }
static int32_t stock_cast(uint32_t bits) { return (int32_t)bf(bits); }

#define G_CTX 0x300
#define G_SLOT 0x318

static void set_board(uint64_t v) { memcpy(GP(G_SLOT), &v, 8); }

/* Build synthetic operations with dummy function IDs and parameter slots. */
enum { MOV = 2, ADD = 5, MUL = 7, CALL = 27, INT = 3, FLOAT = 5, SCRATCH = 2, CONSTANT = 3, INPUT = 6 };
static void op(uint64_t pos, unsigned code, unsigned type, unsigned source, unsigned dst, unsigned operand) {
    put32(pos, code | type << 8 | SCRATCH << 16 | source << 24);
    put32(pos + 4, dst | operand << 16);
}
static void call(uint64_t pos, unsigned type, unsigned dst) {
    put32(pos, CALL | type << 8 | dst << 16);
    put32(pos + 4, 42);
}
static void setup_jugemu(uint64_t start, unsigned literal) {
    op(start - 16, MOV, INT, 0, 0, literal);
    call(start - 8, FLOAT, 0);
    call(start, FLOAT, 4);
    op(start + 8, MUL, FLOAT, SCRATCH, 0, 4);
    call(start + 16, INT, 0);
}
static void setup_beat(uint64_t start, int extra) {
    op(start - 16, MOV, FLOAT, INPUT, 0, 12);
    op(start - 8, MUL, FLOAT, CONSTANT, 0, 8);
    call(start, FLOAT, 4);
    if (extra) op(start + 8, MUL, FLOAT, CONSTANT, 4, 16);
    op(start + (extra ? 16 : 8), ADD, FLOAT, SCRATCH, 0, 4);
    call(start + (extra ? 24 : 16), INT, 0);
}

static float step_for(int fps, int u) {
    if (fps == -1) {
        static const float mixed[] = {0.25f, 60.0f/144, 60.0f/240, 0.5f, 60.0f/360, 60.0f/1000, 1.0f, 60.0f/165};
        return mixed[u % (int)(sizeof mixed / sizeof *mixed)];
    }
    return 60.0f / (float)fps;
}
/* 60 FPS reference formula, evaluated with a whole 60 Hz step of 1. */
static int32_t fixed_beat_ref(float base, float coeff) {
    float want = base + coeff;
    return (int32_t)want;
}
static int test_jugemu(int fps, uint64_t board) {
    const uint64_t start = 0x600, at = 0x140, out = at + 4;
    setup_jugemu(start, 5);
    set_board(board);
    carry_on = fps != 60;
    double sum_step = 0, expected = 0;
    int total = 0, unhandled = 0;
    for (int u = 0; u < 120; u++) {
        float step = step_for(fps, u), five = 5.0f, result = five * step;
        sum_step += step;
        put32(at, fb(five));
        hos_exb_step_begin(out, G_CTX, start);
        put32(out, fb(step));
        hos_exb_step_end(fb(step));
        put32(at, fb(result));
        int64_t fixed = hos_exb_step_int(at, fb(result), start + 16);
        int got;
        if (fps == 60) {
            assert(fixed == -1);                 /* authentic 60 FPS path is stock */
            got = stock_cast(fb(result));
            assert(got == 5);
        } else {
            if (step < 1.0f && fixed < 0) unhandled++;
            got = fixed >= 0 ? (int)fixed : stock_cast(fb(result));
        }
        total += got;
    }
    expected = 5.0 * sum_step;
    if (unhandled) { printf("jugemu %d FPS: unhandled %d updates\n", fps, unhandled); return 1; }
    if (fabs((double)total - expected) > 1.01) {
        printf("jugemu %d FPS: total %d, expected %.2f\n", fps, total, expected);
        return 1;
    }
    if (fps == 60 && total != 600) { printf("jugemu 60 FPS: total %d != 600\n", total); return 1; }
    return 0;
}
static int test_beat(int fps, uint64_t board, int extra, float ratio_scale, float coeff) {
    const uint64_t start = extra ? 0x500 : 0x400;
    const uint64_t at = extra ? 0x120 : 0x100, out = at + 4;
    const uint64_t cast_pc = start + (extra ? 24 : 16);
    setup_beat(start, extra);
    set_board(board);
    carry_on = fps != 60;
    int bad_ref = 0, unhandled = 0;
    for (int u = 0; u < 240; u++) {
        float step = step_for(fps, u);
        /* Sweep the beat ratio over [0,1) with an irrational step. */
        double raw = (double)(u + 1) * 0.61803398875 + (double)((fps + 4) * 3 + extra);
        float ratio = (float)(raw - (long long)raw);
        float base = ratio * ratio_scale;
        float term = coeff * step;
        float result = base + term;
        put32(at, fb(base));
        hos_exb_step_begin(out, G_CTX, start);
        put32(out, fb(step));
        hos_exb_step_end(fb(step));
        put32(out, fb(term));
        put32(at, fb(result));
        int64_t fixed = hos_exb_step_int(at, fb(result), cast_pc);
        int32_t want = fixed_beat_ref(base, coeff);
        int32_t got;
        if (fps == 60) {
            assert(fixed == -1);
            got = stock_cast(fb(result));
        } else {
            if (step < 1.0f && fixed < 0) {
                if (unhandled < 2) printf("beat%s %d FPS u%d: rejected step=%g base=%g term=%g result=%g\n",
                                          extra ? "2" : "1", fps, u, step, base, term, result);
                unhandled++;
            }
            got = fixed >= 0 ? (int32_t)fixed : stock_cast(fb(result));
        }
        if (got != want) bad_ref++;
    }
    if (unhandled) { printf("beat%s %d FPS: unhandled %d updates\n", extra ? "2" : "1", fps, unhandled); return 1; }
    if (bad_ref) {
        printf("beat%s %d FPS: %d/240 frames differ from 60 FPS reference\n", extra ? "2" : "1", fps, bad_ref);
        return 1;
    }
    return 0;
}
int main(void) {
    memset(memory, 0, sizeof memory);
    static const int rates[] = {60, 90, 120, 144, 165, 240, -1, 360, 1000};
    int bad = 0;
    for (unsigned k = 0; k < sizeof rates / sizeof *rates; k++) {
        const int fps = rates[k];
        uint64_t board = 0x1000 + (uint64_t)k * 4;
        if (test_jugemu(fps, board)) bad = 1;
        if (test_beat(fps, board + 1, 0, 30.0f, 1.0f)) bad = 1;
        if (test_beat(fps, board + 2, 1, 60.0f, 2.0f)) bad = 1;
    }
    /* Same operations, unrelated constants: leave the stock cast alone. */
    carry_on = 1;
    setup_jugemu(0x600, 7);
    hos_exb_step_begin(0x144, G_CTX, 0x600);
    hos_exb_step_end(fb(0.25f));
    assert(hos_exb_step_int(0x140, fb(1.75f), 0x610) == -1);
    setup_beat(0x500, 1);
    put32(0x120, fb(10.0f));
    hos_exb_step_begin(0x124, G_CTX, 0x500);
    hos_exb_step_end(fb(0.25f));
    put32(0x124, fb(0.75f));
    assert(hos_exb_step_int(0x120, fb(10.75f), 0x518) == -1);
    if (!bad) puts("PASS: EXB multiplied steps and beat sync match 60 FPS at every rate");
    return bad;
}
'''


def host_functions():
    src = (ROOT / 'host' / 'nn_vi.c').read_text(encoding='utf-8')
    m = re.search(r'static FrameWhole exb_whole_state;.*?\nint64_t hos_exb_step_int\(.*?\n}\n', src, re.S)
    return m.group(0) if m else None


def compiler():
    env = os.environ.get('WONDER_TEST_CC')
    if env:
        return env
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    local = ROOT.parent / 'longshot-tools/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


class ExbShapeTests(unittest.TestCase):
    def test_shapes_at_all_rates(self):
        cc, host = compiler(), host_functions()
        if not cc or not host:
            self.skipTest('no C compiler' if not cc else 'no host functions')
        with tempfile.TemporaryDirectory(prefix='wonder-exb-shapes-') as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(HARNESS.replace('HOST', host), encoding='utf-8')
            cmd = [cc, '-std=gnu11', '-O1', '-I', str(ROOT / 'host'), src, '-o', exe]
            if os.name != 'nt':
                cmd.append('-lm')
            subprocess.run(cmd, check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            print(r.stdout)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()
