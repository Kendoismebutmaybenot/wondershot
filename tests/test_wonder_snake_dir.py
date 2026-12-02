"""Wonder snake poles must not record false bends on updates where their tip did not move (issue #34).

Runs nx2/oot_patches.py's hold in front of f_81768c30's direction rule, with a tip moved at 60 Hz and read at
30-240 FPS. Without the patch the game's rule runs alone and the false bends show.

  python -m unittest tests.test_wonder_snake_dir
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nx2'))
import oot_patches as P

# f_81768c30 as the game has it, reduced to its arithmetic: the tip's move since the previous update,
# atan2 in degrees, four directions at +-45/+-135 (atan2(0, 0) = 0 reads as direction 1). The patch's own
# text runs in front of it, with the node's bend index (+60) and directions (+564) in a byte array.
HARNESS = r'''
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <assert.h>
#include <stdio.h>
typedef struct {uint64_t x[32]; uint32_t vreg[32][4];} Ctx;
static uint32_t recomp_load32(Ctx *c, uint64_t p) { (void)c; uint32_t v; memcpy(&v, (void *)p, 4); return v; }
static int hold_on, still_calls;
int hos_snake_dir_still(uint64_t node) { (void)node; still_calls++; return hold_on; }
static uint32_t direction(uint8_t *node, float dx, float dy) {
    Ctx ctx = {0}, *c = &ctx;
    c->x[0] = (uint64_t)node;
    memcpy(c->vreg[1], &dx, 4);
    memcpy(c->vreg[0], &dy, 4);
HOLD
    {
        float a = atan2f(dy, dx) * 57.29578f;
        if (a >= 45 && a < 135) return 0;
        if (a >= -44 && a < 44) return 1;
        if (a >= 135 || a < -135) return 2;
        return 3;
    }
L_81768cc4:
    return (uint32_t)c->x[0];
}
/* A tip going straight up 3 units every 60 Hz frame, read by the shape logic fps times a second; the
   0.5 bend gate, a new direction records a bend. Returns the false bends (a straight pole has none). */
static int bends(int fps, int hold) {
    uint8_t node[1024] = {0};
    uint32_t bend = 0, dir = 0;
    memcpy(node + 60, &bend, 4);
    memcpy(node + 564, &dir, 4);
    hold_on = hold;
    float tip = 0, prev = 0, last_bend = 0;
    int out = 0;
    for (int update = 0; update < fps * 4; update++) {
        if (fps <= 60 || update % (fps / 60) == 0) tip += 3.0f * (fps < 60 ? 60.0f / fps : 1);
        if (tip - last_bend >= 0.5f) {
            uint32_t now = direction(node, 0.0f, tip - prev);
            uint32_t cur; memcpy(&cur, node + 564 + bend * 4, 4);
            if (now != cur && bend < 16) { bend++; memcpy(node + 60, &bend, 4); memcpy(node + 564 + bend * 4, &now, 4); out++; last_bend = tip; }
        }
        prev = tip;
    }
    return out;
}
int main(void) {
    assert(bends(60, 0) == 0);                 /* the game at 60: fine */
    assert(bends(120, 0) > 0);                 /* the bug: false sideways bends at 120 */
    assert(bends(240, 0) > 0);
    for (int f = 30; f <= 240; f *= 2) assert(bends(f, 1) == 0);
    still_calls = 0; bends(60, 1); assert(still_calls == 0);   /* 60 FPS never takes the new path */
    uint8_t node[1024] = {0}; uint32_t none = 4; memcpy(node + 564, &none, 4); hold_on = 1;
    assert(direction(node, 0, 0) == 1);        /* no direction yet: the game's own answer */
    puts("PASS: false bends reproduced at 120/240; none with the hold at 30-240; 60 FPS path unchanged");
}
'''


def compiler():
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    local = ROOT.parent / 'longshot-tools/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


HAS_PATCH = hasattr(P, 'patch_wonder_snake_dir')
STUB = ('#include "a64.h"\n' + P.WONDER_SNAKE_DIR_HEAD + '    x;\n' + P.WONDER_SNAKE_DIR_CALL
        + '    y;\nL_81768cc4:;\n    z;\n}\n') if HAS_PATCH else ''


class SnakeDirTests(unittest.TestCase):
    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_patch_applies_once(self):
        out = P.patch_wonder_snake_dir(STUB)
        self.assertIn('hos_snake_dir_still', out)
        self.assertIn(P.WONDER_SNAKE_DIR_DECL, out)
        self.assertEqual(P.patch_wonder_snake_dir(out), out)
        self.assertLess(out.find('hos_snake_dir_still(c->x[0])'), out.find(P.WONDER_SNAKE_DIR_CALL))
        self.assertEqual(P.patch_wonder_snake_dir('void f_1(Ctx *c) {\n}\n'), 'void f_1(Ctx *c) {\n}\n')

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_changed_function_refuses(self):
        with self.assertRaises(RuntimeError):
            P.patch_wonder_snake_dir(STUB.replace('L_81768cc4:;', 'L_other:;'))

    def test_still_updates_keep_direction(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory() as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(HARNESS.replace('HOLD', getattr(P, 'WONDER_SNAKE_DIR_HOLD', '')), encoding='utf-8')
            subprocess.run([cc, '-std=gnu11', '-O1', '-Wno-unused-label', src, '-o', exe, '-lm'], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()
