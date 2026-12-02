"""A LiftNormalMove lift must move every update above 60 FPS, so its riders get its real speed (issue #36).

Compiles host/mkw_glue.c's hos_rail_count_smooth (the count the patched f_8156f7a0/f_8156f9d0 put in the lift's
sine) and moves a lift by base + amplitude * sin(start + speed * count) with a count advancing at 60 Hz, read at
60-240 FPS. A rider takes the floor's move in an update over the update's time as its speed; without the fix that
speed is zero one update and twice the lift's the next.

  python -m unittest tests.test_wonder_lift_count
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


def host_function():
    src = (ROOT / 'host' / 'mkw_glue.c').read_text(encoding='utf-8')
    m = re.search(r'static int rail_smooth_on = -1;.*?\n}\n', src, re.S)
    if not m:   # (before the rail fix: the game's own count)
        return 'double hos_rail_count_smooth(uint64_t n, uint32_t count, float s) { (void)n; (void)s; return count; }'
    return m.group(0)


HARNESS = r'''
#include <stdint.h>
#include <stdlib.h>
#include <math.h>
#include <assert.h>
#include <stdio.h>
HOST
static int lift_fixed;
static float lift_at(uint64_t node, uint32_t count, float step) {
    float c = lift_fixed ? (float)hos_rail_count_smooth(node, count, step) : (float)count;
    float a = (12.0f + 1.5f * c) / 360.0f;                       /* start 12, 1.5 degrees a frame */
    a = (a - floorf(a)) * 360.0f;
    return 100.0f + 64.0f * sinf(a * 0.017453292f);
}
/* The largest rider speed (move over the update's time, in units a 60 Hz frame) over the lift's own speed then. */
static float worst(uint64_t node, int fps) {
    float step = 60.0f / fps, t = 0, prev = lift_at(node, 0, step), out = 0;
    for (int u = 0; u < fps * 4; u++) {
        t += step;
        uint32_t count = (uint32_t)t;
        float at = lift_at(node, count, step);
        float rider = (at - prev) / step;
        float real = 64.0f * 1.5f * 0.017453292f * cosf(((12.0f + 1.5f * t) / 360.0f - floorf((12.0f + 1.5f * t) / 360.0f)) * 6.2831853f);
        if (u > 8 && fabsf(real) > 0.5f) { float r = fabsf(rider / real); if (r > out) out = r; }
        prev = at;
    }
    return out;
}
int main(void) {
    lift_fixed = 0;
    assert(worst(1, 60) < 1.1f);                /* the game at 60 */
    assert(worst(2, 120) > 1.8f);               /* the bug: twice the lift's speed every other update */
    lift_fixed = 1;
    int rates[] = {60, 75, 90, 100, 120, 144, 165, 200, 240};
    for (int i = 0; i < 9; i++) {
        int fps = rates[i];
        float w = worst(10 + fps, fps);
        printf("%d FPS: rider speed up to %.2fx the lift's\n", fps, w);
        assert(w < 1.1f);
    }
    puts("PASS: 2x rider speed reproduced at 120; under 1.1x with the fix at 60-240 FPS (75, 90, 144, 165 too)");
}
'''


def compiler():
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    local = ROOT.parent / 'longshot-tools/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


HAS_PATCH = hasattr(P, 'patch_wonder_lift_count')
STUB = ''.join('#include "a64.h"\n' * (i == 0) + head + '    x;\n' + P.WONDER_LIFT_COUNT_CONVERT + '    y;\n}\n'
               for i, (head, _) in enumerate(P.WONDER_LIFT_COUNT_SITES)) if HAS_PATCH else ''


class LiftCountTests(unittest.TestCase):
    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_patch_applies_once(self):
        out = P.patch_wonder_lift_count(STUB)
        self.assertIn('hos_rail_count_smooth(c->x[19], lift_count', out)
        self.assertIn('hos_rail_count_smooth(c->x[20], lift_count', out)
        self.assertEqual(out.count('extern double hos_rail_count_smooth'), 1)
        self.assertEqual(P.patch_wonder_lift_count(out), out)

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_changed_function_refuses(self):
        with self.assertRaises(RuntimeError):
            P.patch_wonder_lift_count(STUB.replace(P.WONDER_LIFT_COUNT_CONVERT, '    z;\n', 1))

    def test_riders_get_the_lift_speed(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        host = host_function() if HAS_PATCH else \
            'double hos_rail_count_smooth(uint64_t n, uint32_t count, float s) { (void)n; (void)s; return count; }'
        with tempfile.TemporaryDirectory() as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(HARNESS.replace('HOST', host), encoding='utf-8')
            subprocess.run([cc, '-std=gnu11', '-O1', src, '-o', exe, '-lm'], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()
