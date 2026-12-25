"""The clock Wonder's update-counted code goes by (host/wonder_time.h): the same real time at every frame rate, and the console's
own count at 60. Compiles the real header; no game data."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")
RATES = (30, 60, 90, 120, 137, 144, 165, 240, 360, 1000)
SOURCE = r'''
#include <stdio.h>
#include <stdlib.h>
#include "wonder_time.h"
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (fps %d)\n", __LINE__, #x, fps); return 1; } } while (0)
int main(int argc, char **argv) {
    int fps = 0;
    for (int i = 1; i < argc; i++) {
        WonderTime t = {0};
        fps = atoi(argv[i]);
        const float r = (float)(60.0 * (float)(1.0 / fps));
        for (int n = 1; n <= fps * 600; n++) {   /* ten minutes */
            wonder_time_advance(&t, r);
            CHECK(fps < 60 || t.ticks <= 1);
            const double real = 60.0 * n / fps;
            CHECK((double)t.total <= real + 0.01 && (double)t.total > real - 1.01);
        }
        if (fps == 60) CHECK(t.ratio == 1.0f && t.ticks == 1 && t.phase == 0.0);
        /* a blend closes as much in a second as at 60 */
        double left = 1.0;
        for (int n = 0; n < fps; n++) left *= 1.0 - wonder_time_blend(0.1f, r);
        CHECK(fabs(left - pow(0.9, 60)) < 1e-5);
    }
    /* the rate changes from update to update, with stalls: none of the time is lost or counted twice */
    WonderTime t = {0};
    double real = 0;
    unsigned x = 1;
    for (int n = 0; n < 200000; n++) {
        x = x * 1664525u + 1013904223u;
        const int rates[] = {30, 47, 60, 90, 144, 240, 360, 1000};
        fps = rates[(x >> 16) % 8];
        const float r = (float)(60.0 / fps);
        wonder_time_advance(&t, r);
        real += r;
        CHECK(fabs((double)t.total + t.phase - real) < 0.05);
    }
    /* whole frames (a load, a pause, a co-op tick) leave the phase where it was */
    const double phase = t.phase;
    wonder_time_advance(&t, 1.0f);
    CHECK(t.phase == phase && t.ticks == 1 && t.ratio == 1.0f);
    CHECK(wonder_time_blend(0.3f, 1.0f) == 0.3f);
    puts("ok");
    return 0;
}
'''


@unittest.skipUnless(CC, "a C compiler is needed")
class WonderTime(unittest.TestCase):
    def test_clock(self):
        with tempfile.TemporaryDirectory(prefix="wonder-time-") as tmp:
            source, exe = Path(tmp, "t.c"), Path(tmp, "t.exe")
            source.write_text(SOURCE, encoding="utf-8")
            subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "host"), str(source), "-o", str(exe), *([] if os.name == "nt" else ["-lm"])], check=True)
            r = subprocess.run([str(exe), *map(str, RATES)], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))

    def test_splice(self):
        """Every handler a site calls is declared with its arguments, and is defined in host/"""
        sys.path.insert(0, str(ROOT / "nx2"))
        import wonder_time
        host = "\n" + "".join(p.read_text(encoding="utf-8") for p in (*(ROOT / "host").glob("wonder_time*.c"), ROOT / "host/wonder_scene.c"))
        rows = wonder_time.sites()
        self.assertEqual(len(rows), len({pc for pc, _, _ in rows}))
        for pc, word, code in rows:
            self.assertEqual(pc & 3, 0)
            self.assertFalse(word >> 26 in (5, 37) or word >> 24 == 0x54 or word >> 25 & 0x3F == 0x1A or word >> 25 & 0x3F == 0x1B
                             or word >> 25 == 0x6B, "%#x: a hook after a branch does not run" % pc)
            for name, arg in {(m[1], bool(m[2])) for m in wonder_time.CALL.finditer(code)}:
                self.assertRegex(host, r"(?m)void %s\(Ctx \*c%s\) \{|^PUSH_\w+\(%s, " % (name, r", int \w+" if arg else "", name), hex(pc))
                self.assertIn("extern void %s(Ctx *%s);" % (name, ", int" if arg else ""), wonder_time.splice(code))


if __name__ == "__main__":
    unittest.main()
