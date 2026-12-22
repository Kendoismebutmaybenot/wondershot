"""Super Speed: REA-verified target hook rules, host helper behavior and the shared settings rules.

No game code or game files: host/wonder_speed.c runs over made-up guest memory, nx2/oot_patches.py runs over a small
synthetic lifted f_815aa9d0, and the shared gpu/vk/wonder_cheats.h rules are compiled and run.
"""
import argparse
import os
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
static uint64_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, mem + a, 4); return v; }
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, mem + a, 8); return v; }
static void hos_log(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); vsnprintf(last_log, sizeof last_log, fmt, ap); va_end(ap); log_count++;
}
'''

HOST_TEST = r'''
#ifndef WONDER_CHEAT_BUILD_ID
#define WONDER_CHEAT_BUILD_ID "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
#endif
#include "host/wonder_speed.c"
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
static int diag_expected(void) { const char *e = getenv("HOS_WONDER_SUPER_SPEED_DIAG"); return e && *e && strcmp(e, "0") && strcmp(e, "off"); }
static int test_on(void) {   /* (the verified build scales; any other build fails closed) */
#ifdef TEST_WRONG_BUILD
    return 0;
#else
    return 1;
#endif
}

enum { A_ACTION = 0x1000, A_ACTOR = 0x2000, A_IDPTR = 0x3000, A_LIST = 0x4000, A_PLAYER = 0x5000,
       A_SPECIAL = 0x6000, A_SLOT4F = 0x6400, A_INPUT = 0x6800, G_MANAGER = 0x7000, M_HOLDER = 0x7100,
       M_MANAGER = 0x7200 };
static void put8(uint64_t a, uint32_t v) { mem[a] = (uint8_t)v; }
static void put32(uint64_t a, uint32_t v) { uint32_t w = v; memcpy(mem + a, &w, 4); }
static void put64(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }
static uint32_t bits(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }
static float from_bits(uint32_t b) { float f; memcpy(&f, &b, 4); return f; }

static unsigned expected_logs;
static void note_scaled(uint32_t slot) {   /* (a line for what changed and a while after, naming the player; none when off) */
    if (!diag_expected()) {
        assert(log_count == (int)expected_logs);
        return;
    }
    assert(log_count >= (int)expected_logs && log_count > 0);
    if (log_count > (int)expected_logs) {
        char needle[32];
        snprintf(needle, sizeof needle, "Super Speed P%u ", slot + 1u);
        assert(strstr(last_log, needle) != NULL);
        assert(strstr(last_log, "scaled 1") != NULL);
    }
    expected_logs = (unsigned)log_count;
}

static uint32_t call(uint64_t action, uint32_t w26, uint32_t other, uint32_t prior, uint32_t target) {
    return hos_wonder_super_speed_target(&ctx, action, w26, other, prior, target, G_MANAGER);
}

/* Every call also proves the host helper is read-only. */
static uint32_t call_ro(uint64_t action, uint32_t w26, uint32_t other, uint32_t prior, uint32_t target) {
    uint8_t before[sizeof mem];
    memcpy(before, mem, sizeof mem);
    uint32_t r = call(action, w26, other, prior, target);
    assert(memcmp(before, mem, sizeof mem) == 0);
    return r;
}

/* manager+0x1808 active local players, manager+0x1804 active player handles, manager+0x1088 local flags, and
   manager+0x780 remote/non-local registration bytes. The action's input and PlayerComponent get PlayerNo slot. */
static void set_players(unsigned n, unsigned slot) {
    put32(M_MANAGER + 0x1808, n);
    put32(M_MANAGER + 0x1804, n);
    for (unsigned i = 0; i < 12; i++) {
        put32(M_MANAGER + 0x1088 + i * 4, i < n ? 1u : 0u);
        put8(M_MANAGER + 0x780 + i * 0x68 + 0x60, 0);
    }
    put32(A_INPUT + 0xc8, slot);
    put32(A_PLAYER + 0xc8, slot);
}

static void setup(void) {
    memset(mem, 0, sizeof mem);
    memset(options, 0, sizeof options);
    online = 0;
    options[HOS_OPT_WONDER_DOUBLE_SPEED] = 1;
    put64(A_ACTION + 0x40, A_ACTOR);
    put64(A_ACTION + 0x38, A_IDPTR | 1ULL);   /* tagged pointer; low bits masked */
    put32(A_IDPTR, 0x10);
    put32(A_ACTOR + 0x208, 0x40);
    put64(A_ACTOR + 0x210, A_LIST);
    put64(A_LIST + 0x21 * 8, A_INPUT);        /* input component: PlayerNo +0xc8 */
    put64(A_LIST + 0x24 * 8, A_PLAYER);       /* PlayerComponent: PlayerNo +0xc8 */
    put32(A_PLAYER + 0xd0, 0);                /* any character */
    put32(A_PLAYER + 0x11e8, 0);              /* normal ground */
    put64(A_PLAYER + 0xa28, A_SPECIAL);
    put8(A_SPECIAL + 0x344, 0);
    put64(G_MANAGER, M_HOLDER);
    put64(M_HOLDER + 0x50, M_MANAGER);
    set_players(1, 0);
}

/* The action's way to its movement's states (host/wonder_air.h), the current one of this kind: 1 the air */
static void air(uint32_t kind) {
    put64(A_ACTION + 8, 0x18000), put64(0x18008, 0x18100), put64(0x18100 + 0x1f0, 0x18400);
    put32(0x18400 + 0x208, 0x40), put64(0x18400 + 0x210, 0x18700), put64(0x18750, 0x18780), put64(0x187a0, 0x187c0);
    put64(0x187d0, 0x18800), put64(0x18808, 0x18820), put64(0x18868, 0x18880);
    put64(0x18880 + 0x40, 0x18900), put32(0x18880 + 0x50, 1);
    put64(0x18900, G_MANAGER - 0x83b22fa0ULL + 0x83724bc0ULL), put32(0x18910, kind);
}
static void expect_scaled_slot(uint32_t slot, uint32_t other, uint32_t prior, uint32_t target, uint32_t expect) {
    assert(call_ro(A_ACTION, 1, other, prior, target) == expect);
    note_scaled(slot);
}

static void expect_same(uint32_t target) {
    int logs = log_count;
    assert(call_ro(A_ACTION, 1, 0, bits(4.0f), target) == target);
    assert(diag_expected() || log_count == logs);
    expected_logs = (unsigned)log_count;   /* a rejected actor never logs */
}

static void test_rules(void) {
    const uint32_t walk = bits(5.625f), run = bits(12.0f), slope = bits(5.310f), neg = bits(-5.625f);
    if (!test_on()) {
        setup(); assert(call_ro(A_ACTION, 1, 0, bits(5.625f), walk) == walk);
        setup(); set_players(4, 3); assert(call_ro(A_ACTION, 1, 0, bits(5.625f), walk) == walk);
        setup(); online = 1; assert(call_ro(A_ACTION, 1, 0, bits(5.625f), walk) == walk);
        assert(log_count == 0);
        puts("ok speed");
        return;
    }
    /* 1, 2, 3 and 4 local players: every local player slot is scaled, and diagnostics name that slot. */
    for (unsigned n = 1; n <= 4; n++) {
        setup();
        set_players(n, n - 1);
        expect_scaled_slot(n - 1, 0, bits(5.625f), walk, bits(11.25f));
    }
    for (unsigned n = 1; n <= 4; n++) {
        for (unsigned slot = 0; slot < n; slot++) {
            setup();
            set_players(n, slot);
            expect_scaled_slot(slot, 0, bits(5.625f), walk, bits(11.25f));
        }
    }
    setup();
    uint8_t before[sizeof mem]; memcpy(before, mem, sizeof mem);
    expect_scaled_slot(0, 0, bits(5.625f), walk, bits(11.25f));
    expect_scaled_slot(0, 0, bits(12.0f), run, bits(24.0f));
    expect_scaled_slot(0, 0, bits(5.310f), slope, bits(10.620f));
    expect_scaled_slot(0, 0, bits(-5.625f), neg, bits(-11.25f));
    expect_scaled_slot(0, 0x80000000u, bits(4.0f), walk, bits(11.25f));  /* -0.0 other is zero */
    expect_scaled_slot(0, 0, bits(4.0f), bits(0.0f), bits(0.0f));
    /* slope state 2 is allowed */
    put32(A_PLAYER + 0x11e8, 2);
    expect_scaled_slot(0, 0, bits(5.310f), slope, bits(10.620f));
    /* Not based on a magic speed value: unrelated normal finite targets scale once */
    put32(A_PLAYER + 0x11e8, 0);
    expect_scaled_slot(0, 0, bits(0.5f), bits(0.25f), bits(0.5f));
    expect_scaled_slot(0, 0, bits(7.0f), bits(3.125f), bits(6.25f));
    /* non-finite stays unchanged even when eligible */
    expect_scaled_slot(0, 0, bits(1.0f), 0x7fc00000u, 0x7fc00000u);
    expect_scaled_slot(0, 0, bits(1.0f), 0x7f800000u, 0x7f800000u);
    assert(memcmp(before, mem, sizeof mem) == 0);

    /* gate rejections: option, offline, local/all-local player registry, components, action, surface, special */
    setup(); options[HOS_OPT_WONDER_DOUBLE_SPEED] = 0; expect_same(walk);
    setup(); online = 1; expect_same(walk);
    setup(); set_players(4, 2); online = 1; expect_same(walk);   /* online or Local Wireless: never scaled */
    setup(); put32(A_PLAYER + 0xc8, 1); expect_same(walk);       /* PlayerNo and input component disagree */
    setup(); put32(A_INPUT + 0xc8, 1); expect_same(walk);        /* input component and PlayerComponent disagree */
    setup(); put32(M_MANAGER + 0x1808, 0); put32(M_MANAGER + 0x1804, 0); expect_same(walk);
    setup(); put32(M_MANAGER + 0x1808, 2); put32(M_MANAGER + 0x1804, 2); expect_same(walk);
    setup(); put32(M_MANAGER + 0x1808, 5); put32(M_MANAGER + 0x1804, 5); expect_same(walk);
    setup(); put32(M_MANAGER + 0x1804, 2); expect_same(walk);    /* some other active player is not local */
    setup(); put32(M_MANAGER + 0x1088, 0); expect_same(walk);    /* local flag not set */
    setup(); set_players(2, 0); put8(M_MANAGER + 0x780 + 3 * 0x68 + 0x60, 1); expect_same(walk);
    setup(); set_players(2, 1); put32(M_MANAGER + 0x1088 + 5 * 4, 1); expect_same(walk);
    setup(); set_players(2, 1); put32(A_INPUT + 0xc8, 0x81u); expect_same(walk);   /* bit 7: non-local */
    setup(); put32(A_INPUT + 0xc8, 0x80u); expect_same(walk);
    setup(); put32(A_INPUT + 0xc8, 12u); put32(A_PLAYER + 0xc8, 12u); expect_same(walk);
    setup(); put64(A_LIST + 0x21 * 8, 0); expect_same(walk);     /* no input component: AI/demo/ghost actor */
    setup(); put64(A_LIST + 0x24 * 8, 0); expect_same(walk);
    setup(); put32(A_ACTOR + 0x208, 0x24); expect_same(walk);
    setup(); put32(A_ACTOR + 0x208, 0x101); expect_same(walk);
    setup(); put64(A_ACTOR + 0x210, 0); expect_same(walk);
    setup(); put64(A_LIST + 0x24 * 8, 0); expect_same(walk);
    setup(); put32(A_IDPTR, 0x33); expect_same(walk);
    setup(); put32(A_IDPTR, 0x34); expect_same(walk);
    setup(); put32(A_PLAYER + 0x11e8, 1); expect_same(walk);
    setup(); put32(A_PLAYER + 0x11e8, 3); expect_same(walk);
    setup(); put32(A_PLAYER + 0x11e8, 4); expect_same(walk);
    setup(); put32(A_PLAYER + 0x11e8, 5); expect_same(walk);
    setup(); put8(A_SPECIAL + 0x344, 1); expect_same(walk);
    setup(); put64(A_PLAYER + 0xa28, 0); expect_same(walk);
    setup(); put32(A_ACTOR + 0x208, 0x50); put64(A_LIST + 0x278, A_SLOT4F); put8(A_SLOT4F + 0x4b, 1);
    expect_same(walk);
    setup(); put32(A_ACTOR + 0x208, 0x50); put64(A_LIST + 0x278, A_SLOT4F); put8(A_SLOT4F + 0x4b, 0);
    expect_scaled_slot(0, 0, bits(5.625f), walk, bits(11.25f));
    setup(); put64(A_LIST, A_SLOT4F); put8(A_SLOT4F + 0x4b, 1);
    expect_same(walk);
    setup(); assert(call_ro(A_ACTION, 0, 0, bits(4.0f), walk) == walk);
    setup(); assert(call_ro(A_ACTION, 2, 0, bits(4.0f), walk) == walk);
    setup(); assert(call_ro(A_ACTION, 1, bits(1.0f), bits(4.0f), walk) == walk);
    setup(); assert(call_ro(0, 1, 0, bits(4.0f), walk) == walk);
    setup(); put64(A_ACTION + 0x40, 0); expect_same(walk);
    setup(); put64(A_ACTION + 0x38, 0); expect_same(walk);
    /* in the air: an ordinary jump or fall is as fast, with its limit; another movement, or none known, is not */
    setup(); put32(A_PLAYER + 0x11e8, 5); air(1);
    assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == bits(24.0f));
    assert(hos_wonder_super_speed_limit(&ctx, A_ACTION, bits(13.0f), G_MANAGER) == bits(26.0f));
    assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.5f), 0, G_MANAGER) == bits(1.0f));
    options[HOS_OPT_WONDER_SPEED_FACTOR] = 10;                         /* the Speed row; the step with the target, so as soon there */
    assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == bits(120.0f));
    assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.5f), 0, G_MANAGER) == bits(5.0f));
    assert(call_ro(A_ACTION, 0, 0, bits(4.0f), bits(0.0f)) == bits(0.0f));   /* and stops as soon */
    assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.5f), 0, G_MANAGER) == bits(5.0f));
    options[HOS_OPT_WONDER_SPEED_FACTOR] = 99, assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == bits(120.0f));
    options[HOS_OPT_WONDER_SPEED_FACTOR] = 0;
    assert(hos_wonder_super_speed_limit(&ctx, A_ACTION + 0x100, bits(13.0f), G_MANAGER) == bits(13.0f));
    assert(call_ro(A_ACTION, 0, bits(1.0f), bits(4.0f), run) == run);   /* pushed by something else: and so is its limit */
    assert(hos_wonder_super_speed_limit(&ctx, A_ACTION, bits(13.0f), G_MANAGER) == bits(13.0f));
    assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.5f), 0, G_MANAGER) == bits(0.5f));
    assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == bits(24.0f));
    online = 1; assert(hos_wonder_super_speed_limit(&ctx, A_ACTION, bits(13.0f), G_MANAGER) == bits(13.0f)); online = 0;
    options[HOS_OPT_WONDER_DOUBLE_SPEED] = 0; assert(hos_wonder_super_speed_limit(&ctx, A_ACTION, bits(13.0f), G_MANAGER) == bits(13.0f));
    /* a jump from standing: the game's step is none at its own top speed, and the speed went no further */
    for (int way = -1; way <= 1; way += 2) {
        setup(); air(1); options[HOS_OPT_WONDER_SPEED_FACTOR] = 4;
        float now = 0, was = -1;
        int frames = 0;
        for (; now != was && frames < 200; frames++) {
            const float own = now < 2.2f ? 0.3f : now < 5.6f ? 0.1125f : 0.0f;
            const float to = from_bits(call_ro(A_ACTION, 0, 0, bits(way * now), bits(way * 5.625f)));
            assert(to == way * 22.5f);
            const float step = from_bits(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(own), 0, G_MANAGER));
            was = now, now = now + step < 22.5f ? now + step : 22.5f;
        }
        assert(now == 22.5f && frames < 45);
        call_ro(A_ACTION, 0, 0, bits(way * 6.0f), bits(way * 5.625f));
        assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.0f), 1, G_MANAGER) == bits(0.0f));   /* (held by the game: a wall jump) */
        assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.3f), 0, G_MANAGER) == bits(0.3f * 4));
        call_ro(A_ACTION, 0, 0, bits(way * 3.0f), bits(way * 5.625f));                                  /* (none below the top is the game's own doing) */
        assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.0f), 0, G_MANAGER) == bits(0.0f));
        call_ro(A_ACTION, 0, 0, bits(way * 6.0f), bits(0.0f));                                          /* (let go) */
        assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.0f), 0, G_MANAGER) == bits(0.0f));
        call_ro(A_ACTION, 1, 0, bits(way * 6.0f), bits(way * 5.625f));                                  /* (on the ground the game's own) */
        assert(hos_wonder_super_speed_step(&ctx, A_ACTION, bits(0.0f), 0, G_MANAGER) == bits(0.0f));
    }
    setup(); air(2); assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == run);
    setup(); air(1); put64(0x18900, 0x1234560); assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == run);
    setup(); air(1); put32(A_IDPTR, 0x33); assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == run);
    setup(); air(1); put8(A_SPECIAL + 0x344, 1); assert(call_ro(A_ACTION, 0, 0, bits(4.0f), run) == run);
    /* final whole-memory read-only check after a scaled call */
    setup();
    memcpy(before, mem, sizeof mem);
    assert(call_ro(A_ACTION, 1, 0, bits(5.625f), walk) == bits(11.25f));
    assert(memcmp(before, mem, sizeof mem) == 0);
    puts("ok speed");
}
int main(void) {
    test_rules();
    return 0;
}
'''

PURE_TEST = r'''
#include "wonder_speed.h"
#include <cassert>
#include <cstdio>
#include <cstring>
int main() {
    assert(wonder_speed_action_id_ok(0x10));
    assert(wonder_speed_action_id_ok(0x32) && !wonder_speed_action_id_ok(0x33) && !wonder_speed_action_id_ok(0x34));
    assert(wonder_speed_other_zero(0) && wonder_speed_other_zero(0x80000000u) && !wonder_speed_other_zero(0x3f800000u));
    assert(wonder_speed_surface_ok(0) && wonder_speed_surface_ok(2));
    assert(!wonder_speed_surface_ok(-1) && !wonder_speed_surface_ok(1) && !wonder_speed_surface_ok(4) && !wonder_speed_surface_ok(5));
    assert(wonder_speed_player_slot_ok(0) && wonder_speed_player_slot_ok(11));
    assert(!wonder_speed_player_slot_ok(12) && !wonder_speed_player_slot_ok(0x80));
    assert(wonder_speed_local_count_ok(1) && wonder_speed_local_count_ok(4));
    assert(!wonder_speed_local_count_ok(0) && !wonder_speed_local_count_ok(5));
    uint32_t b;
    float f;
    f = 5.625f; memcpy(&b, &f, 4); b = wonder_speed_scale_target_bits(b, 2.0f); memcpy(&f, &b, 4);
    assert(f == 11.25f);
    f = -5.625f; memcpy(&b, &f, 4); b = wonder_speed_scale_target_bits(b, 2.0f); memcpy(&f, &b, 4);
    assert(f == -11.25f);
    assert(wonder_speed_scale_target_bits(0x7fc00000u, 2.0f) == 0x7fc00000u);
    assert(wonder_speed_should_scale(1,1,1,1,1,0x10,0,0,0,0));
    assert(wonder_speed_should_scale(1,1,1,1,1,0x10,0,2,0,0));
    const int good[9] = {1,1,1,1,1,0x10,0,0,0};
    for (int i = 0; i < 5; i++) {   /* each yes/no gate off, alone, stops it */
        int args[9]; memcpy(args, good, sizeof args);
        args[i] = 0;
        assert(!wonder_speed_should_scale(args[0],args[1],args[2],args[3],args[4],(uint32_t)args[5],
                                          (uint32_t)args[6],(uint32_t)args[7],args[8],0));
    }
    assert(!wonder_speed_should_scale(1,1,1,1,0,0x10,0,0,0,0));
    assert(!wonder_speed_should_scale(1,1,1,1,2,0x10,0,0,0,0));
    assert(!wonder_speed_should_scale(1,1,1,1,1,0x33,0,0,0,0));
    assert(!wonder_speed_should_scale(1,1,1,1,1,0x34,0,0,0,0));
    assert(!wonder_speed_should_scale(1,1,1,1,1,0x10,1,0,0,0));
    for (int s = -1; s <= 5; s++) if (s != 0 && s != 2)
        assert(!wonder_speed_should_scale(1,1,1,1,1,0x10,0,s,0,0));
    assert(!wonder_speed_should_scale(1,1,1,1,1,0x10,0,0,1,0));
    assert(wonder_speed_should_scale(1,1,1,1,1,0x10,0,0,0,0));
    assert(wonder_speed_should_scale(1,1,1,1,0,0x10,0,5,0,1));    /* in the air no surface counts */
    assert(!wonder_speed_should_scale(1,1,1,1,0,0x33,0,0,0,1) && !wonder_speed_should_scale(1,1,1,1,0,0x10,0x3f800000u,0,0,1));
    assert(!wonder_speed_should_scale(1,1,1,1,0,0x10,0,0,1,1) && !wonder_speed_should_scale(1,1,1,1,1,0x10,0,1,0,1));
    puts("ok pure speed");
    return 0;
}
'''

SHARED_TEST = r'''
#include "wonder_cheats.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
using namespace mkwvk::wonder_cheats;
int main() {
    assert(runtime_verified(Lives) && runtime_verified(Invincibility) && runtime_verified(MoonJump));
    assert(runtime_verified(DoubleMovementSpeed) && runtime_verified(DuplicateCharacters));
    int lives = 1, inv = 1, moon = 1, speed = 1, duplicate = 1;
    assert(!sanitize_new_options(lives, inv, moon, speed, duplicate));   /* a saved On survives a reload */
    assert(lives == 1 && inv == 1 && moon == 1 && speed == 1 && duplicate == 1);
    assert(clear_options(lives, inv, moon, speed, duplicate));
    assert(lives == 0 && inv == 0 && moon == 0 && speed == 0 && duplicate == 0);
    puts("ok shared");
    return 0;
}
'''


def build_and_run(test, cmd, env_add=None, expected=None, cwd=None):
    env = dict(os.environ)
    env.pop("HOS_WONDER_SUPER_SPEED_DIAG", None)
    if env_add:
        env.update(env_add)
    run = subprocess.run([str(cmd)], capture_output=True, text=True, env=env, cwd=cwd)
    test.assertEqual(run.returncode, 0, run.stdout + run.stderr)
    if expected is not None:
        test.assertEqual(run.stdout.strip(), expected)


class SuperSpeedRules(unittest.TestCase):
    def test_limit_patch(self):
        body = P.WONDER_SUPER_SPEED_LIMIT_HEAD + "    x;\n" + P.WONDER_SUPER_SPEED_LIMIT_LABEL + P.WONDER_SUPER_SPEED_LIMIT_LOAD + "}\n"
        out = P.patch_wonder_super_speed_limit('#include "a64.h"\n' + body)
        self.assertIn(P.WONDER_SUPER_SPEED_LIMIT_LABEL + P.WONDER_SUPER_SPEED_LIMIT_HOOK + P.WONDER_SUPER_SPEED_LIMIT_LOAD, out)
        self.assertEqual(out.count(P.WONDER_SUPER_SPEED_LIMIT_DECL), 1)
        self.assertEqual(P.patch_wonder_super_speed_limit(out), out)
        self.assertEqual(P.patch_wonder_super_speed_limit("void f_1(Ctx *c) {}\n"), "void f_1(Ctx *c) {}\n")
        with self.assertRaises(RuntimeError):
            P.patch_wonder_super_speed_limit('#include "a64.h"\n' + body.replace("L_815ab168", "L_1"))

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
        with tempfile.TemporaryDirectory(prefix="super-speed-pure-") as tmp:
            root = Path(tmp)
            src, exe = root / "pure.cpp", root / "pure.exe"
            src.write_text(PURE_TEST, encoding="utf-8")
            build = subprocess.run([cc, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                                    "-I", str(ROOT / "host"), str(src), "-o", str(exe)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            build_and_run(self, exe, expected="ok pure speed")

    def build_host(self, test, wrong=False):
        cc = self.cc_or_skip()
        tmp = tempfile.TemporaryDirectory(prefix="super-speed-host-")
        root = Path(tmp.name)
        host, vk = root / "host", root / "gpu" / "vk"
        (vk / "compat").mkdir(parents=True)
        host.mkdir()
        shutil.copy(ROOT / "host" / "wonder_speed.c", host / "wonder_speed.c")
        shutil.copy(ROOT / "host" / "wonder_air.h", host / "wonder_air.h")
        shutil.copy(ROOT / "host" / "wonder_speed.h", host / "wonder_speed.h")
        shutil.copy(ROOT / "gpu" / "vk" / "compat" / "longshot_env.h", vk / "compat" / "longshot_env.h")
        (host / "hos.h").write_text(HOS_H, encoding="utf-8")
        (vk / "vk_api.h").write_text(
            "enum { HOS_OPT_WONDER_DOUBLE_SPEED = 907, HOS_OPT_WONDER_SPEED_FACTOR = 975 };\n", encoding="utf-8")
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

    def test_host_gate_and_scaling(self):
        tmp, exe = self.build_host(self)
        try:
            build_and_run(self, exe, expected="ok speed")
            build_and_run(self, exe, {"HOS_WONDER_SUPER_SPEED_DIAG": "1"}, expected="ok speed")
        finally:
            tmp.cleanup()

    def test_wrong_build_stays_locked(self):
        tmp, exe = self.build_host(self, wrong=True)
        try:
            build_and_run(self, exe, expected="ok speed")
            build_and_run(self, exe, {"HOS_WONDER_SUPER_SPEED_DIAG": "1"}, expected="ok speed")
        finally:
            tmp.cleanup()

    def test_shared_test_gate_both_menus(self):
        cc = self.cxx_or_skip()
        with tempfile.TemporaryDirectory(prefix="super-speed-shared-") as tmp:
            root = Path(tmp)
            src, exe = root / "shared.cpp", root / "shared.exe"
            src.write_text(SHARED_TEST, encoding="utf-8")
            build = subprocess.run([cc, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                                    "-I", str(ROOT / "gpu" / "vk"), str(src), "-o", str(exe)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            build_and_run(self, exe, expected="ok shared")
        header = (ROOT / "gpu" / "vk" / "wonder_cheats.h").read_text(encoding="utf-8")
        self.assertNotIn("HOS_WONDER_SUPER_SPEED_TEST", header)
        replay = (ROOT / "gpu" / "vk" / "vk_replay.cpp").read_text(encoding="utf-8")
        self.assertIn("if (id == HOS_OPT_WONDER_DOUBLE_SPEED) return opts.wonder_double_speed;", replay)
        cheats = (ROOT / "gpu" / "vk" / "menu" / "cheats.cpp").read_text(encoding="utf-8")
        self.assertIn('cheat_lock(wonder_cheats::DoubleMovementSpeed)', cheats)
        menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
        self.assertIn("wonder_cheats::sanitize_new_options(opts.wonder_lives, opts.wonder_invincibility, "
                      "opts.wonder_moon_jump,", menu)
        self.assertIn("opts.wonder_double_speed, opts.wonder_duplicate_characters)", menu)


class SuperSpeedLiftPatch(unittest.TestCase):
    @staticmethod
    def lifted():
        return ('#include "a64.h"\n'
                + P.WONDER_SUPER_SPEED_HEAD
                + "L_815aac3c:;\n"
                + "    a64_vset64(c->vreg[10],0x0ULL);\n"
                + P.WONDER_SUPER_SPEED_LABEL
                + "    c->x[8]=recomp_load64(c,c->x[21] + 160);\n"
                + "    { uint32_t _n[4],_m[4],_r[4]={0};memcpy(_n,c->vreg[11],16);memcpy(_m,c->vreg[0],16);\n"
                + "    {uint64_t _a=_n[0],_b=_m[0],_v=0;_v=a64_fpx_add32_add32(c,_a,_b);_r[0]=(uint32_t)_v;}\n"
                + "    a64_vst16(c->vreg[1],_r);}\n"
                + "    { uint64_t _r = c->x[8] & 0xfffffffffffffffcULL; c->x[8] = _r; }\n"
                + P.WONDER_SUPER_SPEED_LOAD
                + "    { if (!a64_fcmp32(c,c->vreg[1],c->vreg[2])) { c->n=0; } }\n"
                + "}\n"
                + "void f_other(Ctx *__restrict A64_NOESC c) {\n    (void)c;\n}\n")

    def test_shape_guarded_idempotent_once(self):
        raw = self.lifted()
        out = P.patch_wonder_super_speed(raw)
        self.assertEqual(out.count(P.WONDER_SUPER_SPEED_HOOK), 1)
        self.assertEqual(out.count(P.WONDER_SUPER_SPEED_LOAD), 1)
        self.assertEqual(out.count(P.WONDER_SUPER_SPEED_CALL), 2)  # declaration and call
        self.assertIn(P.WONDER_SUPER_SPEED_LOAD + P.WONDER_SUPER_SPEED_HOOK, out)
        self.assertIn(P.WONDER_SUPER_SPEED_DECL, out)
        self.assertIn("    c->x[8]=recomp_load64(c,c->x[21] + 160);\n", out)
        self.assertIn("    { uint64_t _r = c->x[8] & 0xfffffffffffffffcULL; c->x[8] = _r; }\n", out)
        self.assertIn("    { if (!a64_fcmp32(c,c->vreg[1],c->vreg[2])) { c->n=0; } }\n", out)
        self.assertEqual(P.patch_wonder_super_speed(out), out)
        for older in (P.WONDER_SUPER_SPEED_HOOK_NO_HOLD, P.WONDER_SUPER_SPEED_HOOK_OLD):   # (a lift file an earlier build patched)
            was = out.replace(P.WONDER_SUPER_SPEED_HOOK, older).replace(
                "super_speed_step(Ctx *, uint64_t, uint32_t, uint32_t, uint64_t)", "super_speed_step(Ctx *, uint64_t, uint32_t, uint64_t)")
            now = P.patch_wonder_super_speed(was)
            self.assertEqual((now.count(P.WONDER_SUPER_SPEED_HOOK), now.count("hos_wonder_super_speed_step(c,")), (1, 1))
            self.assertNotIn(P.WONDER_SUPER_SPEED_DECL_NO_HOLD, now)
            self.assertEqual(P.patch_wonder_super_speed(now), now)
        other = '#include "a64.h"\nvoid f_other(Ctx *c) { (void)c; }\n'
        self.assertEqual(P.patch_wonder_super_speed(other), other)

    def test_shape_changes_stop_and_duplicates_stop(self):
        raw = self.lifted()
        for bad in (
            raw.replace(P.WONDER_SUPER_SPEED_LABEL, "L_other:;"),
            raw.replace(P.WONDER_SUPER_SPEED_LABEL, P.WONDER_SUPER_SPEED_LABEL * 2),
            raw.replace(P.WONDER_SUPER_SPEED_LOAD, ""),
            raw.replace(P.WONDER_SUPER_SPEED_LOAD, P.WONDER_SUPER_SPEED_LOAD * 2),
            raw.replace(P.WONDER_SUPER_SPEED_LOAD, "").replace(P.WONDER_SUPER_SPEED_LABEL, P.WONDER_SUPER_SPEED_LABEL + P.WONDER_SUPER_SPEED_LOAD)
            .replace("L_815aac3c:;\n", "L_815aac3c:;\n" + P.WONDER_SUPER_SPEED_LOAD),
        ):
            with self.subTest(bad=bad[:90]), self.assertRaises(RuntimeError):
                P.patch_wonder_super_speed(bad)
        good = P.patch_wonder_super_speed(raw)
        with self.assertRaises(RuntimeError):
            P.patch_wonder_super_speed(good.replace(P.WONDER_SUPER_SPEED_HOOK, P.WONDER_SUPER_SPEED_HOOK * 2))
        with self.assertRaises(RuntimeError):
            P.patch_wonder_super_speed(good.replace(P.WONDER_SUPER_SPEED_DECL, ""))
        self.assertIn("super_speed = patch_wonder_super_speed_limit(patch_wonder_super_speed(out))", (ROOT / "nx2" / "oot_patches.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--cc")
    ap.add_argument("--cxx")
    known, rest = ap.parse_known_args()
    CC = known.cc or CC
    CXX = known.cxx or CXX
    unittest.main(argv=[sys.argv[0]] + rest, verbosity=2)
