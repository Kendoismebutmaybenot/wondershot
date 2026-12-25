"""The game's dynamic resolution stays off: its controller never sees the GPU over budget (host/hos_main.c
hos_wonder_full_resolution). The controller's scale step is modelled from the game's (0x8232b2d0): the handler's budget
must bring a lowered scale back to 1 and never lower it, at any GPU time; the game's own budget is the control."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_wide

SITE, WORD = 0x800E8AE4, 0xBD402682   # ldr s2, [x20, #0x24]
HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t vreg[32][2]; } Ctx;
static void a64_vset64(uint64_t *v, uint64_t x) { v[0] = x, v[1] = 0; }
%s
static float step(float scale, float headroom) {
    const float e = headroom * 0.01f, s = scale + e;
    return s < 0.75f ? 0.75f : s > 1.0f ? 1.0f : s;
}
int main(void) {
    const float times[] = {0.0f, 4.0f, 79.0f, 81.0f, 107.0f, 1151.0f, 60000.0f};
    for (int i = 0; i < 7; i++) {
        Ctx c;
        memset(&c, 0xff, sizeof c);
        float budget = 80.0f;
        memcpy(c.vreg[2], &budget, 4);
        hos_wonder_full_resolution(&c);
        memcpy(&budget, c.vreg[2], 4);
        if (c.vreg[2][1] || c.vreg[2][0] >> 32 || c.vreg[1][0] != ~0ull || c.vreg[3][0] != ~0ull) return 1;
        if (step(1.0f, budget - times[i]) != 1.0f || step(0.75f, budget - times[i]) != 1.0f) return 2;
        if (times[i] > 100.0f && step(1.0f, 80.0f - times[i]) >= 1.0f) return 3;   /* (the control: the game's budget lowers it) */
    }
    puts("ok");
    return 0;
}
"""


class Image:
    def __init__(self, word):
        self.site = word

    def word(self, pc):
        if pc == SITE:
            return self.site
        return next((w for at, w, _ in wonder_wide.SITES if at == pc), 0)


class Lifter:
    def __init__(self):
        self.after = {}


def main():
    for word, build, hooked in ((WORD, wonder_wide.BUILD_ID, True), (0, wonder_wide.BUILD_ID, False), (WORD, "other", False)):
        lifter = Lifter()
        wonder_wide.install(lifter, Image(word), build)
        assert ("hos_wonder_full_resolution(c);" in lifter.after.get(SITE, "")) == hooked, (hex(word), build)
    text = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    body = re.search(r"^void hos_wonder_full_resolution\(Ctx \*c\) \{.*?^\}", text, re.S | re.M).group()
    cc = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("cc")
    if not cc:
        print("skipped: no C compiler")
        return
    with tempfile.TemporaryDirectory() as d:
        src, exe = Path(d, "t.c"), Path(d, "t.exe")
        src.write_text(HARNESS % body, encoding="utf-8")
        subprocess.run([cc, "-O1", str(src), "-o", str(exe)], check=True)
        run = subprocess.run([str(exe)], capture_output=True, text=True)
        assert run.returncode == 0, "handler check %d" % run.returncode
    print("ok")


if __name__ == "__main__":
    main()
