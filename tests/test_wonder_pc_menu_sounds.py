"""PC Settings sounds as the game's own menus do: a press plays the stock button's two events in their order, a value changed by
A plays what Right does, and the cursor the host places as a page opens is silent until the player moves it. The sound functions
of host/wonder_pc_menu.c are compiled with made-up guest memory; no game data."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import oot_patches as P  # noqa: E402
from srccut import block  # noqa: E402

CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
SOURCE = (ROOT / "host" / "wonder_pc_menu.c").read_text(encoding="utf-8")

FIXTURE = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { uint64_t x[32]; } Ctx;
@@EVENTS@@
enum { SCREEN = 64, OTHER = 128, NAME = 512 };
static uint8_t mem[1024];
static uint64_t played[8];
static int plays;
static uint8_t recomp_load8(Ctx *c, uint64_t a) { (void)c; return mem[a]; }
static void recomp_store8(Ctx *c, uint64_t a, uint8_t v) { (void)c; mem[a] = v; }
static uint64_t hos_sys_alloc(size_t n, size_t align) { static uint64_t at = NAME; (void)align; at += n; return at - n; }
static int pcm_is_options(Ctx *c, uint64_t screen) { (void)c; return screen == SCREEN; }
static void pcm_sound(Ctx *c, uint64_t screen, uint64_t event) { (void)c; if (screen == SCREEN && plays < 8) played[plays++] = event; }
@@DECIDE@@
static int pcm_quiet;
@@QUIET@@
int main(void) {
    Ctx c;
    memset(&c, 0, sizeof c);
    pcm_sound_decide(&c, SCREEN);
    CHECK(plays == 2 && !strcmp((const char *)mem + played[0], "L_CmnBtn_decide") && played[1] == PCM_SND_DECIDE);
    pcm_sound_decide(&c, SCREEN);   /* (the name is made once) */
    CHECK(plays == 4 && played[2] == played[0] && played[3] == PCM_SND_DECIDE);
    enum { ON = 256, OFF = 272, LONGER = 288 };
    strcpy((char *)mem + ON, "_on"), strcpy((char *)mem + OFF, "_off"), strcpy((char *)mem + LONGER, "_on2");
    CHECK(!hos_pcm_quiet(&c, SCREEN, ON));
    pcm_quiet = 1;
    CHECK(hos_pcm_quiet(&c, SCREEN, ON) && hos_pcm_quiet(&c, SCREEN, ON));
    CHECK(!hos_pcm_quiet(&c, SCREEN, OFF) && !hos_pcm_quiet(&c, SCREEN, LONGER) && !hos_pcm_quiet(&c, SCREEN, 0));
    CHECK(!hos_pcm_quiet(&c, SCREEN, played[0]));
    CHECK(!hos_pcm_quiet(&c, OTHER, ON));   /* (another screen's cursor) */
    return 0;
}
"""


class Sounds(unittest.TestCase):
    @unittest.skipUnless(CC, "no C compiler")
    def test_events(self):
        code = FIXTURE.replace("@@EVENTS@@", "\n".join(re.findall(r"^#define PCM_SND_\w+ \w+", SOURCE, re.M)))
        code = code.replace("@@DECIDE@@", block(SOURCE, "static void pcm_sound_decide("))
        code = code.replace("@@QUIET@@", block(SOURCE, "int hos_pcm_quiet("))
        with tempfile.TemporaryDirectory() as folder:
            source, exe = Path(folder) / "sounds.c", Path(folder) / "sounds.exe"
            source.write_text(code, encoding="utf-8", newline="\n")
            subprocess.run([CC, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    def test_every_press_plays_both_events(self):
        alone = [line for line in SOURCE.splitlines() if "PCM_SND_DECIDE" in line and "#define" not in line]
        self.assertEqual(alone, ["    pcm_sound(c, screen, PCM_SND_DECIDE);"])

    def test_a_changed_value_sounds_as_right(self):
        key = block(SOURCE, "static int pcm_page_key(")
        self.assertIn("if (key == PCM_KEY_A && !(did & MKWVK_PCM_DID_CHANGE)) pcm_sound_decide(c, screen);\n"
                      "    else pcm_sound(c, screen, key == PCM_KEY_LEFT ? PCM_SND_LEFT : key == PCM_KEY_X ? PCM_SND_DEFAULT : "
                      "PCM_SND_RIGHT);", key)

    def test_quiet_from_a_page_shown_to_the_players_move(self):
        self.assertIn("pcm_quiet = 1;", block(SOURCE, "static void pcm_switch("))
        self.assertIn("if (key == PCM_KEY_UP || key == PCM_KEY_DOWN) pcm_quiet = 0;", block(SOURCE, "int hos_pcm_key("))
        self.assertIn("pcm_quiet = 0;", block(SOURCE, "void hos_pcm_open("))

    def test_the_games_event_function_asks_the_host(self):
        site = "void f_80779ce0(Ctx *__restrict A64_NOESC c) {\n"
        once = P.patch_wonder_pc_menu('#include "a64.h"\n' + site + "}\n")
        self.assertIn(site + "    if (hos_pcm_quiet(c, c->x[0], c->x[2])) return;", once)
        self.assertIn("extern int hos_pcm_quiet(", once)
        self.assertEqual(P.patch_wonder_pc_menu(once), once)


if __name__ == "__main__":
    unittest.main()
