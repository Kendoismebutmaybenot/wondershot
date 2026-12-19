"""Game-free regression tests for the Poplin-house TalkWindow countdown.

The lifted AINB TalkWindow update (f_8169b030) subtracts the truncated action
step from the wait count at +0x24.  Above 60 FPS the step is below 1 and the
truncation is 0, so the count never reaches zero and the dialogue never opens.
This fixture models that update and the enter reset, applies the real
nx2/wonder_talk_ticks.py patch to it, and compiles it with the real
host/wonder_actor_ticks.h carry helper.  Before the patch every cap above 60
stalls; after it each cap opens at the same elapsed game time as 60 FPS, while
the 60 FPS path keeps the stock conversion.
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
import wonder_talk_ticks as T  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

FIXTURE = r'''#include "a64.h"
#include "wonder_actor_ticks.h"
#include <string.h>

static uint8_t mem[0x400];
static uint32_t recomp_load32(Ctx *c, uint64_t p) {
    (void)c; uint32_t v; memcpy(&v, mem + p, 4); return v;
}
static uint64_t recomp_load64(Ctx *c, uint64_t p) {
    (void)c; uint64_t v; memcpy(&v, mem + p, 8); return v;
}
static uint8_t recomp_load8(Ctx *c, uint64_t p) {
    (void)c; return mem[p];
}
static void recomp_store32(Ctx *c, uint64_t p, uint32_t v) {
    (void)c; memcpy(mem + p, &v, 4);
}
static void recomp_store8(Ctx *c, uint64_t p, uint8_t v) {
    (void)c; mem[p] = v;
}
static void a64_vset64(uint64_t *d, uint64_t v) { d[0] = v; }
static uint64_t recomp_fp_to_int(uint64_t bits, unsigned fp, unsigned ib, unsigned s,
                                 unsigned mode, uint64_t fpcr, uint64_t *fpsr) {
    (void)fp; (void)ib; (void)s; (void)mode; (void)fpcr; (void)fpsr;
    float f; memcpy(&f, &bits, 4);
    int32_t i = (int32_t)f;
    return (uint64_t)(uint32_t)i;
}
static WonderActorTicks clocks;
static int timed_on;
void hos_wonder_actor_ticks_reset(uint64_t node, uint32_t kind) {
    wonder_actor_ticks_reset(&clocks, node, kind);
}
uint32_t hos_wonder_actor_ticks(uint64_t node, uint32_t kind, uint32_t bits, uint32_t stock) {
    float step; memcpy(&step, &bits, 4);
    return wonder_actor_ticks(&clocks, node, kind, step, stock, timed_on);
}

void f_8169ae30(Ctx *__restrict A64_NOESC c) {
    uint64_t self = c->x[0];
    c->x[19] = self;
    recomp_store8(c, self + 32, 0);
    recomp_store8(c, self + 34, 0);
    c->x[8] = recomp_load32(c, self + 40);
L_8169afb8:;
    recomp_store32(c,c->x[19] + 36,c->x[8]);
    recomp_store8(c, self + 34, 1);
}

void f_8169b030(Ctx *__restrict A64_NOESC c) {
    c->x[19] = c->x[0];
    uint64_t self = c->x[19];
    if (recomp_load8(c, self + 32) & 1) return;
    if (recomp_load8(c, self + 34) != 1 || recomp_load32(c, self + 36) < 1)
        goto L_8169b0cc;
    c->x[8] = recomp_load32(c, self + 36);
    { { uint64_t _v=recomp_load32(c, (c->x[1]+8ULL)); a64_vset64(c->vreg[0],_v); } }
    { uint64_t _r = 0; c->x[20] = _r; }
    c->x[9]=recomp_fp_to_int(c->vreg[0][0]&UINT64_C(0xffffffff),32,32,1,3,c->fpcr,&c->fpsr);
    { uint64_t _a=c->x[8],_b=((uint64_t)(uint32_t)(((uint32_t)(c->x[9])) << 0)),_r=_a-_b; _r&=0xFFFFFFFFULL; c->x[8]=_r; }
    recomp_store32(c,c->x[19] + 36,c->x[8]);
    goto L_8169b0d0;
L_8169b0cc:;
    c->x[20] = 0x1ULL;
    c->x[20] &= 0xFFFFFFFFULL;
L_8169b0d0:;
    if (c->x[20] == 1) {
        recomp_store8(c, self + 32, 1);
        c->x[0] = 1;
    } else {
        c->x[0] = 0;
    }
}
'''

MAIN = r'''
#include <assert.h>
#include <stdio.h>
#define NODE 0x100ULL
#define STEPCTX 0x200ULL
static int open_after(int fps, int count, int limit) {
    memset(mem, 0, sizeof mem);
    memset(&clocks, 0, sizeof clocks);
    timed_on = fps > 60;
    uint64_t node = NODE;
    mem[node + 34] = 1;                  /* countdown enabled */
    uint32_t initial = (uint32_t)count;
    memcpy(mem + node + 40, &initial, 4);
    float step = 60.0f / (float)fps;
    memcpy(mem + STEPCTX + 8, &step, 4);
    Ctx c = {0};
    c.x[0] = node;
    c.x[1] = STEPCTX;
    f_8169ae30(&c);
    for (int i = 1; i <= limit; i++) {
        c.x[0] = node;
        c.x[1] = STEPCTX;
        f_8169b030(&c);
        if (c.x[0] == 1) return i;
    }
    return 0;
}
static void check_reentry(void) {
    memset(mem, 0, sizeof mem);
    memset(&clocks, 0, sizeof clocks);
    timed_on = 1;
    Ctx c = {0};
    recomp_store32(&c, NODE + 40, 1);
    float step = 0.5f;
    memcpy(mem + STEPCTX + 8, &step, 4);
    /* Cancel a half-finished wait, then reuse the action for another window. */
    for (int pass = 0; pass < 2; ++pass) {
        c.x[0] = NODE; c.x[1] = STEPCTX;
        f_8169ae30(&c);
        f_8169b030(&c);
        assert(recomp_load32(&c, NODE + 36) == 1);
    }
    c.x[0] = NODE;
    f_8169b030(&c);
    assert(recomp_load32(&c, NODE + 36) == 0);
    c.x[0] = NODE;
    f_8169b030(&c);
    assert(c.x[0] == 1);
}
static int jitter_centiseconds(void) {
    memset(mem, 0, sizeof mem);
    memset(&clocks, 0, sizeof clocks);
    timed_on = 1;
    uint64_t node = NODE;
    mem[node + 34] = 1;
    uint32_t initial = 40;
    memcpy(mem + node + 40, &initial, 4);
    Ctx c = {0};
    c.x[0] = node; c.x[1] = STEPCTX;
    f_8169ae30(&c);
    const float steps[] = {60.0f / 90, 60.0f / 137, 60.0f / 240, 60.0f / 120, 60.0f / 165};
    double elapsed = 0;
    for (int i = 0; i < 400; i++) {
        float step = steps[i % 5];
        memcpy(mem + STEPCTX + 8, &step, 4);
        c.x[0] = node; c.x[1] = STEPCTX;
        f_8169b030(&c);
        elapsed += step;
        if (c.x[0] == 1) return (int)(elapsed * 100.0 + 0.5);
    }
    return -1;
}
static int paused_keeps_count(void) {
    memset(mem, 0, sizeof mem);
    memset(&clocks, 0, sizeof clocks);
    timed_on = 1;
    uint64_t node = NODE;
    mem[node + 34] = 1;
    uint32_t initial = 5;
    memcpy(mem + node + 40, &initial, 4);
    Ctx c = {0};
    c.x[0] = node; c.x[1] = STEPCTX;
    f_8169ae30(&c);
    float step = 0.5f;
    memcpy(mem + STEPCTX + 8, &step, 4);
    c.x[0] = node; f_8169b030(&c);
    uint32_t count;
    memcpy(&count, mem + node + 36, 4);
    if (count != 5) return 1;
    step = 0;
    memcpy(mem + STEPCTX + 8, &step, 4);
    for (int i = 0; i < 20; i++) {
        c.x[0] = node; c.x[1] = STEPCTX; f_8169b030(&c);
        if (c.x[0] == 1) return 2;
    }
    memcpy(&count, mem + node + 36, 4);
    if (count != 5) return 3;
    step = 0.5f;
    memcpy(mem + STEPCTX + 8, &step, 4);
    for (int i = 0; i < 20; i++) {
        c.x[0] = node; c.x[1] = STEPCTX; f_8169b030(&c);
        if (c.x[0] == 1) return 0;
    }
    return 4;
}
int main(void) {
    const int rates[] = {60, 90, 120, 137, 240};
#ifdef BEFORE
    assert(open_after(60, 60, 200) == 61);
    for (int i = 1; i < 5; i++) {
        int f = open_after(rates[i], 60, rates[i] * 3);
        printf("before %d FPS: %s\n", rates[i], f ? "opened" : "stalled");
        assert(f == 0);
    }
    assert(jitter_centiseconds() == -1);        /* (every fractional step truncates to zero) */
#else
    int base = open_after(60, 60, 200);
    assert(base == 61);
    for (int i = 1; i < 5; i++) {
        int f = open_after(rates[i], 60, rates[i] * 2);
        printf("after %d FPS: open at frame %d (%.4f s)\n", rates[i], f, (double)f / rates[i]);
        assert(f > 0);
        /* Same elapsed 60 Hz wait as stock, within one update of frame granularity. */
        double base_s = (double)base / 60.0;
        double now_s = (double)f / rates[i];
        assert(now_s > base_s - 0.02 && now_s < base_s + 0.02);
    }
    int jitter = jitter_centiseconds();
    printf("after jitter: open at %.2f game frames\n", jitter / 100.0);
    assert(jitter >= 3950 && jitter <= 4150);   /* 40-tick wait plus at most one update */
    assert(paused_keeps_count() == 0);          /* pause holds the count; resume advances it */
    check_reentry();
#endif
    return 0;
}
'''


class TalkTicksTests(unittest.TestCase):
    def test_patch_shape_and_idempotence(self):
        patched = T.patch(FIXTURE)
        self.assertEqual(patched.count(T.MARK), 1)
        self.assertEqual(T.patch(patched), patched)
        self.assertIn("WONDER_TALK_TICK_RESET_ENTER", patched)
        self.assertIn("WONDER_TALK_TICK_RESET_DONE", patched)
        with self.assertRaises(ValueError):
            T.patch(FIXTURE.replace("L_8169afb8:;", "L_other:;"))
        with self.assertRaises(ValueError):
            T.patch(FIXTURE.replace("L_8169b0cc:;", "L_other:;"))
        with self.assertRaises(ValueError):
            T.patch(FIXTURE.replace(T.CAST, ""))
        with self.assertRaises(ValueError):
            T.patch(FIXTURE + FIXTURE)

    @unittest.skipUnless(CC, "requires a C compiler")
    def test_before_stalls_after_progresses(self):
        with tempfile.TemporaryDirectory(prefix="talk-ticks-") as tmp:
            tmp = Path(tmp)
            (tmp / "a64.h").write_text(
                "#pragma once\n#include <stdint.h>\n#define A64_NOESC\n"
                "typedef struct { uint64_t x[32], vreg[32][2], fpcr, fpsr; } Ctx;\n",
                encoding="utf-8")
            for name, source, define in (
                ("before", FIXTURE + MAIN, "-DBEFORE"),
                ("after", T.patch(FIXTURE) + MAIN, ""),
            ):
                src = tmp / f"{name}.c"
                exe = tmp / f"{name}.exe"
                src.write_text(source, encoding="utf-8")
                cmd = [CC, "-std=c11", "-O2", define, "-I", str(tmp), "-I", str(ROOT / "host"),
                       str(src), "-o", str(exe)]
                cmd = [x for x in cmd if x]
                subprocess.run(cmd, check=True)
                run = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
                print(run.stdout, end="")


if __name__ == "__main__":
    unittest.main(verbosity=2)
