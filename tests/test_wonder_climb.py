"""Run the injected cooldown boundary with simulated current/previous/rate triplets."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nx2"))
import wonder_climb as climb

CC = os.getenv("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

TEST = r"""
#include <assert.h>
#include <float.h>
#include <stdint.h>
#include <string.h>
typedef struct { uint64_t x[32]; float fields[40]; } Ctx;
static uint32_t recomp_load32(Ctx *c, unsigned a) {
    uint32_t bits;
    memcpy(&bits, c->fields+a/4, 4);
    return bits;
}
static void recomp_store64(Ctx *c, unsigned a, uint64_t v) {
    memcpy(c->fields+a/4, &v, 8);
}
static void expire(Ctx *c) {
""" + climb.FIX + r"""
}
int main(void) {
    Ctx ctx = {0};
    for (int offset = 108; offset <= 120; offset += 12) {
        float *p = ctx.fields+offset/4;
        p[2] = -1;
        p[1] = 7;
        p[0] = 0; expire(&ctx); assert(!p[0] && p[1] == 7);
        p[0] = 1; expire(&ctx); assert(p[0] == 1 && p[1] == 7);
        p[0] = 0x1.000002p-23f; expire(&ctx); assert(p[0] > FLT_EPSILON);
        p[0] = FLT_EPSILON; expire(&ctx); assert(!p[0] && !p[1] && p[2] == -1);
        p[2] = 1; p[0] = FLT_EPSILON/2; expire(&ctx); assert(p[0] > 0);
        p[2] = -1; expire(&ctx); assert(!p[0]);
        int rates[] = {60, 90, 144};
        for (int i = 0; i < 3; i++) {
            int frames = rates[i]/6;
            for (int cycle = 0; cycle < 20; cycle++) {
                p[0] = 10;
                for (int j = 0; j < frames; j++) {
                    assert(p[0] > FLT_EPSILON);
                    p[1] = p[0];
                    p[0] -= 60.f/rates[i];
                    expire(&ctx);
                }
                assert(p[0] == 0);
            }
        }
    }
}
"""


class CooldownTest(unittest.TestCase):
    @unittest.skipUnless(CC, "requires a C compiler")
    def test_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "climb.c"
            src.write_text(TEST)
            exe = src.with_suffix(".exe")
            subprocess.run([CC, "-O2", str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
