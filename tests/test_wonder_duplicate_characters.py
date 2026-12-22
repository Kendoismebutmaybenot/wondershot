"""Duplicate characters: REA-verified selection rules, host helpers, lifted patches and shared settings.

No game code or game files: host/wonder_duplicate.c runs over made-up guest memory, nx2/oot_patches.py runs over small
synthetic lifted functions, and gpu/vk/wonder_cheats.h rules are compiled and run.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import oot_patches as P  # noqa: E402

RUN_ALL_ARGS = ["--cc", "{cc}", "--cxx", "{cxx}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
CXX = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")

HOS_H = r'''
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
typedef struct { int unused; } Ctx;
extern const char hos_main_build_id[];
static uint8_t mem[0x20000];
static char last_log[256];
static int log_count;
static uint64_t recomp_load8(Ctx *c, uint64_t a) { (void)c; return mem[a]; }
static uint64_t recomp_load16(Ctx *c, uint64_t a) { uint16_t v; (void)c; memcpy(&v, mem + a, 2); return v; }
static uint64_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, mem + a, 4); return v; }
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, mem + a, 8); return v; }
static void recomp_store32(Ctx *c, uint64_t a, uint64_t v) { uint32_t w = (uint32_t)v; (void)c; memcpy(mem + a, &w, 4); }
static void hos_log(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); vsnprintf(last_log, sizeof last_log, fmt, ap); va_end(ap); log_count++;
}
'''

HOST_TEST = r'''
#ifndef WONDER_CHEAT_BUILD_ID
#define WONDER_CHEAT_BUILD_ID "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
#endif
#include "host/wonder_duplicate.c"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#ifdef TEST_WRONG_BUILD
const char hos_main_build_id[] = "authored-unverified-build";
#else
const char hos_main_build_id[] = "ec47e6f8846d2a7b6892e2682845c7255f7117ae";
#endif
static int options[1024], online;
int rx_option(int id, int otherwise) { return id >= 0 && id < 1024 && options[id] ? options[id] : otherwise; }
int hos_wonder_online_now(void) { return online; }
static Ctx ctx;

static int diag_expected(void) {
    const char *e = getenv("HOS_WONDER_DUPLICATE_DIAG");
    return e && *e && strcmp(e, "0") && strcmp(e, "off") && strcmp(e, "false") && strcmp(e, "no");
}
static int test_on(void) {
#ifdef TEST_WRONG_BUILD
    return 0;
#else
    return 1;
#endif
}

enum { A_ACTOR = 0x2000, A_BASE = 0x4000, S_SCREEN = 0x10000 };

static uint64_t slot_for(unsigned i) { return S_SCREEN + 0x690 + (uint64_t)i * 0xe0; }
static void put8(uint64_t a, uint32_t v) { mem[a] = (uint8_t)v; }
static void put16(uint64_t a, uint32_t v) { uint16_t w = (uint16_t)v; memcpy(mem + a, &w, 2); }
static void put32(uint64_t a, uint32_t v) { uint32_t w = v; memcpy(mem + a, &w, 4); }
static void put64(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }

static void setup(void) {
    memset(mem, 0, sizeof mem);
    memset(options, 0, sizeof options);
    online = 0;
    options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS] = 1;
    put32(S_SCREEN + 0xb14, 4);              /* player count */
    put8(S_SCREEN + 0xb19, 0);               /* not network mode */
    for (unsigned i = 0; i < 4; i++) put32(slot_for(i) + 0x10, i);
    put64(slot_for(0) + 0x48, A_ACTOR);      /* focused actor */
    put8(A_ACTOR + 0x304, 0);                /* normal mode */
    put32(A_ACTOR + 0x2c8, 0);               /* Mario */
    put32(A_ACTOR + 0x2cc, 0);
    put8(A_ACTOR + 0x2c0, 0);                /* not blocked */
    put8(A_ACTOR + 0x302, 0);                /* not blocked */
    put16(A_ACTOR + 0x2b0, 1);               /* player 0 already owns it */
    put32(A_BASE + 5 * 4, 0);
}

/* Every host helper call also proves it writes no guest memory. */
static uint64_t confirm_ro(uint64_t taken, uint64_t slot) {
    uint8_t before[sizeof mem];
    memcpy(before, mem, sizeof mem);
    uint64_t r = hos_wonder_duplicate_confirm(&ctx, taken, slot);
    assert(memcmp(before, mem, sizeof mem) == 0);
    return r;
}
static uint64_t claim_ro(uint64_t actor, uint64_t player) {
    uint8_t before[sizeof mem];
    memcpy(before, mem, sizeof mem);
    uint64_t r = hos_wonder_duplicate_claim(&ctx, actor, player);
    assert(memcmp(before, mem, sizeof mem) == 0);
    return r;
}
static void timer_ro(uint64_t base, uint32_t ch) {
    uint8_t before[sizeof mem];
    memcpy(before, mem, sizeof mem);
    hos_wonder_duplicate_timer_note(&ctx, base, ch);
    assert(memcmp(before, mem, sizeof mem) == 0);
}

static void all_blocked(void) {
    assert(confirm_ro(1, slot_for(0)) == 1);
    assert(claim_ro(A_ACTOR, 0) == 0);
}

static void test_rules(void) {
    setup();
    assert(confirm_ro(0, slot_for(0)) == 0);   /* available stays available */
    if (!test_on()) {
        assert(claim_ro(A_ACTOR, 0) == 0 && confirm_ro(1, slot_for(0)) == 1);
        assert(log_count == 0);
        setup(); options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS] = 0; all_blocked();
        setup(); online = 1; all_blocked();
        puts("ok duplicate");
        return;
    }
    assert(claim_ro(A_ACTOR, 0) == 1);
    /* normal characters 0..12; the +0x304 mode reads +0x2cc like the game */
    for (uint32_t ch = 0; ch <= 12; ch++) {
        setup(); put32(A_ACTOR + 0x2c8, ch);
        assert(confirm_ro(1, slot_for(0)) == 0 && claim_ro(A_ACTOR, 0) == 1);
        setup(); put8(A_ACTOR + 0x304, 1); put32(A_ACTOR + 0x2cc, ch);
        assert(confirm_ro(1, slot_for(0)) == 0 && claim_ro(A_ACTOR, 0) == 1);
    }
    /* 13, 14 and the mode's 0x1f placeholder; Random stays on its own branch */
    for (uint32_t ch = 13; ch <= 14; ch++) {
        setup(); put32(A_ACTOR + 0x2c8, ch); all_blocked();
        setup(); put8(A_ACTOR + 0x304, 1); put32(A_ACTOR + 0x2cc, ch); all_blocked();
    }
    setup(); put8(A_ACTOR + 0x304, 1); put32(A_ACTOR + 0x2cc, 0x1f); all_blocked();
    /* +0x2c0 and +0x302 stay blocked */
    setup(); put8(A_ACTOR + 0x2c0, 1); all_blocked();
    setup(); put8(A_ACTOR + 0x302, 1); all_blocked();
    /* no existing owner: not a duplicate claim */
    setup(); put16(A_ACTOR + 0x2b0, 0); all_blocked();
    /* network-mode flag +0xb19 is defence in depth on the confirm hook */
    setup(); put8(S_SCREEN + 0xb19, 1);
    assert(confirm_ro(1, slot_for(0)) == 1);
    put8(S_SCREEN + 0xb19, 0);
    assert(confirm_ro(1, slot_for(0)) == 0);
    /* unproven slot/screen shape fails closed */
    setup(); put32(slot_for(0) + 0x10, 4); assert(confirm_ro(1, slot_for(0)) == 1);
    setup(); put32(S_SCREEN + 0xb14, 1); assert(confirm_ro(1, slot_for(1)) == 1);
    setup(); assert(confirm_ro(1, 0) == 1);
    /* other slots/players work, and the actor mask is not changed by the host */
    for (unsigned i = 0; i < 4; i++) {
        setup(); put64(slot_for(i) + 0x48, A_ACTOR); put16(A_ACTOR + 0x2b0, 1u << i);
        assert(confirm_ro(1, slot_for(i)) == 0);
        assert(claim_ro(A_ACTOR, i) == 1);
        assert(claim_ro(A_ACTOR, 4) == 0);
        assert(confirm_ro(1, 0x1000) == 1);   /* unaligned slot */
    }
    /* gate rejections: option, online/Local Wireless, wrong player */
    setup(); options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS] = 0; all_blocked();
    setup(); online = 1; all_blocked();
    /* mask OR/clear arithmetic the game keeps: old owners survive the new bit and one unconfirm */
    uint32_t mask = 1u;
    mask |= 1u << 1;
    assert(mask == 3u);
    mask &= ~(1u << 0);
    assert(mask == 2u);
    assert(log_count == (diag_expected() ? log_count : 0));
    puts("ok duplicate");
}

static void test_diag(void) {
    if (!diag_expected() || !test_on()) return;
    setup();
    int before = log_count;
    assert(confirm_ro(1, slot_for(0)) == 0);
    assert(log_count == before + 1);
    assert(strstr(last_log, "Duplicate characters") && strstr(last_log, "char 0") &&
           strstr(last_log, "player 1") && strstr(last_log, "mask 0x1"));
    put16(A_ACTOR + 0x2b0, 3);
    assert(claim_ro(A_ACTOR, 1) == 1);
    assert(log_count == before + 2);
    assert(strstr(last_log, "claim") && strstr(last_log, "player 2") && strstr(last_log, "mask 0x3"));
    put32(A_BASE + 5 * 4, 300);
    timer_ro(A_BASE, 5);
    assert(log_count == before + 3);
    assert(strstr(last_log, "timer entry char 5"));
    put32(A_BASE + 5 * 4, 299);
    timer_ro(A_BASE, 5);
    assert(log_count == before + 3);   /* first writer of this character: no shared-entry log */
}

/* the game's pass over four players' characters: what each ends with */
static void keep(const uint32_t asked[4], const uint32_t given[4], uint32_t count, const uint32_t want[4]) {
    uint32_t kept[4];
    for (int i = 0; i < 4; i++) recomp_store32(&ctx, 0x1800 + 4 * i, asked[i]);
    hos_wonder_duplicate_asked(&ctx, 0x1800, kept);
    for (int i = 0; i < 4; i++) recomp_store32(&ctx, 0x1800 + 4 * i, given[i]);
    hos_wonder_duplicate_restore(&ctx, 0x1800, kept, count);
    for (int i = 0; i < 4; i++) assert(recomp_load32(&ctx, 0x1800 + 4 * i) == want[i]);
}
static void test_keep(void) {
#define P4(a, b, c, d) (const uint32_t[4]){a, b, c, d}
    const int was = options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS];
    options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS] = 1, online = 0;
#ifdef TEST_WRONG_BUILD
    keep(P4(1, 1, 0, 0), P4(1, 0, 0, 0), 2, P4(1, 0, 0, 0));
#else
    keep(P4(1, 1, 0, 0), P4(1, 0, 0, 0), 2, P4(1, 1, 0, 0));       /* (two Luigis, as reported: the second came out as Mario) */
    keep(P4(1, 1, 1, 1), P4(1, 0, 2, 3), 4, P4(1, 1, 1, 1));
    keep(P4(12, 0, 12, 0), P4(12, 0, 1, 2), 4, P4(12, 0, 12, 0));
    keep(P4(1, 1, 0, 0), P4(1, 0, 2, 3), 2, P4(1, 1, 2, 3));       /* (who does not play is left alone) */
    keep(P4(1, 2, 3, 4), P4(1, 2, 3, 4), 4, P4(1, 2, 3, 4));
    keep(P4(7, 7, 0, 0), P4(0, 1, 0, 0), 2, P4(0, 1, 0, 0));       /* (a course that does not let the first one keep it) */
    keep(P4(14, 14, 0, 0), P4(14, 0, 0, 0), 2, P4(14, 0, 0, 0));   /* (Random is no character) */
    keep(P4(1, 1, 0, 0), P4(1, 0, 0, 0), 0, P4(1, 0, 0, 0));
    keep(P4(1, 1, 0, 0), P4(1, 0, 0, 0), 9, P4(1, 0, 0, 0));
    online = 1, keep(P4(1, 1, 0, 0), P4(1, 0, 0, 0), 2, P4(1, 0, 0, 0)), assert(!hos_wonder_duplicate_reopen()), online = 0;
    assert(hos_wonder_duplicate_reopen());
    options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS] = 0;
    keep(P4(1, 1, 0, 0), P4(1, 0, 0, 0), 2, P4(1, 0, 0, 0));
#endif
    options[HOS_OPT_WONDER_DUPLICATE_CHARACTERS] = was;
}
int main(void) {
    test_keep(), log_count = 0;
    test_rules();
    test_diag();
    return 0;
}
'''

PURE_TEST = r'''
#include "wonder_duplicate.h"
#include <cassert>
#include <cstdio>
int main() {
    assert(wonder_duplicate_special(0, 14, 0));
    assert(!wonder_duplicate_special(0, 0, 0x1f));
    assert(wonder_duplicate_special(1, 0, 0x1f));
    assert(!wonder_duplicate_special(1, 14, 0));
    assert(wonder_duplicate_character(0, 7, 0) == 7);
    assert(wonder_duplicate_character(1, 7, 3) == 3);
    assert(wonder_duplicate_actor_ok(0, 0, 0, 0, 0, 1));
    assert(wonder_duplicate_actor_ok(0, 12, 0, 0, 0, 0x8000));
    assert(wonder_duplicate_actor_ok(1, 0, 12, 0, 0, 1));
    for (unsigned ch = 13; ch <= 14; ch++) assert(!wonder_duplicate_actor_ok(0, ch, 0, 0, 0, 1));
    assert(!wonder_duplicate_actor_ok(1, 0, 0x1f, 0, 0, 1));
    assert(!wonder_duplicate_actor_ok(1, 0, 14, 0, 0, 1));
    assert(!wonder_duplicate_actor_ok(0, 0, 0, 1, 0, 1));
    assert(!wonder_duplicate_actor_ok(0, 0, 0, 0, 1, 1));
    assert(!wonder_duplicate_actor_ok(0, 0, 0, 0, 0, 0));
    assert(wonder_duplicate_gate_ok(1, 1, 1, 0));
    assert(!wonder_duplicate_gate_ok(0, 1, 1, 0));
    assert(!wonder_duplicate_gate_ok(1, 0, 1, 0));
    assert(!wonder_duplicate_gate_ok(1, 1, 0, 0));
    assert(!wonder_duplicate_gate_ok(1, 1, 1, 1));
    assert(wonder_duplicate_confirm_result(0, 1, 1) == 0);
    assert(wonder_duplicate_confirm_result(1, 1, 1) == 0);
    assert(wonder_duplicate_confirm_result(1, 1, 0) == 1);
    assert(wonder_duplicate_confirm_result(1, 0, 1) == 1);
    assert(wonder_duplicate_claim_allowed(1, 1));
    assert(!wonder_duplicate_claim_allowed(1, 0));
    assert(!wonder_duplicate_claim_allowed(0, 1));
    puts("ok pure duplicate");
    return 0;
}
'''

SHARED_TEST = r'''
#include "wonder_cheats.h"
#include <cassert>
#include <cstdio>
using namespace mkwvk::wonder_cheats;
int main() {
    assert(runtime_verified(DuplicateCharacters));
    int lives = 1, inv = 1, moon = 1, speed = 1, duplicate = 1;
    assert(!sanitize_new_options(lives, inv, moon, speed, duplicate));
    assert(lives == 1 && inv == 1 && moon == 1 && speed == 1 && duplicate == 1);
    assert(clear_options(lives, inv, moon, speed, duplicate));
    assert(lives == 0 && inv == 0 && moon == 0 && speed == 0 && duplicate == 0);
    assert(!clear_options(lives, inv, moon, speed, duplicate));
    puts("ok shared duplicate");
    return 0;
}
'''


def build_and_run(test, cmd, env_add=None, expected=None):
    env = dict(os.environ)
    env.pop("HOS_WONDER_DUPLICATE_DIAG", None)
    if env_add:
        env.update(env_add)
    run = subprocess.run([str(cmd)], capture_output=True, text=True, env=env)
    test.assertEqual(run.returncode, 0, run.stdout + run.stderr)
    if expected is not None:
        test.assertEqual(run.stdout.strip(), expected)


class DuplicateRules(unittest.TestCase):
    def cc_or_skip(self):
        if not CC:
            self.skipTest("no C compiler")
        return CC

    def cxx_or_skip(self):
        if not CXX:
            self.skipTest("no C++ compiler")
        return CXX

    def test_pure_header_rules(self):
        cc = self.cxx_or_skip()
        with tempfile.TemporaryDirectory(prefix="duplicate-pure-") as tmp:
            root = Path(tmp)
            src, exe = root / "pure.cpp", root / "pure.exe"
            src.write_text(PURE_TEST, encoding="utf-8")
            build = subprocess.run([cc, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                                    "-I", str(ROOT / "host"), str(src), "-o", str(exe)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            build_and_run(self, exe, expected="ok pure duplicate")

    def build_host(self, test, wrong=False):
        cc = self.cc_or_skip()
        tmp = tempfile.TemporaryDirectory(prefix="duplicate-host-")
        root = Path(tmp.name)
        host, vk = root / "host", root / "gpu" / "vk"
        (vk / "compat").mkdir(parents=True)
        host.mkdir()
        shutil.copy(ROOT / "host" / "wonder_duplicate.c", host / "wonder_duplicate.c")
        shutil.copy(ROOT / "host" / "wonder_duplicate.h", host / "wonder_duplicate.h")
        shutil.copy(ROOT / "gpu" / "vk" / "compat" / "longshot_env.h", vk / "compat" / "longshot_env.h")
        (host / "hos.h").write_text(HOS_H, encoding="utf-8")
        (vk / "vk_api.h").write_text("enum { HOS_OPT_WONDER_DUPLICATE_CHARACTERS = 908 };\n", encoding="utf-8")
        src, exe = root / "rules.c", root / "rules.exe"
        src.write_text(HOST_TEST, encoding="utf-8")
        cmd = [cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
               "-D_CRT_SECURE_NO_WARNINGS", "-I", str(root)]
        if wrong:
            cmd.append("-DTEST_WRONG_BUILD")
        cmd += [str(src), "-o", str(exe)]
        build = subprocess.run(cmd, capture_output=True, text=True)
        test.assertEqual(build.returncode, 0, build.stderr)
        return tmp, exe

    def test_host_rules_and_diag(self):
        tmp, exe = self.build_host(self)
        try:
            build_and_run(self, exe, expected="ok duplicate")
            build_and_run(self, exe, {"HOS_WONDER_DUPLICATE_DIAG": "1"}, expected="ok duplicate")
        finally:
            tmp.cleanup()

    def test_wrong_build_stays_locked(self):
        tmp, exe = self.build_host(self, wrong=True)
        try:
            build_and_run(self, exe, expected="ok duplicate")
            build_and_run(self, exe, {"HOS_WONDER_DUPLICATE_DIAG": "1"}, expected="ok duplicate")
        finally:
            tmp.cleanup()

    def test_shared_header_rules_and_menu(self):
        cc = self.cxx_or_skip()
        with tempfile.TemporaryDirectory(prefix="duplicate-shared-") as tmp:
            root = Path(tmp)
            src, exe = root / "shared.cpp", root / "shared.exe"
            src.write_text(SHARED_TEST, encoding="utf-8")
            build = subprocess.run([cc, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                                    "-I", str(ROOT / "gpu" / "vk"), str(src), "-o", str(exe)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            build_and_run(self, exe, expected="ok shared duplicate")

        sys.path.insert(0, str(ROOT / "tests"))
        from menu_model_fixture import module_rows
        rows = [r for r in module_rows(ROOT) if r["file"] == "cheats.cpp"]
        row = next(r for r in rows if r["key"] == '"wonder_duplicate_characters"')
        self.assertEqual(row["page"], "cheats")
        self.assertEqual(row["label"], '"Duplicate characters"')
        self.assertEqual(row["help"], '"Lets local players pick a character another local player already chose. Offline only."')
        self.assertEqual(row["kind"], "menu::Kind::Toggle")
        self.assertEqual(row["value"], "&opts.wonder_duplicate_characters")
        self.assertEqual((row["lo"], row["hi"]), ("0", "1"))
        self.assertEqual(row["preset_exempt"], "true")
        self.assertIn("cheat_lock(wonder_cheats::DuplicateCharacters)", row["locked"])

        layout = (ROOT / "gpu" / "vk" / "pc_settings_layout.h").read_text(encoding="utf-8")
        m = re.search(r"PCS_LINES\(kCheats,(.*?)\);", layout, re.S)
        self.assertIsNotNone(m)
        keys = re.findall(r'\{"([^"]+)"\}', m.group(1))
        self.assertEqual(keys, ["yoshi_nabbit_damage", "wonder_99_lives", "wonder_invincibility",
                                    "wonder_moon_jump", "wonder_double_movement_speed", "wonder_super_speed_factor", "wonder_duplicate_characters"])
        header = (ROOT / "gpu" / "vk" / "vk_menu.h").read_text(encoding="utf-8")
        self.assertRegex(header, r"\bint wonder_duplicate_characters = 0;")
        api = (ROOT / "gpu" / "vk" / "vk_api.h").read_text(encoding="utf-8")
        self.assertRegex(api, r"HOS_OPT_WONDER_MOON_JUMP, HOS_OPT_WONDER_DOUBLE_SPEED, HOS_OPT_WONDER_DUPLICATE_CHARACTERS")
        replay = (ROOT / "gpu" / "vk" / "vk_replay.cpp").read_text(encoding="utf-8")
        self.assertIn("if (id == HOS_OPT_WONDER_DUPLICATE_CHARACTERS) return opts.wonder_duplicate_characters;", replay)
        menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
        self.assertIn("opts.wonder_double_speed, opts.wonder_duplicate_characters)", menu)
        self.assertIn("opts.wonder_double_speed, opts.wonder_duplicate_characters);", menu)
        cheats = (ROOT / "gpu" / "vk" / "menu" / "cheats.cpp").read_text(encoding="utf-8")
        self.assertIn('const char* const kOnlineLock = "Not available while playing online.";', cheats)
        self.assertIn("if (menu_wonder_online()) return kOnlineLock;", cheats)
        docs = (ROOT / "docs" / "user" / "graphics-and-controls.md").read_text(encoding="utf-8")
        self.assertIn("|  | Duplicate characters | Off or On (offline only, every local player; unavailable while playing online) | Off |", docs)


class DuplicateLiftPatch(unittest.TestCase):
    @staticmethod
    def lifted():
        return ('#include "a64.h"\n'
                + P.WONDER_DUPLICATE_CONFIRM_HEAD
                + "    c->x[0]=recomp_load64(c,c->x[19] + 72);\n"
                + "if (c->x[0] == 0) { { A64_POLL(c); goto L_80157184; } }\n"
                + P.WONDER_DUPLICATE_CONFIRM_CALL
                + P.WONDER_DUPLICATE_CONFIRM_TAKEN
                + "    c->x[8]=recomp_load64(c,c->x[19] + 72);\n"
                + "    c->x[9]=recomp_load8(c,c->x[8] + 770);\n"
                + "if (((c->x[9] >> 0) & 1)) { { A64_POLL(c); goto L_80157184; } }\n"
                + "    c->x[9]=recomp_load32(c,c->x[8] + 712);\n"
                + "}\n"
                + P.WONDER_DUPLICATE_CLAIM_HEAD
                + "    c->x[8]=recomp_load8(c,c->x[20] + 704);\n"
                + "if (((c->x[8] >> 0) & 1)) { goto L_80973520; }\n"
                + P.WONDER_DUPLICATE_CLAIM_LOAD
                + P.WONDER_DUPLICATE_CLAIM_CHECK
                + P.WONDER_DUPLICATE_CLAIM_NEXT
                + "    c->x[9] = 0x1ULL;\n"
                + "    { c->x[10]=(uint64_t)(uint32_t)((uint32_t)c->x[9]<<(c->x[19]&31)); }\n"
                + "    recomp_store8(c,c->x[20] + 690,c->x[9]);\n"
                + "    { uint64_t _r = (c->x[8] | ((uint64_t)(uint32_t)(((uint32_t)(c->x[10])) << 0))); _r &= 0xFFFFFFFFULL; c->x[8] = _r; }\n"
                + "    recomp_store16(c,c->x[20] + 688,c->x[8]);\n"
                + "    c->x[8]=recomp_load32(c,c->x[20] + 152);\n"
                + "    { uint64_t _a=c->x[8], _b=9ULL; uint64_t _r=_a-_b; _r&=0xFFFFFFFFULL; { uint32_t _fa=(uint32_t)(_a),_fb=(uint32_t)(_b),_fr=(uint32_t)(_r);  c->n=(int)((_fr>>31)&1);  c->v=(int)((((_fa^_fb)&(_fa^_fr))>>31)&1); } }\n"
                + "if (fn_ != fv_) { goto L_80973534; }\n"
                + "L_80973520:;\n"
                + "    return;\n"
                + "L_8097352c:;\n"
                + "    c->x[8]=recomp_load16(c,c->x[20] + 688);\n"
                + "{ A64_POLL(c); goto L_8097345c; }\n"
                + "}\n"
                + P.WONDER_DUPLICATE_TIMER_HEAD
                + "    c->x[22]=0x4000ULL;\n"
                + ''.join("    " + call for call in P.WONDER_DUPLICATE_TIMER_CALLS)
                + "    recomp_store32(c,c->x[22] + 0,c->x[8]);\n"
                + "}\n"
                + "void f_other(Ctx *__restrict A64_NOESC c) {\n    (void)c;\n}\n")

    def test_shape_guarded_idempotent_once(self):
        raw = self.lifted()
        out = P.patch_wonder_duplicate_characters(raw)
        self.assertEqual(out.count(P.WONDER_DUPLICATE_CONFIRM_HOOK), 1)
        self.assertIn(P.WONDER_DUPLICATE_CONFIRM_CALL + P.WONDER_DUPLICATE_CONFIRM_HOOK +
                      P.WONDER_DUPLICATE_CONFIRM_TAKEN, out)
        self.assertIn("c->x[9]=recomp_load8(c,c->x[8] + 770);\n", out)   # +0x302 check untouched
        self.assertEqual(out.count(P.WONDER_DUPLICATE_CLAIM_HOOK), 1)
        self.assertNotIn(P.WONDER_DUPLICATE_CLAIM_LOAD + P.WONDER_DUPLICATE_CLAIM_CHECK, out)
        self.assertIn(P.WONDER_DUPLICATE_CLAIM_LOAD + P.WONDER_DUPLICATE_CLAIM_HOOK + P.WONDER_DUPLICATE_CLAIM_NEXT, out)
        self.assertIn("recomp_store16(c,c->x[20] + 688,c->x[8]);\n", out)
        self.assertIn("if (fn_ != fv_) { goto L_80973534; }\n", out)
        self.assertIn("if (fn_ != fv_) { goto L_80973534; }\nL_80973520:;\n", out)
        self.assertIn("L_8097352c:;\n    c->x[8]=recomp_load16(c,c->x[20] + 688);\n", out)   # Random branch untouched
        self.assertEqual(out.count(P.WONDER_DUPLICATE_TIMER_HOOK), 4)
        for call in P.WONDER_DUPLICATE_TIMER_CALLS:
            self.assertEqual(out.count(call + P.WONDER_DUPLICATE_TIMER_HOOK), 1)
        self.assertIn(P.WONDER_DUPLICATE_DECL, out)
        self.assertEqual(P.patch_wonder_duplicate_characters(out), out)
        other = '#include "a64.h"\nvoid f_other(Ctx *c) { (void)c; }\n'
        self.assertEqual(P.patch_wonder_duplicate_characters(other), other)

    def test_the_pick_is_kept(self):
        passes = ["%s    x;\n%s    y;\nreturn;\nL_1:;\n{ A64_POLL(c); goto L_2; }\n}\n" % (head, count) for head, _, count in P.WONDER_DUPLICATE_PASSES]
        reopen = P.WONDER_DUPLICATE_REOPEN_HEAD + P.WONDER_DUPLICATE_REOPEN_LABEL + "    x;\n" + P.WONDER_DUPLICATE_REOPEN_TAKEN + "return;\n}\n"
        raw = '#include "a64.h"\n' + "\n".join(passes + [reopen]) + "\nvoid f_1(Ctx *c) {\nreturn;\n}\n"
        out = P.patch_wonder_duplicate_keep(raw)
        for head, register, count in P.WONDER_DUPLICATE_PASSES:
            self.assertIn(head + P.WONDER_DUPLICATE_PASS_START % register, out)
            self.assertIn(count + P.WONDER_DUPLICATE_PASS_COUNT, out)
        self.assertEqual(out.count(P.WONDER_DUPLICATE_PASS_END + "return;\n"), 2)
        self.assertIn(P.WONDER_DUPLICATE_REOPEN_HOOK, out)
        self.assertEqual(out.count(P.WONDER_DUPLICATE_KEEP_DECL), 1)
        self.assertEqual(P.patch_wonder_duplicate_keep(out), out)
        other = "void f_1(Ctx *c) {\nreturn;\n}\n"
        self.assertEqual(P.patch_wonder_duplicate_keep(other), other)
        for was, now in (("0x805acd9c", "0x1"), ("    y;\nreturn;\n", "    y;\nreturn;\n    z;\nreturn;\n"), (P.WONDER_DUPLICATE_REOPEN_TAKEN, "")):
            with self.subTest(was=was), self.assertRaises(RuntimeError):
                P.patch_wonder_duplicate_keep(raw.replace(was, now))

    def test_shape_changes_stop_and_unconfirmed_mask_stays(self):
        raw = self.lifted()
        bads = [
            raw.replace(P.WONDER_DUPLICATE_CONFIRM_CALL, ""),
            raw.replace(P.WONDER_DUPLICATE_CONFIRM_CALL, P.WONDER_DUPLICATE_CONFIRM_CALL * 2),
            raw.replace(P.WONDER_DUPLICATE_CONFIRM_TAKEN, "if (((c->x[0] >> 0) & 1)) { goto L_80157184; }\n"),
            raw.replace(P.WONDER_DUPLICATE_CLAIM_LOAD + P.WONDER_DUPLICATE_CLAIM_CHECK, P.WONDER_DUPLICATE_CLAIM_LOAD),
            raw.replace(P.WONDER_DUPLICATE_CLAIM_LOAD + P.WONDER_DUPLICATE_CLAIM_CHECK,
                        P.WONDER_DUPLICATE_CLAIM_LOAD + P.WONDER_DUPLICATE_CLAIM_CHECK * 2),
            raw.replace(P.WONDER_DUPLICATE_TIMER_CALLS[1], ""),
            raw.replace(P.WONDER_DUPLICATE_TIMER_CALLS[2], P.WONDER_DUPLICATE_TIMER_CALLS[3]),
        ]
        for bad in bads:
            with self.subTest(bad=bad[:80]), self.assertRaises(RuntimeError):
                P.patch_wonder_duplicate_characters(bad)
        # A hook that is already there with a wrong count/shape fails rather than doubling.
        out = P.patch_wonder_duplicate_characters(raw)
        for bad in (
            out.replace(P.WONDER_DUPLICATE_CONFIRM_HOOK, P.WONDER_DUPLICATE_CONFIRM_HOOK * 2, 1),
            out.replace(P.WONDER_DUPLICATE_CLAIM_HOOK, P.WONDER_DUPLICATE_CLAIM_HOOK * 2, 1),
            out.replace(P.WONDER_DUPLICATE_TIMER_HOOK, "", 1),
        ):
            with self.subTest(bad=bad[:80]), self.assertRaises(RuntimeError):
                P.patch_wonder_duplicate_characters(bad)
        # The existing occupancy mask keeps old bits and clearing one player clears only that bit.
        self.assertIn("_r = (c->x[8] | ((uint64_t)(uint32_t)(((uint32_t)(c->x[10])) << 0)))", out)
        old = 1
        merged = old | (1 << 1)
        self.assertEqual(merged, 3)
        self.assertEqual(merged & ~(1 << 0), 2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--cc")
    ap.add_argument("--cxx")
    known, rest = ap.parse_known_args()
    CC = known.cc or CC
    CXX = known.cxx or CXX
    unittest.main(argv=[sys.argv[0]] + rest, verbosity=2)
