"""Exercise the recorder wrapper with a synthetic zero-delay output and real actor clock."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_lockon_ticks as lock

CC = os.getenv("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

PRE = r"""
#include "wonder_actor_ticks.h"
#include <assert.h>
#include <string.h>
#define A64_NOESC
typedef struct { uint64_t x[32]; } Ctx;
static WonderActorTicks clocks;
static unsigned char mem[2048];
#define ACCESS(n) \
static uint##n##_t recomp_load##n(Ctx *c, unsigned a) { \
    uint##n##_t v; memcpy(&v, mem+a, sizeof v); return v; } \
static void recomp_store##n(Ctx *c, unsigned a, uint##n##_t v) { \
    memcpy(mem+a, &v, sizeof v); }
ACCESS(32)
ACCESS(64)
void hos_wonder_actor_ticks_reset(uint64_t n, uint32_t k) {
    wonder_actor_ticks_reset(&clocks, n, k);
}
uint32_t hos_wonder_actor_ticks(uint64_t n, uint32_t k, uint32_t bits, uint32_t stock) {
    float step;
    memcpy(&step, &bits, 4);
    return wonder_actor_ticks(&clocks, n, k, step, stock, 1);
}
static unsigned position;
void f_815dd710(Ctx *c) {
    unsigned step = recomp_load32(c, c->x[1]+8);
    assert(step == 0 || step == 0x3f800000);
    unsigned out = recomp_load64(c, c->x[0]+64) & ~3u;
    for (int i = 0; i < 3; i++)
        recomp_store32(c, out+4*i, step ? position+i : 0);
}
"""
CALLERS = """
void f_815dd6d0(Ctx *__restrict A64_NOESC c) {
""" + lock.ENTER + """
}
void f_815dd780(Ctx *__restrict A64_NOESC c) {
""" + lock.UPDATE + """
}
"""
MAIN = r"""
int main(void) {
    Ctx ctx = {0}, *c = &ctx;
    int rates[] = {60,120,137,180};
    c->x[1] = 128;
    for (int i = 0; i < 4; i++) {
        int fps = rates[i];
        float step = 60.f/fps;
        memcpy(mem+136, &step, 4);
        for (int pass = 0; pass < 3; pass++)
            for (int frame = 0; frame <= fps+1; frame++)
                for (int node = 256; node <= 512; node += 256) {
                    c->x[0] = node;
                    recomp_store64(c, node+64, node+129);
                    position = node + pass*100 + (node == 256 ? frame*60/fps : 0);
                    if (!frame) f_815dd6d0(c); else f_815dd780(c);
                    assert(!memcmp(mem+136, &step, 4));
                    for (int k = 0; k < 3; k++)
                        assert(recomp_load32(c, node+128+4*k) == position+k);
                }
    }
}
"""


class RecorderTest(unittest.TestCase):
    def test_sites(self):
        patched = lock.patch(CALLERS)
        self.assertEqual(lock.patch(patched), patched)
        for site in (lock.ENTER, lock.UPDATE):
            with self.assertRaises(ValueError):
                lock.patch(CALLERS.replace(site, ""))

    @unittest.skipUnless(CC, "requires a C compiler")
    def test_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "aim.c"
            src.write_text(PRE + lock.patch(CALLERS) + MAIN)
            exe = src.with_suffix(".exe")
            subprocess.run([CC, "-O2", "-I", str(ROOT / "host"), str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
