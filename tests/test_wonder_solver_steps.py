#!/usr/bin/env python3
"""Wonder's physics world gets a solver step for every frame that has a length (nx2/oot_patches.py patch_wonder_solver).

The game counts (int)(frame step * 8 + 0.001): none for a frame under 1/480 s, and the first frame after it that had some
crashed the game. The patched lines are compiled here with the count's own arithmetic, on lines written for this test.

    python tests/test_wonder_solver_steps.py [--cc clang]
"""
import argparse
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import oot_patches as patches  # noqa: E402

CC = "clang"
FIXTURE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t x[32], vreg[32][2], fpcr, fpsr; } Ctx;
static float step;   /* (the scene's +56: the frame's step, 1 at 60 fps) */
static uint32_t recomp_load32(Ctx *c, uint64_t at) {
    uint32_t bits;
    memcpy(&bits, &step, 4);
    return at == c->x[19] + 56 ? bits : 0;
}
static uint64_t recomp_fp_to_int(uint64_t bits, int from, int to, int is_signed, int mode, uint64_t fpcr, uint64_t *fpsr) {
    (void)from, (void)to, (void)is_signed, (void)mode, (void)fpcr, (void)fpsr;
    float f;
    const uint32_t low = (uint32_t)bits;
    memcpy(&f, &low, 4);
    return (uint32_t)(int32_t)f;
}
static uint32_t got;
static void f_805acc30(Ctx *c) { got = (uint32_t)c->x[1]; }
static void site(Ctx *c) {
@SITE@
}
int main(void) {
    static const struct { float step; uint32_t steps; } want[] = {
        {2, 16}, {1, 8}, {0.5f, 4}, {0.25f, 2}, {0.125f, 1}, {0.12f, 1}, {0.06f, 1}, {0.001f, 1}, {0, 0}, {-1, (uint32_t)-7}};
    for (unsigned i = 0; i < sizeof want / sizeof *want; i++) {
        Ctx c = {0};
        c.x[19] = 0x1000, step = want[i].step;
        const float scaled = step * 8 + 0.001f;
        memcpy(&c.vreg[0][0], &scaled, 4);
        site(&c);
        if (got != want[i].steps) return printf("a step of %g: %d solver steps, not %d\n", step, (int)got, (int)want[i].steps), 1;
    }
    return 0;
}
"""


class SolverSteps(unittest.TestCase):
    def test_every_frame_with_a_length_gets_a_step(self):
        for call in patches.WONDER_SOLVER_CALLS:
            game = patches.WONDER_SOLVER_OLD + call
            patched = patches.patch_wonder_solver(game)
            self.assertEqual(patches.patch_wonder_solver(patched), patched)
            for site, good in ((patched, True), (game, False)):   # (the game's own lines fail: a frame with no step)
                with tempfile.TemporaryDirectory() as folder:
                    c, exe = Path(folder) / "steps.c", Path(folder) / "steps.exe"
                    c.write_text(FIXTURE.replace("@SITE@", site), encoding="utf-8")
                    subprocess.run([CC, "-std=c11", "-Wall", "-Werror", "-Wno-unused-function", "-o", str(exe), str(c)], check=True)
                    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
                    self.assertEqual(run.returncode == 0, good, run.stdout)

    def test_a_changed_shape_is_refused(self):
        with self.assertRaises(RuntimeError):
            patches.patch_wonder_solver("    c->x[1]=0;\n" + patches.WONDER_SOLVER_CALLS[0])
        self.assertEqual(patches.patch_wonder_solver("int other;\n"), "int other;\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
