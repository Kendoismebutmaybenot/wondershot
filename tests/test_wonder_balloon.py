"""Exercise the injected balloon code without game files. See also the local lifted replay."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nx2"))
import wonder_balloon as balloon

CC = os.getenv("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

# Synthetic guest registers and timing. Keep the collision and button paths separate.
FIXTURE = r'''
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <string.h>
#define A64_NOESC
typedef struct {
    uint64_t x[32], vreg[32][2];
    float mem[64], dt;
    int z;
} Ctx;
volatile uint32_t hos_frame_seconds_bits;
static uint32_t recomp_load32(Ctx *c, uint64_t p) {
    uint32_t bits;
    memcpy(&bits, &c->mem[p/4], 4);
    return bits;
}
static void recomp_store32(Ctx *c, uint64_t p, uint32_t bits) {
    memcpy(&c->mem[p/4], &bits, 4);
}
static void f_801ff3d0(Ctx *c) {
    c->mem[0x8c/4] = c->mem[0x88/4];
    c->mem[0x88/4] -= c->dt;
}
void f_814bc290(Ctx *__restrict A64_NOESC c) {
if (c->z) { goto L_814bc3a0; }
    for (int i = 0; i < 3; ++i) {
        c->mem[0x40/4+i] += c->mem[0x4c/4+i];
        c->mem[0x28/4+i] = c->mem[0x40/4+i];
    }
L_814bc3a0:;
c->x[30] = 0x814bc3a8ULL; f_801ff3d0(c);
}
void f_814bc7d0(Ctx *__restrict A64_NOESC c) {
    memcpy(c->vreg[0], &c->dt, 4);
    goto L_814bc934;
L_814bc934:;
    float dt;
    memcpy(&dt, c->vreg[0], 4);
    c->mem[0x2c/4] += .2f * dt;
}
static double replay(int fps, int hit) {
    Ctx c = {0};
    c.dt = 60.f / fps;
    hos_frame_seconds_bits = fps > 60;
    double lift = 0;
    int starts = 0;
    for (int i = 0; i < fps; ++i) {
        if (hit) {
            if (!i) {
                ++starts;
                c.mem[0x88/4] = 5;
                c.mem[0x4c/4] = -.25f;
                c.mem[0x50/4] = .75f;
            } else if (c.mem[0x88/4] > 0) {
                f_814bc290(&c);
                assert(c.mem[0x44/4] == c.mem[0x2c/4]);
            }
        } else {
            c.mem[0x94/4] -= c.dt;
            c.mem[0xc4/4] -= c.dt;
            if (i * 60 < fps && c.mem[0x94/4] <= 0) {
                ++starts;
                c.mem[0x94/4] = 5;
                c.mem[0xc4/4] = 4;
                c.mem[0x2c/4] += .2f * c.dt;
            } else if (c.mem[0xc4/4] > 0) {
                f_814bc7d0(&c);
            }
        }
        lift += c.mem[0x2c/4] / fps;
    }
    assert(starts == 1);
    assert(fabsf(c.mem[0x2c/4] - (hit ? 3.75f : .8f)) < 1e-5f);
    if (hit) assert(fabsf(c.mem[0x28/4] + 1.25f) < 1e-5f);
    return lift;
}
int main(void) {
    for (int hit = 0; hit < 2; ++hit) {
        double ref = replay(60, hit);
        assert(fabs(ref - (hit ? 3.5625 : .78)) < 1e-5);
        /* Right-endpoint integration varies by less than one percent over 1 s. */
        assert(fabs(replay(137, hit) - ref) < .01 * ref);
        assert(fabs(replay(240, hit) - ref) < .01 * ref);
    }
    Ctx c = {0};
    c.dt = .25f;
    c.mem[0x88/4] = 5;
    c.mem[0x50/4] = .75f;
    c.z = 1;
    f_814bc290(&c);
    assert(c.mem[0x2c/4] == 0 && c.mem[0x88/4] == 4.75f);
    c.z = 0;
    c.dt = 0;
    f_814bc290(&c);
    assert(c.mem[0x2c/4] == 0);
    hos_frame_seconds_bits = 0;
    c.dt = .25f;
    f_814bc290(&c);
    assert(c.mem[0x2c/4] == .75f);
}
'''


class BalloonTests(unittest.TestCase):
    def test_guards(self):
        patched = balloon.patch(FIXTURE)
        self.assertEqual(patched.count(balloon.MARK), 1)
        self.assertEqual(balloon.patch(patched), patched)
        for anchor in ("goto L_814bc934;", "goto L_814bc3a0;", "0x814bc3a8ULL"):
            with self.assertRaises(ValueError):
                balloon.patch(FIXTURE.replace(anchor, ""))
        with self.assertRaises(ValueError):
            balloon.patch(FIXTURE + FIXTURE)

    @unittest.skipUnless(CC, "requires a C compiler")
    def test_timed_velocity(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "balloon.c"
            path.write_text(balloon.patch(FIXTURE), encoding="utf-8")
            exe = path.with_suffix(".exe")
            subprocess.run([CC, "-O2", str(path), "-o", str(exe), "-lm"], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
