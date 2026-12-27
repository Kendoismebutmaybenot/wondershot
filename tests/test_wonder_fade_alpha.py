"""Alpha fades above 60 FPS: the fade timer must not be truncated to an integer.

The game's fade controllers (f_801ff070/f_801ff230/f_813a1930 and the two
actor fade paths in f_800ad1e0/f_80157740) advance a float timer by the frame
step and compute the model's alpha byte from int(rate * elapsed). Above 60 FPS
the integer cast quantizes the fade to 60 Hz and floor(timer) ends it before
alpha reaches its endpoint. nx2/oot_patches.py substitutes a host helper for
the controller math (keeping ceil(timer) in the remaining-frames field) and
loads the raw float timer in the two actor fade paths.

This test patches and compiles the real lifted arithmetic shape (with small
stand-ins for the AArch64 helpers) and the real host helper extracted from
host/nn_vi.c. No game data is used.

  python -m unittest tests.test_wonder_fade_alpha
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

FIXTURE = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#define A64_NOESC
#include "a64.h"
static uint32_t recomp_load32(Ctx *c, uint64_t p) { (void)c; uint32_t v; memcpy(&v, (void*)p, 4); return v; }
static void recomp_store32(Ctx *c, uint64_t p, uint32_t v) { (void)c; memcpy((void*)p, &v, 4); }
static void recomp_store8(Ctx *c, uint64_t p, uint8_t v) { (void)c; *(uint8_t*)p = v; }
static void a64_vset64(uint64_t *d, uint64_t v) { d[0] = v; d[1] = 0; }
static uint64_t recomp_fp_to_int(uint64_t bits, unsigned fp, unsigned ib, unsigned s,
                                 unsigned mode, uint64_t fpcr, uint64_t *fpsr) {
    (void)fp; (void)ib; (void)s; (void)mode; (void)fpcr; (void)fpsr;
    float f; uint32_t b = (uint32_t)bits; memcpy(&f, &b, 4); return (uint32_t)(int32_t)f;
}
static uint64_t recomp_fixed_to_fp(uint64_t v, unsigned fp, unsigned ib, unsigned s,
                                   unsigned mode, uint64_t fpcr, uint64_t *fpsr) {
    (void)fp; (void)ib; (void)s; (void)mode; (void)fpcr; (void)fpsr;
    float f = (float)(int32_t)(uint32_t)v; uint32_t b; memcpy(&b, &f, 4); return b;
}
static uint64_t a64_fpx_mul32_fma32(Ctx *c, uint64_t a, uint64_t b, uint64_t z) {
    (void)c; (void)z; float x, y; uint32_t xb = (uint32_t)a, yb = (uint32_t)b;
    memcpy(&x, &xb, 4); memcpy(&y, &yb, 4); float r = x * y; uint32_t rb; memcpy(&rb, &r, 4); return rb;
}
static int fps_now;
/* FADE_HELPER */
struct FadeObj { uint8_t pad56[56]; uint32_t field56; float rate; float pad64; float timer; };
static void f_801ff070(Ctx *__restrict A64_NOESC c) {
    uint64_t obj = c->x[19];
    uint32_t prev = recomp_load32(c, obj + 56);
    if (!((int32_t)prev > 0)) return;
    c->vreg[0][0] = recomp_load32(c,(c->x[19]+68ULL));
    c->x[8]=recomp_fp_to_int(c->vreg[0][0]&UINT64_C(0xffffffff),32,32,1,3,c->fpcr,&c->fpsr);
    recomp_store32(c,c->x[19] + 56,c->x[8]);
    uint32_t frames = recomp_fixed_to_fp(c->x[8],32,32,0,0,c->fpcr,&c->fpsr); a64_vset64(c->vreg[1],0);
    uint32_t value = a64_fpx_mul32_fma32(c, recomp_load32(c,obj+60), frames, 0);
    recomp_store8(c, c->x[1]+89, ~(int)recomp_fp_to_int(value,32,32,1,3,0,&c->fpsr));
}
static float step_for(int fps, int u) {
    if (fps == -1) {
        static const float mixed[] = {0.25f, 60.0f/144, 60.0f/240, 0.5f, 60.0f/360, 60.0f/1000, 1.0f, 60.0f/165};
        return mixed[u % 8];
    }
    return 60.0f / (float)fps;
}
int main(void) {
    static const int rates[] = {60, 90, 120, 144, 165, 240, -1, 360, 1000};
    int bad = 0;
    for (unsigned k = 0; k < sizeof rates / sizeof *rates; k++) {
        const int fps = rates[k];
        fps_now = fps < 0 ? 1000 : fps;
        if (fps == 60 && (hos_wonder_fade_frames(0x3fc00000u) != 1 ||
                          hos_wonder_fade_value(0x3fc00000u) != 0x3f800000u)) bad = 1;
        const float duration = 60.0f;
        struct FadeObj obj = { .field56 = 60, .rate = 255.0f / duration, .timer = duration };
        uint8_t model[128]; memset(model, 0, sizeof model);
        Ctx c = {0}; c.x[19] = (uint64_t)&obj; c.x[1] = (uint64_t)model;
        int mismatch = 0, incomplete = 0, active = 0, stopped = 0;
        float elapsed_after = 0;
        for (int u = 0; u < 100000 && !stopped; u++) {
            float step = step_for(fps, u);
            obj.timer -= step;
            uint32_t prev = obj.field56;
            f_801ff070(&c);
            if ((int32_t)prev > 0) {
                active++;
                float elapsed = obj.timer > 0.0f ? obj.timer : 0.0f;
                uint8_t expected = (uint8_t)~((int)(obj.rate * elapsed));
                if (model[89] != expected) mismatch++;
                if (obj.timer <= 0.0f) {
                    elapsed_after = obj.timer;
                    if (model[89] != 255 || obj.field56 != 0) incomplete++;
                    stopped = 1;
                }
            } else {
                stopped = 1;
            }
        }
        if (mismatch || !active || !stopped || incomplete) {
            printf("%d FPS: mismatch=%d active=%d stopped=%d incomplete=%d timer_after=%g alpha=%u\n",
                   fps, mismatch, active, stopped, incomplete, elapsed_after, model[89]);
            bad = 1;
        } else if (fps == 60 && active != 60) {
            printf("60 FPS: active %d != 60\n", active);
            bad = 1;
        }
    }
    if (!bad) puts("PASS: fade alpha follows the fractional timer at every rate and reaches its endpoint");
    return bad;
}
'''

def shape_fixture():
    body = FIXTURE[FIXTURE.index("void f_801ff070"):FIXTURE.index("static float step_for")]
    out = [body.replace("801ff070", name) for name in ("801ff070", "801ff230", "813a1930")]
    for name, timer, state in (("800ad1e0", 544, 536), ("80157740", 1660, 1656)):
        actor = body.replace("801ff070", name).replace("c->x[19]", "x19_").replace("c->x[8]", "x8_")
        actor = actor.replace("+68ULL", f"+{timer}ULL").replace("+ 56,", f"+ {state},")
        out.append(actor.replace("uint32_t value =", "frames = recomp_fixed_to_fp(x8_,32,32,0,1,c->fpcr,&c->fpsr); a64_vset64(c->vreg[1],0); uint32_t value ="))
    return "".join(out)


def compiler():
    env = os.environ.get('WONDER_TEST_CC')
    if env:
        return env
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    return None


def fade_helper():
    src = (ROOT / 'host' / 'nn_vi.c').read_text(encoding='utf-8')
    m = re.search(r'uint32_t hos_wonder_fade_frames\(uint32_t timer_bits\) \{.*?\n\}\n'
                  r'uint32_t hos_wonder_fade_value\(uint32_t timer_bits\) \{.*?\n\}\n', src, re.S)
    return m.group(0) if m else ''


class FadeAlphaTests(unittest.TestCase):
    def test_fade_uses_fractional_timer(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        patched, _, _ = P.patch_file(FIXTURE, "code_test.c")
        helper = fade_helper()
        patched = patched.replace('/* FADE_HELPER */', helper)
        with tempfile.TemporaryDirectory(prefix='wonder-fade-') as d:
            src, exe = Path(d) / 't.c', Path(d) / 't.exe'
            (Path(d) / 'a64.h').write_text(
                "#pragma once\n#include <stdint.h>\n"
                "typedef struct { uint64_t x[32], vreg[32][2], fpcr, fpsr; } Ctx;\n", encoding='utf-8')
            src.write_text(patched, encoding='utf-8')
            cmd = [cc, '-std=gnu11', '-O2', '-I', d, str(src), '-o', str(exe)]
            if os.name != 'nt':
                cmd.append('-lm')
            subprocess.run(cmd, check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            print(r.stdout)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)

    def test_patch_shape_and_idempotence(self):
        fn = getattr(P, 'patch_wonder_fade_alpha', None)
        if fn is None:
            self.fail('fade patch is missing')
        out, n = fn(shape_fixture())
        self.assertEqual(n, 12)
        self.assertEqual(fn(out), (out, 0))
        self.assertEqual(out.count('fractional fade timer'), 5)
        broken = shape_fixture().replace('recomp_fixed_to_fp(x8_,32,32,0,1', 'recomp_fixed_to_fp(x8_,32,32,0,2', 1)
        changed, count = fn(broken)
        self.assertEqual(count, 9)
        self.assertIn('recomp_fixed_to_fp(x8_,32,32,0,2', changed)


if __name__ == '__main__':
    unittest.main(verbosity=2)
