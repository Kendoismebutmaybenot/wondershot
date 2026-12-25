"""The Graphics tab's Fog and Bloom (nx2/wonder_scene.py, host/wonder_scene.c, gpu/vk/vk_draw.cpp). No game data.

python -I -B tests/test_wonder_scene.py
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_scene  # noqa: E402
import wonder_time  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")
SOURCE = r'''
#include <assert.h>
#include "hos.h"
#include "%s"
static int wanted = 1;
int rx_option(int id, int otherwise) { return id == HOS_OPT_WONDER_FOG ? wanted : otherwise; }
int main(void) {
    Ctx c = {{0}};
    c.x[9] = 3; hos_wonder_fog_count(&c); assert(c.x[9] == 3);      /* (the game's before the first frame) */
    wanted = 0; hos_wonder_fog_count(&c); assert(c.x[9] == 3);      /* one answer for a whole frame */
    hos_wonder_scene_begin(); hos_wonder_fog_count(&c); assert(c.x[9] == 0);
    wanted = 1; hos_wonder_scene_begin(); c.x[9] = 2; hos_wonder_fog_count(&c); assert(c.x[9] == 2);
    return 0;
}
'''


class Scene(unittest.TestCase):
    def test_sites(self):
        self.assertIn(wonder_scene, wonder_time.GROUPS)
        for address, word, _ in wonder_scene.SITES:
            self.assertTrue(0x80000000 < address < 0x90000000 and address % 4 == 0)
            self.assertEqual(word & 0xFFC00000 | word & 31, 0x79400009)   # ldrh w9, the register the handler clears
        host = (ROOT / "host/wonder_time.c").read_text("utf-8")
        self.assertRegex(host, r"void hos_wonder_time_begin\(Ctx \*c\) \{\s*hos_wonder_scene_begin\(\);")

    @unittest.skipUnless(CC, "no C compiler")
    def test_handler(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text("#pragma once\n#include <stdint.h>\ntypedef struct { uint64_t x[32]; } Ctx;\n")
            code = (ROOT / "host/wonder_scene.c").read_text("utf-8").replace('"../gpu/', f'"{ROOT.as_posix()}/gpu/')
            (tmp / "scene.c").write_text(code)
            (tmp / "test.c").write_text(SOURCE % "scene.c")
            exe = tmp / "test.exe"
            subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", f"-I{tmp}", str(tmp / "test.c"), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    def test_bloom(self):
        """Off, the tone mapper the upscalers, SMAA and HDR know stays, with nothing in its bloom; never reused from a frame before"""
        draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text("utf-8")
        key = re.search(r"kWonderTone = (0x[0-9a-f]+)ULL", draw)[1]
        self.assertIn(f'PROGRAM = "{key[2:]}"', (ROOT / "scripts/renodx_wonder_sw2.py").read_text("utf-8"))
        self.assertRegex(draw, r"!opts\.wonder_bloom && d\.cbuf_index == 2 && d\.cbuf_offset == 0x28[^;]*code_key\(p\) == kWonderTone\)\s*"
                               r"view = dummies\.view")
        self.assertRegex(draw, r"same_desc = [^;]*code_key\(p\) != kWonderTone")


if __name__ == "__main__":
    unittest.main()
