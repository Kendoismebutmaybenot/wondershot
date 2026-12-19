"""SetRailPosByGlobalCount's objects must move every update above 60 FPS, not every other one.

Compiles host/mkw_glue.c's hos_rail_count_smooth (the count the patched f_8166f5e0 passes to the rail) and feeds
it a count advancing at 60 Hz, read at 60-240 FPS. Without it the game's whole count is used and the stops show.

  python -m unittest tests.test_wonder_rail_count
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
    if not m:   # (before the fix: the game's own count)
        return 'double hos_rail_count_smooth(uint64_t n, uint32_t count, float s) { (void)n; (void)s; return count; }'
    return m.group(0)


HARNESS = r'''
#include <stdint.h>
#include <stdlib.h>
#include <assert.h>
#include <stdio.h>
HOST
/* A count that advances once per 60 Hz frame (by the summed steps, as the game's own counter), read every
   update; returns how many updates left the object where it was while the count was running. */
static int still(uint64_t node, int fps, int frames, int smooth) {
    float step = 60.0f / fps, t = 0;
    double prev = -1; int out = 0;
    for (int u = 0; u < frames * fps / 60; u++) {
        t += step;
        uint32_t count = (uint32_t)t;
        double at = smooth ? hos_rail_count_smooth(node, count, step) : (double)count;
        if (u > 4 && at == prev) out++;
        assert(at >= prev);                                   /* never backwards */
        assert(at >= count && at < count + 1.0);              /* within the game's own frame */
        prev = at;
    }
    return out;
}
/* Rails and sine lifts share this helper. Once stopped, a changing fractional
   frame step must not keep restarting motion (and any movement-triggered effects). */
static void stopped(uint64_t node, int fps) {
    const float step = 60.0f / fps;
    double clock = 0;
    for (int u = 0; u < fps; ++u) {
        clock += step;
        hos_rail_count_smooth(node, (uint32_t)clock, step);
    }
    const uint32_t last = (uint32_t)clock;
    double held = 0;
    for (int u = 0; u < fps * 4; ++u) {
        const float dt = step * (u % 2 ? 1.01f : 0.99f);
        const double position = hos_rail_count_smooth(node, last, dt);
        held += dt;
        if (held > 2.01) assert(position == last);
    }
}
int main(void) {
    stopped(1001, 60);
    stopped(1002, 120);
    stopped(1003, 137);
    stopped(1004, 240);
    assert(still(1, 120, 120, 0) > 50);        /* the game: still every other update at 120 */
    assert(still(2, 60, 120, 1) == 0);
    for (int fps = 75; fps <= 240; fps += 15) assert(still(100 + fps, fps, 120, 1) == 0);
    /* 60 FPS: the count as it is */
    for (uint32_t n = 0; n < 50; n++) assert(hos_rail_count_smooth(3, n, 1.0f) == (double)n);
    /* a count that stops: whole again after two frames */
    for (uint32_t n = 10; n < 14; n++) { hos_rail_count_smooth(4, n, .5f); hos_rail_count_smooth(4, n, .5f); }
    for (int i = 0; i < 4; i++) hos_rail_count_smooth(4, 13, .5f);
    assert(hos_rail_count_smooth(4, 13, .5f) == 13.0);
    /* a count going back or jumping: as it is */
    hos_rail_count_smooth(5, 20, .5f); hos_rail_count_smooth(5, 19, .5f);
    assert(hos_rail_count_smooth(5, 19, .5f) == 19.0);
    hos_rail_count_smooth(5, 30, .5f);
    assert(hos_rail_count_smooth(5, 30, .5f) == 30.0);
    puts("PASS: still updates reproduced at 120; none at 60-240 with the fix; 60 FPS, stops, reverses and jumps as the game");
}
'''


def compiler():
    for name in ('clang', 'gcc', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    local = ROOT.parent / 'longshot-tools/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


HAS_PATCH = hasattr(P, 'patch_wonder_rail_count')
STUB = ('#include "a64.h"\n' + P.WONDER_RAIL_COUNT_HEAD + '    c->x[8]=recomp_load32(c,c->x[8] + 0);\n'
        + P.WONDER_RAIL_COUNT_CONVERT + '    x;\n}\n') if HAS_PATCH else ''


class RailCountTests(unittest.TestCase):
    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_patch_applies_once(self):
        out = P.patch_wonder_rail_count(STUB)
        self.assertIn('hos_rail_count_smooth(c->x[19]', out)
        self.assertEqual(out.count('extern volatile uint64_t hos_step_info_addr;'), 1)
        self.assertEqual(P.patch_wonder_rail_count(out), out)
        self.assertGreater(out.find('hos_rail_count_smooth(c->x[19]'), out.find(P.WONDER_RAIL_COUNT_CONVERT))
        with_decl = '#include "a64.h"\nextern volatile uint64_t hos_step_info_addr;\n' + STUB.split('\n', 1)[1]
        self.assertEqual(P.patch_wonder_rail_count(with_decl).count('extern volatile uint64_t hos_step_info_addr;'), 1)

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_changed_function_refuses(self):
        with self.assertRaises(RuntimeError):
            P.patch_wonder_rail_count(STUB.replace('recomp_load32(c,c->x[8] + 0)', 'recomp_load64(c,c->x[8] + 0)'))

    def test_moves_every_update(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory() as d:
            src, exe = os.path.join(d, 't.c'), os.path.join(d, 't.exe')
            Path(src).write_text(HARNESS.replace('HOST', host_function()), encoding='utf-8')
            subprocess.run([cc, '-std=gnu11', '-O1', src, '-o', exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()
