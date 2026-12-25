"""Wonder's verified offline gameplay cheats, their shape-guarded lift sites and the pre-session lockout.

No game code or game files: host/wonder_damage.c runs over made-up guest memory (99 Lives, Invincibility, Moon Jump,
clear/lockout and diagnostics), nx2/oot_patches.py runs over small synthetic lifted functions, and the shared
settings/UI rules are checked against the real sources and translation tables. Also checks the Local Wireless
session-start paths that lock and clear the options before networking begins.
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
sys.path.insert(0, str(ROOT / "tests"))
import oot_patches as P  # noqa: E402
from srccut import block, between  # noqa: E402

RUN_ALL_ARGS = ["--cc", "{cc}", "--cxx", "{cxx}"]
CC = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
CXX = os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++")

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
#define GP(a) (mem + (a))
static uint64_t recomp_load8(Ctx *c, uint64_t a) { (void)c; return mem[a]; }
static uint64_t recomp_load16(Ctx *c, uint64_t a) { uint16_t v; (void)c; memcpy(&v, mem + a, 2); return v; }
static uint64_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, mem + a, 4); return v; }
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, mem + a, 8); return v; }
static void recomp_store8(Ctx *c, uint64_t a, uint64_t v) { (void)c; mem[a] = (uint8_t)v; }
static void recomp_store16(Ctx *c, uint64_t a, uint64_t v) { uint16_t w = (uint16_t)v; (void)c; memcpy(mem + a, &w, 2); }
static void recomp_store32(Ctx *c, uint64_t a, uint64_t v) { uint32_t w = (uint32_t)v; (void)c; memcpy(mem + a, &w, 4); }
static void recomp_store64(Ctx *c, uint64_t a, uint64_t v) { (void)c; memcpy(mem + a, &v, 8); }
static void hos_log(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); vsnprintf(last_log, sizeof last_log, fmt, ap); va_end(ap); log_count++;
}
static int64_t now_ns = 1000000000;
static int64_t hos_now_ns(void) { return now_ns; }
'''

MAIN = r'''
#ifndef WONDER_CHEAT_BUILD_ID
#define WONDER_CHEAT_BUILD_ID "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
#endif
#ifdef TEST_WRONG_BUILD
#undef WONDER_CHEAT_BUILD_ID
#define WONDER_CHEAT_BUILD_ID "authored-unverified-build"
#endif
#include "wonder_damage.c"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

const char hos_main_build_id[] = "ec47e6f8846d2a7b6892e2682845c7255f7117ae";
static int options[1024], online;
int rx_option(int id, int otherwise) { return id >= 0 && id < 1024 && options[id] ? options[id] : otherwise; }
int hos_wonder_online_now(void) { return online; }
volatile uint64_t hos_step_info_addr;
static Ctx ctx;

enum {
    G_MANAGER = 0x1000, M_HOLDER = 0x1010, M_MANAGER = 0x1100, G_REST = 0x1040,
    G_INPUT = 0x1080, I1 = 0x3500, I2 = 0x3600,
    C_PC = 0x2800, A_ACTOR = 0x4000, A_LIST = 0x5000, A_DMG = 0x6000, P_PC = 0x6100,
    I_INPUT = 0x6200,
    ROOT_GLOBAL = 0xf000, ROOT_CONTAINER = 0x10000, ROOT_ENTRIES = 0x10200, ROOT_RECORDS = 0x10400,
    ROOT_VALUES = 0x10600, ROOT_ENTRIES_PAD = 0x10700, ROOT_FENTRIES = 0x10800, ROOT_FRECORDS = 0x10a00,
    MOON_BASE = 0x12000, MOON_STRIDE = 0x1400,
    MOON_BUTTON_BASE = 0x18000, MOON_BUTTON_STRIDE = 0x2000,
    MOON_ACTOR = 0, MOON_LIST = 0x200, MOON_PC = 0x600, MOON_INPUT = 0x800,
    MOON_CTX = 0xa00, MOON_HOLDER = 0xc00, MOON_STATE = 0xe00, MOON_NODE = 0x1000,
    MOON_CONTEXT = 0x1100, MOON_OWNER = 0x1120, MOON_PART = 0x1200, MOON_BODY = 0x1240, MOON_MOVER = 0x1260
};
static void put8(uint64_t a, uint32_t v) { recomp_store8(&ctx, a, v); }
static void put16(uint64_t a, uint32_t v) { recomp_store16(&ctx, a, v); }
static void put32(uint64_t a, uint32_t v) { recomp_store32(&ctx, a, v); }
static void put64(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }
static uint32_t load32(uint64_t a) { uint32_t v; memcpy(&v, mem + a, 4); return v; }
static uint32_t bits(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }
static int diag_expected(void) {
    const char *e = getenv("HOS_WONDER_CHEAT_DIAG");
    return e && *e && strcmp(e, "0") != 0 && strcmp(e, "false") != 0 && strcmp(e, "off") != 0;
}
static void reset_world(void) { memset(mem, 0, sizeof mem); memset(options, 0, sizeof options); online = 0; }
static unsigned popcount12(uint32_t mask) {
    unsigned n = 0;
    for (unsigned i = 0; i < 12; i++) n += (mask >> i) & 1u;
    return n;
}
static void set_manager(int count, uint32_t local_mask) {
    put64(G_MANAGER, M_HOLDER);
    put64(M_HOLDER + 0x50, M_MANAGER);
    put32(M_MANAGER + 0x1808, (uint32_t)count);
    put32(M_MANAGER + 0x180c, 0x13579bdfu);
    for (unsigned i = 0; i < 12; i++) put32(M_MANAGER + 0x1088 + i * 4, (local_mask >> i) & 1u);
}
static const uint32_t LIVES_KEY = 0x7940dc77u;
enum { ROOT_BUCKETS = 8 };

static void set_rest_chain(void) {
    put64(G_REST, 0x1200);
    put64(0x1200 + 0x40, 0x1400);
    put64(0x1400 + 8, 0x1600);
    put64(0x1600 + 8, 0x1800);
    put64(0x1800 + 0, 0x1a00);
    put64(0x1a00 + 0x118, 0x1c00);
    put64(0x1c00 + 0x18, 0x1e00);
}
static void set_root_chain(int root_value) {
    put64(ROOT_GLOBAL, ROOT_CONTAINER);
    put64(ROOT_CONTAINER + 0x140, ROOT_ENTRIES);
    put32(ROOT_CONTAINER + 0x14c, ROOT_BUCKETS);
    put32(ROOT_CONTAINER + 0x130, 1);
    put64(ROOT_CONTAINER + 0x138, ROOT_RECORDS);
    put32(ROOT_RECORDS + 0x20, 12);
    put64(ROOT_RECORDS + 0x28, ROOT_VALUES);
    uint32_t slot = LIVES_KEY % ROOT_BUCKETS;
    put32(ROOT_ENTRIES + slot * 8, LIVES_KEY);
    put32(ROOT_ENTRIES + slot * 8 + 4, 0);
    for (unsigned i = 0; i < 12; i++) put32(ROOT_VALUES + i * 4, (uint32_t)root_value);
    put32(ROOT_VALUES + 12 * 4, 0x12345678u);
}
static void set_root_fallback(int root_value) {
    put64(ROOT_CONTAINER + 0xe0, ROOT_FENTRIES);
    put32(ROOT_CONTAINER + 0xec, ROOT_BUCKETS);
    put32(ROOT_CONTAINER + 0xd0, 1);
    put64(ROOT_CONTAINER + 0xd8, ROOT_FRECORDS);
    uint32_t slot = LIVES_KEY % ROOT_BUCKETS;
    put32(ROOT_FENTRIES + slot * 8, LIVES_KEY);
    put32(ROOT_FENTRIES + slot * 8 + 4, 0);
    put32(ROOT_FRECORDS + 0x1c, (uint32_t)root_value);
    put32(ROOT_FRECORDS + 0x28 + 0x1c, 0xabcdef01u);
}
static void setup_lives(uint32_t player_no, uint32_t local_mask, int root_value) {
    reset_world();
    set_manager((int)popcount12(local_mask), local_mask);
    set_rest_chain();
    set_root_chain(root_value);
    put32(C_PC + 0xc8, player_no);
    for (uint32_t i = 0; i < 12; i++) {
        put32(0x1e00 + 0x26c + i * 4, 20u + i);
        put32(0x1e00 + 0x29c + i * 4, 40u + i);
        put32(0x1e00 + i * 0x30, 60u + i);
        put32(0x1e00 + i * 0x30 + 0x20, 80u + i);
    }
    put32(0x1e00 + 0x24, 0x55667788u);
    put32(0x1e00 + 0x2c, 0x99aabbccu);
}
static void put_lives_slot(uint32_t player_no, int story, int copy, int mirror, int mirror2, int root) {
    put32(0x1e00 + 0x26c + player_no * 4, (uint32_t)story);
    put32(0x1e00 + 0x29c + player_no * 4, (uint32_t)copy);
    put32(0x1e00 + player_no * 0x30, (uint32_t)mirror);
    put32(0x1e00 + player_no * 0x30 + 0x20, (uint32_t)mirror2);
    put32(ROOT_VALUES + player_no * 4, (uint32_t)root);
}
static void setup_player_mask(uint32_t number, uint32_t skin, uint32_t local_mask) {
    reset_world();
    set_manager((int)popcount12(local_mask), local_mask);
    put32(A_ACTOR + 0x208, 0x40);
    put64(A_ACTOR + 0x210, A_LIST);
    put64(A_DMG + 0x10, A_ACTOR);
    put64(A_LIST + 0x2b * 8, A_DMG);
    put64(A_LIST + 0x24 * 8, P_PC);
    put64(A_LIST + 0x21 * 8, I_INPUT);
    put32(P_PC + 0xc8, number);
    put32(P_PC + 0xd0, skin);
}
static uint64_t moon_block(int p) { return MOON_BASE + (uint64_t)p * MOON_STRIDE; }
static uint64_t moon_button(int slot) { return MOON_BUTTON_BASE + (uint64_t)slot * MOON_BUTTON_STRIDE; }
static void set_moon_button(int slot, int held) {
    if (slot >= 0 && slot < 4) put32(moon_button(slot) + 0x1980, held ? (1u << 4) : 0u);
}
static void setup_moon_session(uint32_t local_mask) {
    reset_world();
    set_manager((int)popcount12(local_mask), local_mask);
    put64(G_INPUT, I1);
    put64(I1 + 0x30, I2);
    for (int slot = 0; slot < 4; slot++) {
        put64(I2 + (uint64_t)slot * 8, moon_button(slot));
        put32(moon_button(slot) + 0x1980, 0);
    }
}
static void setup_moon_player(int p, uint32_t number, uint32_t skin, uint32_t slot, int held) {
    const uint64_t b = moon_block(p);
    /* (as f_815a9270 goes: the action's context, its owner's actor, component 10, the mover, its states: in the air) */
    put64(b + MOON_NODE + 8, b + MOON_CONTEXT);
    put64(b + MOON_CONTEXT + 8, b + MOON_OWNER);
    put64(b + MOON_OWNER + 0x1f0, b + MOON_ACTOR);
    put64(b + MOON_LIST + 0x50, b + MOON_PART);
    put64(b + MOON_PART + 0x20, b + MOON_BODY);
    put64(b + MOON_BODY + 0x10, b + MOON_MOVER);
    put64(b + MOON_MOVER + 8, b + MOON_CTX);
    put64(b + MOON_CTX + 0x48, b + MOON_HOLDER);
    put64(b + MOON_HOLDER + 0x40, b + MOON_STATE);
    put32(b + MOON_HOLDER + 0x50, 1);
    put64(b + MOON_STATE, G_MANAGER - 0x83b22fa0ULL + 0x83724bc0ULL);
    put32(b + MOON_STATE + 0x10, 1);
    put32(b + MOON_STATE + 0x44, bits(5.5f));
    mem[b + MOON_STATE + 0x65] = 0;
    put32(b + MOON_ACTOR + 0x208, 0x40);
    put64(b + MOON_ACTOR + 0x210, b + MOON_LIST);
    put64(b + MOON_LIST + 0x24 * 8, b + MOON_PC);
    put64(b + MOON_LIST + 0x21 * 8, b + MOON_INPUT);
    put32(b + MOON_PC + 0xc8, number);
    put32(b + MOON_PC + 0xd0, skin);
    put32(b + MOON_INPUT + 0xcc, slot);
    if (slot < 4) set_moon_button(slot, held);
    else if (slot >= 12 && held) set_moon_button(0, 1);   /* f_800b3c70 falls back to arr[0] */
}
static void set_hit(int health, int cost, int reaction, int death, int transition) {
    put16(A_DMG + 0x38, (uint32_t)health);
    put16(A_DMG + 0x90, (uint32_t)cost);
    put32(A_DMG + 0x9c, (uint32_t)reaction);
    put32(A_DMG + 0xa0, (uint32_t)death);
    put32(A_DMG + 0xa8, (uint32_t)transition);
}
struct Span { uint64_t at; size_t n; };
static void expect_changed_only(const uint8_t *before, const struct Span *spans, int n) {
    for (size_t i = 0; i < sizeof mem; i++) {
        if (mem[i] == before[i]) continue;
        int allowed = 0;
        for (int k = 0; k < n; k++) allowed |= i >= spans[k].at && i < spans[k].at + spans[k].n;
        assert(allowed);
    }
}
static void expect_same(const uint8_t *before) { assert(!memcmp(before, mem, sizeof mem)); }

static void assert_lives_slot(uint32_t p, int story, int copy, int mirror, int mirror2, int root) {
    assert((int32_t)load32(0x1e00 + 0x26c + p * 4) == story);
    assert((int32_t)load32(0x1e00 + 0x29c + p * 4) == copy);
    assert((int32_t)load32(0x1e00 + p * 0x30) == mirror);
    assert((int32_t)load32(0x1e00 + p * 0x30 + 0x20) == mirror2);
    assert((int32_t)load32(ROOT_VALUES + p * 4) == root);
}

static void test_lives(void) {
    uint8_t before[sizeof mem];
    /* P1: story slot, rest copy, both per-player record mirrors, and the matching root slot all move together. */
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 4, 3, 5);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    int logs = log_count;
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    struct Span spans[] = {
        {0x1e00 + 0x26c, 4}, {0x1e00 + 0x29c, 4}, {0x1e00, 4}, {0x1e00 + 0x20, 4}, {ROOT_VALUES, 4}
    };
    assert_lives_slot(0, 99, 99, 99, 99, 99);
    assert(load32(0x1e00 + 0x24) == 0x55667788u && load32(0x1e00 + 0x2c) == 0x99aabbccu &&
           load32(ROOT_VALUES + 12 * 4) == 0x12345678u && load32(M_MANAGER + 0x180c) == 0x13579bdfu);
    expect_changed_only(before, spans, 5);
    if (diag_expected()) assert(log_count == logs + 1 && strstr(last_log, "99 Lives") && strstr(last_log, "P1"));
    else assert(log_count == logs);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    assert_lives_slot(0, 99, 99, 99, 99, 99);
    /* every field is independently clamped to 0..98 -> 99 and invalid/99 values stay as they are */
    int inputs[][5] = {
        {98, 0, 98, 100, -1}, {0, 98, 100, -1, 98}, {99, 98, -1, 100, 99},
        {-1, 100, 100, -1, -1}, {100, -1, -1, 100, 100}
    };
    for (unsigned i = 0; i < sizeof inputs / sizeof inputs[0]; i++) {
        setup_lives(0, 1u << 0, 50);
        put_lives_slot(0, inputs[i][0], inputs[i][1], inputs[i][2], inputs[i][3], inputs[i][4]);
        options[HOS_OPT_WONDER_LIVES] = 1;
        hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
        int want[5];
        for (int k = 0; k < 5; k++) want[k] = inputs[i][k] >= 0 && inputs[i][k] <= 98 ? 99 : inputs[i][k];
        assert_lives_slot(0, want[0], want[1], want[2], want[3], want[4]);
    }
    /* 1 to 4 local players: each PlayerNo updates only its own 12-entry slot and record. */
    for (int n = 1; n <= 4; n++) {
        const uint32_t mask = (1u << n) - 1u;
        setup_lives(0, mask, 50);
        for (int p = 0; p < n; p++) put_lives_slot((uint32_t)p, 10 + p, 20 + p, 30 + p, 40 + p, 50 + p);
        const int nonlocal = 4;
        put_lives_slot((uint32_t)nonlocal, 77, 77, 77, 77, 77);
        options[HOS_OPT_WONDER_LIVES] = 1;
        for (int p = 0; p < n; p++) {
            put32(C_PC + 0xc8, (uint32_t)p);
            hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
            assert_lives_slot((uint32_t)p, 99, 99, 99, 99, 99);
        }
        for (int p = 0; p < n; p++) assert_lives_slot((uint32_t)p, 99, 99, 99, 99, 99);
        assert_lives_slot((uint32_t)nonlocal, 77, 77, 77, 77, 77);
        assert_lives_slot((uint32_t)(n < 4 ? n : 5), 20 + (n < 4 ? n : 5), 40 + (n < 4 ? n : 5),
                          60 + (n < 4 ? n : 5), 80 + (n < 4 ? n : 5), 50);
    }
    /* A local player can be any PlayerNo slot, not just P1: P2 (PlayerNo 1) only touches slot 1. */
    setup_lives(1, 1u << 1, 50);
    put_lives_slot(1, 7, 6, 5, 4, 3);
    put_lives_slot(0, 8, 8, 8, 8, 8);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    logs = log_count;
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    assert_lives_slot(1, 99, 99, 99, 99, 99);
    assert_lives_slot(0, 8, 8, 8, 8, 8);
    struct Span p2_spans[] = {
        {0x1e00 + 0x26c + 4, 4}, {0x1e00 + 0x29c + 4, 4}, {0x1e00 + 0x30, 4}, {0x1e00 + 0x30 + 0x20, 4},
        {ROOT_VALUES + 4, 4}
    };
    expect_changed_only(before, p2_spans, 5);
    if (diag_expected()) assert(log_count == logs + 1 && strstr(last_log, "99 Lives") && strstr(last_log, "P2"));
    else assert(log_count == logs);
    /* a non-local / remote PlayerNo and a session with any non-local player fail closed */
    setup_lives(4, 0xFu, 50);
    put_lives_slot(4, 7, 6, 5, 4, 3);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    expect_same(before);
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    set_manager(2, 1u << 0);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    expect_same(before);
    /* fallback scalar property table is also supported, without touching neighboring records */
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    options[HOS_OPT_WONDER_LIVES] = 1;
    put64(ROOT_CONTAINER + 0x140, 0); put32(ROOT_CONTAINER + 0x14c, 0);
    set_root_fallback(6);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    assert(load32(ROOT_FRECORDS + 0x1c) == 99 && load32(ROOT_FRECORDS + 0x28 + 0x1c) == 0xabcdef01u);
    assert((int32_t)load32(0x1e00 + 0x26c) == 99 && (int32_t)load32(0x1e00) == 99);
    /* off, online lockout, zero/incomplete local players leave every field alone */
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    options[HOS_OPT_WONDER_LIVES] = 1;
    online = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    online = 0; options[HOS_OPT_WONDER_LIVES] = 0;
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    set_manager(0, 0);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    /* null guards at every useful input or chain link */
    const uint64_t links[] = {G_REST, 0x1240, 0x1408, 0x1608, 0x1800, 0x1b18, 0x1c18};
    for (unsigned i = 0; i < sizeof links / sizeof links[0]; i++) {
        setup_lives(0, 1u << 0, 50);
        put_lives_slot(0, 7, 6, 5, 4, 3);
        options[HOS_OPT_WONDER_LIVES] = 1;
        put64(links[i], 0);
        memcpy(before, mem, sizeof mem);
        hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    }
    const uint64_t bad_roots[][2] = {
        {ROOT_GLOBAL, 0}, {ROOT_CONTAINER + 0x140, 0}, {ROOT_CONTAINER + 0x138, 0}, {ROOT_RECORDS + 0x28, 0}
    };
    for (unsigned i = 0; i < sizeof bad_roots / sizeof bad_roots[0]; i++) {
        setup_lives(0, 1u << 0, 50);
        put_lives_slot(0, 7, 6, 5, 4, 3);
        options[HOS_OPT_WONDER_LIVES] = 1;
        put64(bad_roots[i][0], bad_roots[i][1]);
        memcpy(before, mem, sizeof mem);
        hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    }
    /* a root array shorter than the player's slot must not fall back to slot 0 */
    setup_lives(1, 1u << 1, 50);
    put_lives_slot(1, 7, 6, 5, 4, 3);
    put_lives_slot(0, 8, 8, 8, 8, 8);
    put32(ROOT_RECORDS + 0x20, 1);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    put32(ROOT_RECORDS + 0x20, 0);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    options[HOS_OPT_WONDER_LIVES] = 1; put64(G_MANAGER, 0);
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 3);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, 0, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    hos_wonder_lives_tick(&ctx, C_PC, 0, 0, 0); expect_same(before);
}

static void test_lives_property_set(void) {
    reset_world(); set_manager(4, 0xFu); options[HOS_OPT_WONDER_LIVES] = 1;
    int logs = log_count;
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 0, G_MANAGER) == 99);
    if (diag_expected()) assert(log_count == logs + 1 && strstr(last_log, "99 Lives") && strstr(last_log, "P1"));
    else assert(log_count == logs);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 1, G_MANAGER) == 99);
    if (diag_expected()) assert(strstr(last_log, "99 Lives") && strstr(last_log, "P2"));
    for (int p = 0; p < 4; p++)
        assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, p, G_MANAGER) == 99);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 99, LIVES_KEY, 0, G_MANAGER) == 99);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 4, G_MANAGER) == 5);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, -1, G_MANAGER) == 5);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 12, G_MANAGER) == 5);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, 0x12345678u, 0, G_MANAGER) == 5);
    assert(hos_wonder_lives_property_set(&ctx, 0, 5, LIVES_KEY, 0, G_MANAGER) == 5);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 0xffffffffu, LIVES_KEY, 0, G_MANAGER) == 0xffffffffu);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 100, LIVES_KEY, 0, G_MANAGER) == 100);
    set_manager(2, 0x5u);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 0, G_MANAGER) == 99);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 1, G_MANAGER) == 5);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 2, G_MANAGER) == 99);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 3, G_MANAGER) == 5);
    set_manager(2, 0x1u);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 0, G_MANAGER) == 5);
    set_manager(4, 0xFu); online = 1;
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 0, G_MANAGER) == 5);
    online = 0; options[HOS_OPT_WONDER_LIVES] = 0;
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 0, G_MANAGER) == 5);
}

static void test_invincibility(void) {
    uint8_t before[sizeof mem];
    struct Span spans[] = {{A_DMG + 0x90, 2}, {A_DMG + 0x9c, 4}, {A_DMG + 0xa0, 4}, {A_DMG + 0xa8, 4}};
    setup_player_mask(0, 0, 1u << 0);   /* Mario-like character: any local player, any character */
    set_hit(3, 1, WD_SHRINK, -1, 1);
    options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem);
    int logs = log_count;
    hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER);
    assert(load32(A_DMG + 0x90) == 0 && load32(A_DMG + 0x9c) == WD_IGNORE &&
           load32(A_DMG + 0xa0) == 0xffffffffu && load32(A_DMG + 0xa8) == 0xffffffffu);
    expect_changed_only(before, spans, 4);
    if (diag_expected()) assert(log_count == logs + 1 && strstr(last_log, "Invincibility") && strstr(last_log, "P1"));
    else assert(log_count == logs);
    setup_player_mask(1, 0, 1u << 1);   /* P2 local diagnostics include the player slot */
    set_hit(3, 1, WD_SHRINK, -1, 1);
    options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem);
    logs = log_count;
    hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER);
    assert(load32(A_DMG + 0x90) == 0 && load32(A_DMG + 0x9c) == WD_IGNORE);
    if (diag_expected()) assert(log_count == logs + 1 && strstr(last_log, "Invincibility") && strstr(last_log, "P2"));
    else assert(log_count == logs);
    /* 1 to 4 local players all work independently. */
    for (int n = 1; n <= 4; n++) {
        const uint32_t mask = (1u << n) - 1u;
        for (int p = 0; p < n; p++) {
            setup_player_mask((uint32_t)p, (uint32_t)(p == 0 ? 0 : 5), mask);
            set_hit(3, 1, WD_SHRINK, -1, 1);
            options[HOS_OPT_WONDER_INVINCIBLE] = 1;
            hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER);
            assert(load32(A_DMG + 0x90) == 0 && load32(A_DMG + 0x9c) == WD_IGNORE);
        }
    }
    /* electric and standard knockback with nonfatal metadata also swallow; each unknown shape stays the game's */
    const int accepted[][5] = {{2, 1, WD_ELECTRIC, -1, 1}, {4, 3, WD_KNOCKBACK_SMALL, -1, 0}, {5, 1, WD_SHRINK, -1, -1},
                               {1, 0, WD_SHRINK, -1, -1}, {1, 0, WD_KNOCKBACK_SMALL, -1, -1}};
    for (unsigned i = 0; i < sizeof accepted / sizeof accepted[0]; i++) {
        setup_player_mask(0, 5, 1u); set_hit(accepted[i][0], accepted[i][1], accepted[i][2], accepted[i][3], accepted[i][4]);
        options[HOS_OPT_WONDER_INVINCIBLE] = 1;
        hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER);
        assert(load32(A_DMG + 0x90) == 0 && load32(A_DMG + 0x9c) == WD_IGNORE);
    }
    /* small: the hit costs the only health and has a death type. An enemy's is held back; a crush, a pit and other deaths not */
    const int deaths[][3] = {{WD_DIE_FALL, 1, 1}, {WD_DIE_ELECTRIC, 1, 1}, {WD_DIE_FALL, WD_BY_CRUSH, 0}, {WD_DIE_FALL, WD_BY_PIT, 0},
                             {0, 1, 0}, {3, 1, 0}, {24, 1, 0}, {25, 1, 0}, {27, 1, 0}, {28, WD_BY_PIT, 0}, {28, 1, 0}, {29, 1, 0}, {32, 1, 0}};
    for (unsigned i = 0; i < sizeof deaths / sizeof deaths[0]; i++) {
        setup_player_mask(0, 5, 1u); set_hit(1, 1, WD_IGNORE, deaths[i][0], -1); put32(A_DMG + 0x94, (uint32_t)deaths[i][1]);
        options[HOS_OPT_WONDER_INVINCIBLE] = 1;
        memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER);
        if (!deaths[i][2]) { expect_same(before); continue; }
        assert(recomp_load16(0, A_DMG + 0x90) == 0 && load32(A_DMG + 0x9c) == WD_IGNORE && load32(A_DMG + 0xa0) == 0xffffffffu && recomp_load16(0, A_DMG + 0x38) == 1);
        options[HOS_OPT_WONDER_INVINCIBLE] = 0; set_hit(1, 1, WD_IGNORE, deaths[i][0], -1);
        memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
        options[HOS_OPT_WONDER_INVINCIBLE] = 1; online = 1;
        hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before); online = 0;
    }
    setup_player_mask(0, 5, 1u); set_hit(1, 0, WD_SHRINK, -1, -1); put32(A_DMG + 0x94, WD_BY_CRUSH);
    options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    const int rejected[][5] = {
        {3, 0, WD_SHRINK, -1, 1}, {3, 3, WD_SHRINK, -1, 1}, {3, 4, WD_SHRINK, -1, 1},
        {3, 1, WD_SHRINK, 5, 1}, {3, 1, WD_SHRINK, 0, 1}, {3, 1, WD_IGNORE, -1, 1},
        {3, 1, WD_ONLY_EFFECT, -1, 1}, {3, 1, 99, -1, 1}, {0, 1, WD_SHRINK, -1, 1}, {-1, 1, WD_SHRINK, -1, 1}
    };
    for (unsigned i = 0; i < sizeof rejected / sizeof rejected[0]; i++) {
        setup_player_mask(0, 0, 1u); set_hit(rejected[i][0], rejected[i][1], rejected[i][2], rejected[i][3], rejected[i][4]);
        options[HOS_OPT_WONDER_INVINCIBLE] = 1;
        memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    }
    /* non-local/remote player, incomplete all-local session, disabled, locked and malformed layout stay untouched */
    setup_player_mask(4, 0, 0xFu); set_hit(3, 1, WD_SHRINK, -1, 1); options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    setup_player_mask(0, 0, 1u << 0); set_manager(2, 1u << 0); set_hit(3, 1, WD_SHRINK, -1, 1);
    options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    setup_player_mask(0, 0, 1u); set_hit(3, 1, WD_SHRINK, -1, 1);
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    setup_player_mask(0, 0, 1u); set_hit(3, 1, WD_SHRINK, -1, 1); options[HOS_OPT_WONDER_INVINCIBLE] = 1; online = 1;
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    const uint64_t malformed[] = {A_ACTOR, A_LIST, P_PC};
    for (int way = 0; way < 5; way++) {
        setup_player_mask(0, 0, 1u); set_hit(3, 1, WD_SHRINK, -1, 1); options[HOS_OPT_WONDER_INVINCIBLE] = 1;
        if (way == 0) put64(A_DMG + 0x10, 0);
        if (way == 1) put64(A_ACTOR + 0x210, 0);
        if (way == 2) put32(A_ACTOR + 0x208, 0x2b);
        if (way == 3) put64(A_LIST + 0x2b * 8, malformed[0]);
        if (way == 4) put64(A_LIST + 0x24 * 8, 0);
        memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    }
    setup_player_mask(0, 0, 1u); set_hit(3, 1, WD_SHRINK, -1, 1); options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, 0, G_MANAGER); expect_same(before);
    /* Existing Yoshi & Nabbit damage stays independent when Invincibility is off. */
    setup_player_mask(0, 8, 1u); set_hit(1, 0, WD_KNOCKBACK_SMALL, -1, 1);
    options[HOS_OPT_WONDER_PLAYER_DAMAGE] = WD_ONE_HIT;
    hos_wonder_damage_hit(&ctx, A_DMG);
    assert(load32(A_DMG + 0x90) == 1);
}

static void test_moon_jump(void) {
    uint8_t before[sizeof mem];
    /* A non-P1 local player using its own input slot: diagnostics identify the slot. */
    setup_moon_session(1u << 1);
    setup_moon_player(0, 1, 0, 2, 1);   /* P2 uses input component index 2 */
    const uint64_t b0 = moon_block(0);
    struct Span spans[] = {{b0 + MOON_STATE + 0x44, 4}, {b0 + MOON_STATE + 0x65, 1}};
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    int logs = log_count;
    hos_wonder_moon_jump_tick(&ctx, b0 + MOON_NODE, G_MANAGER, G_INPUT);
    assert(load32(b0 + MOON_STATE + 0x44) == bits(22.0f) && mem[b0 + MOON_STATE + 0x65] == 1);
    expect_changed_only(before, spans, 2);
    if (diag_expected()) assert(log_count == logs + 1 && strstr(last_log, "Moon Jump") && strstr(last_log, "P2"));
    else assert(log_count == logs);
    hos_wonder_moon_jump_tick(&ctx, b0 + MOON_NODE, G_MANAGER, G_INPUT);
    assert(load32(b0 + MOON_STATE + 0x44) == bits(22.0f) && mem[b0 + MOON_STATE + 0x65] == 1);

    /* Release and re-press, plus per-player Jump isolation with permuted input slots. */
    setup_moon_session(0x3u);
    setup_moon_player(0, 0, 0, 2, 1);   /* P1 holds slot 2 */
    setup_moon_player(1, 1, 5, 1, 0);   /* P2 releases slot 1 */
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT);
    assert(load32(moon_block(0) + MOON_STATE + 0x44) == bits(22.0f) && mem[moon_block(0) + MOON_STATE + 0x65] == 1);
    assert(load32(moon_block(1) + MOON_STATE + 0x44) == bits(5.5f) && mem[moon_block(1) + MOON_STATE + 0x65] == 0);
    /* Reset P1's state and release its Jump: a released Jump leaves memory untouched. */
    put32(moon_block(0) + MOON_STATE + 0x44, bits(5.5f));
    mem[moon_block(0) + MOON_STATE + 0x65] = 0;
    set_moon_button(2, 0);
    memcpy(before, mem, sizeof mem);
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT);
    expect_same(before);
    /* P2's own Jump lifts only P2; P1 stays untouched. */
    set_moon_button(1, 1);
    hos_wonder_moon_jump_tick(&ctx, moon_block(1) + MOON_NODE, G_MANAGER, G_INPUT);
    assert(load32(moon_block(1) + MOON_STATE + 0x44) == bits(22.0f) && mem[moon_block(1) + MOON_STATE + 0x65] == 1);
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT);
    assert(load32(moon_block(0) + MOON_STATE + 0x44) == bits(5.5f) && mem[moon_block(0) + MOON_STATE + 0x65] == 0);

    /* 1 to 4 local players: only the player whose own Jump is held changes, never another local or non-local actor. */
    for (int n = 1; n <= 4; n++) {
        const uint32_t mask = (1u << n) - 1u;
        setup_moon_session(mask);
        for (int p = 0; p < 4; p++) {
            const uint32_t slot = (uint32_t)((p + 1) % 4);
            const int want_held = p < n && (n == 1 ? p == 0 : (p == 1 || p == 3));
            const int held = want_held || p >= n;   /* non-local actors hold their own input too, still untouched */
            setup_moon_player(p, (uint32_t)p, (uint32_t)(p % 2 ? 5 : 0), slot, held);
        }
        options[HOS_OPT_WONDER_MOON_JUMP] = 1;
        for (int p = 0; p < 4; p++) {
            const int want_held = p < n && (n == 1 ? p == 0 : (p == 1 || p == 3));
            const uint64_t b = moon_block(p);
            hos_wonder_moon_jump_tick(&ctx, b + MOON_NODE, G_MANAGER, G_INPUT);
            if (want_held) assert(load32(b + MOON_STATE + 0x44) == bits(22.0f) && mem[b + MOON_STATE + 0x65] == 1);
            else assert(load32(b + MOON_STATE + 0x44) == bits(5.5f) && mem[b + MOON_STATE + 0x65] == 0);
        }
        for (int p = 0; p < 4; p++) {
            const int want_held = p < n && (n == 1 ? p == 0 : (p == 1 || p == 3));
            const uint64_t b = moon_block(p);
            if (want_held) assert(load32(b + MOON_STATE + 0x44) == bits(22.0f) && mem[b + MOON_STATE + 0x65] == 1);
            else assert(load32(b + MOON_STATE + 0x44) == bits(5.5f) && mem[b + MOON_STATE + 0x65] == 0);
        }
    }

    /* f_800b3c70 clamps input index > 0xb and -1 to arr[0]. */
    uint32_t fallback_slots[] = {12u, 0xffffffffu};
    for (unsigned i = 0; i < sizeof fallback_slots / sizeof fallback_slots[0]; i++) {
        setup_moon_session(1u << 0);
        setup_moon_player(0, 0, 0, fallback_slots[i], 1);
        options[HOS_OPT_WONDER_MOON_JUMP] = 1;
        hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT);
        assert(load32(moon_block(0) + MOON_STATE + 0x44) == bits(22.0f) && mem[moon_block(0) + MOON_STATE + 0x65] == 1);
    }

    /* local flag false, incomplete all-local session, disabled and online/Local Wireless lockout fail closed */
    setup_moon_session(1u << 0);
    setup_moon_player(0, 1, 0, 2, 1);   /* session has only player 0 local; this actor is PlayerNo 1 */
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT); expect_same(before);
    setup_moon_session(1u << 0);
    setup_moon_player(0, 0, 0, 2, 1);
    set_manager(2, 1u << 0);
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT); expect_same(before);
    setup_moon_session(1u << 0);
    setup_moon_player(0, 0, 0, 2, 1);
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    online = 1;
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT); expect_same(before);
    online = 0; options[HOS_OPT_WONDER_MOON_JUMP] = 0;
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT); expect_same(before);
    /* non-player actor and every malformed chain link fail closed */
    for (int way = 0; way < 21; way++) {
        setup_moon_session(1u << 0);
        setup_moon_player(0, 0, 0, 2, 1);
        options[HOS_OPT_WONDER_MOON_JUMP] = 1;
        const uint64_t b = moon_block(0);
        if (way == 0) put64(b + MOON_NODE + 8, 0);
        if (way == 1) put64(b + MOON_ACTOR + 0x210, 0);
        if (way == 2) put32(b + MOON_ACTOR + 0x208, 0x24);
        if (way == 3) put64(b + MOON_LIST + 0x24 * 8, 0);
        if (way == 4) put64(b + MOON_LIST + 0x21 * 8, 0);
        if (way == 5) put64(b + MOON_NODE + 8, 0xdead);
        if (way == 6) put64(G_INPUT, 0);
        if (way == 7) put64(b + MOON_MOVER + 8, 0);
        if (way == 8) put64(b + MOON_CTX + 0x48, 0);
        if (way == 9) put64(b + MOON_HOLDER + 0x40, 0);
        if (way == 10) put64(G_MANAGER, 0);
        if (way == 11) put64(I1 + 0x30, 0);
        if (way == 12) put64(I2 + 2 * 8, 0);
        if (way == 13) put64(b + MOON_LIST + 0x24 * 8, b + MOON_ACTOR);
        if (way == 14) put64(b + MOON_LIST + 0x21 * 8, 0);
        if (way == 15) put64(b + MOON_STATE, 0x1234560);        /* another class */
        if (way == 16) put32(b + MOON_STATE + 0x10, 0);         /* on the ground */
        if (way == 17) put32(b + MOON_HOLDER + 0x50, 0);        /* another state is the current one (none) */
        if (way == 18) put64(b + MOON_LIST + 0x50, 0);
        if (way == 19) put64(b + MOON_PART + 0x20, 0xffffefffffffffffULL);   /* (what the first version read, and crashed) */
        if (way == 20) put64(b + MOON_OWNER + 0x1f0, 0);
        memcpy(before, mem, sizeof mem);
        hos_wonder_moon_jump_tick(&ctx, b + MOON_NODE, G_MANAGER, G_INPUT);
        expect_same(before);
    }
    setup_moon_session(1u << 0);
    setup_moon_player(0, 0, 0, 2, 1);
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_moon_jump_tick(&ctx, 0, G_MANAGER, G_INPUT); expect_same(before);
    /* initial state 22/flag clear is requested again each frame it is held */
    setup_moon_session(1u << 0);
    setup_moon_player(0, 0, 0, 2, 1);
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    const int rates[] = {60, 75, 120, 144, 240};
    for (int r = 0; r < 5; r++)
        for (int frame = 0; frame < rates[r] * 2; frame++) {
            mem[moon_block(0) + MOON_STATE + 0x65] = 0;
            memcpy(before, mem, sizeof mem);
            hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT);
            assert(load32(moon_block(0) + MOON_STATE + 0x44) == bits(22.0f) && mem[moon_block(0) + MOON_STATE + 0x65] == 1);
            expect_changed_only(before, spans, 2);
        }
}

static void test_lockout_clear(void) {
    uint8_t before[sizeof mem];
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 7);
    options[HOS_OPT_WONDER_LIVES] = 1;
    online = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    expect_same(before);
    assert_lives_slot(0, 7, 6, 5, 4, 7);
    online = 0;
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL);
    assert_lives_slot(0, 99, 99, 99, 99, 99);
    /* host tracking clears without touching guest memory */
    memset(wd_players, 0x5a, sizeof wd_players);
    wd_dirty = 1;
    setup_moon_session(1u << 0);
    setup_moon_player(0, 0, 0, 2, 1);
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_cheats_clear();
    assert(wd_dirty == 0);
    for (size_t i = 0; i < sizeof wd_players; i++) assert(((unsigned char *)wd_players)[i] == 0);
    expect_same(before);
}

int main(void) {
#ifdef TEST_WRONG_BUILD
    uint8_t before[sizeof mem];
    setup_lives(0, 1u << 0, 50);
    put_lives_slot(0, 7, 6, 5, 4, 7);
    options[HOS_OPT_WONDER_LIVES] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_lives_tick(&ctx, C_PC, G_MANAGER, G_REST, ROOT_GLOBAL); expect_same(before);
    assert(hos_wonder_lives_property_set(&ctx, ROOT_CONTAINER, 5, LIVES_KEY, 0, G_MANAGER) == 5);
    setup_player_mask(1, 0, 1u << 1); set_hit(3, 1, WD_SHRINK, -1, 1); options[HOS_OPT_WONDER_INVINCIBLE] = 1;
    memcpy(before, mem, sizeof mem); hos_wonder_invincible_hit(&ctx, A_DMG, G_MANAGER); expect_same(before);
    setup_moon_session(1u << 1);
    setup_moon_player(0, 1, 0, 2, 1);
    options[HOS_OPT_WONDER_MOON_JUMP] = 1;
    memcpy(before, mem, sizeof mem);
    hos_wonder_moon_jump_tick(&ctx, moon_block(0) + MOON_NODE, G_MANAGER, G_INPUT);
    expect_same(before);
    assert(log_count == 0);
    puts("ok wrong build");
    return 0;
#else
    test_lives();
    test_lives_property_set();
    test_invincibility();
    test_moon_jump();
    test_lockout_clear();
    puts("ok");
    return 0;
#endif
}
'''

LOCKOUT_FIXTURE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(l) ((void)(l))
#define ReleaseSRWLockExclusive(l) ((void)(l))
typedef struct { uint64_t x[32]; } Ctx;
int HOS_OPT_WONDER_ONLINE = 0;
static volatile int wonder_online_hold;
static int cleared, last_id, last_value, sets;
void hos_wonder_cheats_clear(void) { cleared++; }
void rx_option_set(int id, int value) { last_id = id; last_value = value; sets++; }
static void hos_log(const char *fmt, ...) { (void)fmt; }
void hos_looks_online(int active) { (void)active; }
@BODY@
int main(void) {
    hos_wonder_online_room(1);
    if (!hos_wonder_online_now() || cleared != 1 || last_id != HOS_OPT_WONDER_ONLINE || last_value != 1 || sets != 1) return 1;
    hos_wonder_online_room(1);
    if (cleared != 1 || sets != 1) return 2;   /* idempotent while active */
    hos_wonder_online_room(0);
    if (hos_wonder_online_now() || last_id != HOS_OPT_WONDER_ONLINE || last_value != 0 || sets != 2) return 3;
    hos_wonder_online_room(1);
    if (!hos_wonder_online_now() || cleared != 2 || last_value != 1 || sets != 3) return 4;
    puts("ok lockout");
    return 0;
}
'''


def compiler_or_skip(test):
    cc = CC or CXX
    if not cc:
        test.skipTest("no C compiler")
    return cc


def build_runtime(test, cc, wrong=False):
    with tempfile.TemporaryDirectory(prefix="wonder-offline-cheats-") as tmp:
        root = Path(tmp)
        host, vk = root / "host", root / "gpu" / "vk"
        host.mkdir(), vk.mkdir(parents=True)
        shutil.copy(ROOT / "host" / "wonder_damage.c", host / "wonder_damage.c")
        shutil.copy(ROOT / "host" / "wonder_damage.h", host / "wonder_damage.h")
        shutil.copy(ROOT / "host" / "wonder_air.h", host / "wonder_air.h")
        (host / "hos.h").write_text(HOS_H, encoding="utf-8")
        (vk / "vk_api.h").write_text(
            "enum { HOS_OPT_WONDER_PLAYER_DAMAGE = 902, HOS_OPT_WONDER_ONLINE, HOS_OPT_WONDER_LIVES, "
            "HOS_OPT_WONDER_INVINCIBLE, HOS_OPT_WONDER_MOON_JUMP, HOS_OPT_WONDER_DOUBLE_SPEED };\n", encoding="utf-8")
        src, exe = root / "rules.c", root / "rules.exe"
        src.write_text(MAIN, encoding="utf-8")
        cmd = [cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
               "-D_CRT_SECURE_NO_WARNINGS", "-I", str(host)]
        if os.name != "nt":
            cmd += ["-I", str(ROOT / "host" / "posix"), "-I", str(ROOT / "host")]
        if wrong:
            cmd.append("-DTEST_WRONG_BUILD")
        cmd += [str(src), "-o", str(exe)]
        build = subprocess.run(cmd, capture_output=True, text=True)
        test.assertEqual(build.returncode, 0, build.stderr)
        for diag in (False, True):
            env = dict(os.environ)
            if diag:
                env["HOS_WONDER_CHEAT_DIAG"] = "1"
            else:
                env.pop("HOS_WONDER_CHEAT_DIAG", None)
            run = subprocess.run([str(exe)], capture_output=True, text=True, env=env)
            test.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            test.assertEqual(run.stdout.strip(), "ok wrong build" if wrong else "ok")


class RuntimeRules(unittest.TestCase):
    def test_verified_build_rules(self):
        build_runtime(self, compiler_or_skip(self), wrong=False)

    def test_unverified_build_fails_closed(self):
        build_runtime(self, compiler_or_skip(self), wrong=True)

    def test_lives_setter_and_moon_update_shapes(self):
        setter = P.WONDER_LIVES_SET_HEAD + (
            "    recomp_store32(c,c->x[0] + 0,c->x[1]);\n"
            "    f_82a0d240(c);\n"
            "}\n")
        out = P.patch_wonder_cheats('#include "a64.h"\n' + setter)
        self.assertEqual(out.count(P.WONDER_LIVES_SET_CALL), 1)
        self.assertIn(P.WONDER_LIVES_SET_HEAD + "    " + P.WONDER_LIVES_SET_CALL + "\n", out)
        self.assertIn("extern uint32_t hos_wonder_lives_property_set("
                      "Ctx *, uint64_t, uint32_t, uint32_t, int32_t, uint64_t);", out)
        self.assertEqual(P.patch_wonder_cheats(out), out)
        bad_setter = setter.replace("f_82a0d240(c);", "")
        with self.assertRaises(RuntimeError):
            P.patch_wonder_cheats('#include "a64.h"\n' + bad_setter)

        update = P.WONDER_MOON_JUMP_UPDATE_HEAD + (
            "    recomp_store32(c,(c->x[20]+101ULL),0);\n"
            + P.WONDER_MOON_JUMP_UPDATE_LABEL +
            "    recomp_store32(c,(c->x[19]+8ULL),0);\n"
            "}\n")
        aux = P.WONDER_MOON_JUMP_AUX_HEAD + (
            "    recomp_store32(c,(c->x[20]+101ULL),0);\n"
            + P.WONDER_MOON_JUMP_AUX_LABEL +
            "    recomp_store32(c,(c->x[20]+8ULL),0);\n"
            "}\n")
        move = P.WONDER_MOON_JUMP_MOVE_HEAD + "    /* nop/hint */\n}\n"
        moon = P.patch_wonder_cheats('#include "a64.h"\n' + update + aux + "\n" + move)
        self.assertIn(P.WONDER_MOON_JUMP_MOVE_HEAD + "    " + P.WONDER_MOON_JUMP_MOVE_CALL + "\n", moon)
        self.assertEqual(moon.count(P.WONDER_MOON_JUMP_UPDATE_CALL), 1)
        self.assertEqual(moon.count(P.WONDER_MOON_JUMP_AUX_CALL), 1)
        self.assertIn(P.WONDER_MOON_JUMP_UPDATE_LABEL + "    " + P.WONDER_MOON_JUMP_UPDATE_CALL + "\n", moon)
        self.assertIn(P.WONDER_MOON_JUMP_AUX_LABEL + "    " + P.WONDER_MOON_JUMP_AUX_CALL + "\n", moon)
        self.assertIn("extern void hos_wonder_moon_jump_tick(Ctx *, uint64_t, uint64_t, uint64_t);", moon)
        self.assertEqual(P.patch_wonder_cheats(moon), moon)
        self.assertEqual(P.patch_wonder_cheats('#include "a64.h"\nvoid f_other(Ctx *c) {}\n'),
                         '#include "a64.h"\nvoid f_other(Ctx *c) {}\n')
        for bad in (
            update.replace(P.WONDER_MOON_JUMP_UPDATE_LABEL, "L_other:;"),
            update.replace(P.WONDER_MOON_JUMP_UPDATE_LABEL, P.WONDER_MOON_JUMP_UPDATE_LABEL * 2),
            aux.replace(P.WONDER_MOON_JUMP_AUX_LABEL, "L_other:;"),
            aux.replace(P.WONDER_MOON_JUMP_AUX_LABEL, P.WONDER_MOON_JUMP_AUX_LABEL * 2),
        ):
            with self.subTest(bad=bad[:80]), self.assertRaises(RuntimeError):
                P.patch_wonder_cheats('#include "a64.h"\n' + bad)

    def test_old_moon_jump_hook_upgrades_once(self):
        old_line = ("    { { uint64_t _v=0; memcpy(&_v,&c->vreg[0][0],4); "
                    + P.WONDER_MOON_JUMP_OLD_CALL +
                    "recomp_store32(c,(c->x[20]+68ULL),_v); } }\n")
        old_lives = P.WONDER_LIVES_HEAD + "    " + P.WONDER_LIVES_CALL_OLD + "\n}\n"
        old = ('#include "a64.h"\n' + P.WONDER_CHEAT_DECL_OLD + old_lives +
               P.WONDER_MOON_JUMP_HEAD + old_line + "}\n")
        up = P.patch_wonder_cheats(old)
        self.assertNotIn("hos_wonder_moon_jump_velocity", up)
        self.assertIn("recomp_store32(c,(c->x[20]+68ULL),_v); } }", up)
        self.assertIn(P.WONDER_LIVES_HEAD + "    " + P.WONDER_LIVES_CALL + "\n", up)
        self.assertIn("extern void hos_wonder_lives_tick(Ctx *, uint64_t, uint64_t, uint64_t, uint64_t);", up)
        self.assertIn("extern void hos_wonder_moon_jump_tick(", up)
        self.assertEqual(P.patch_wonder_cheats(up), up)


class LiftSites(unittest.TestCase):
    @staticmethod
    def lifted():
        lives = P.WONDER_LIVES_HEAD + P.WONDER_PLAYER_COUNTER_OLD + "    recomp_store32(c,c->x[19] + 2204,c->x[9]);\n" \
                "    recomp_store32(c,c->x[19] + 2208,c->x[8]);\n}\n"
        setter = P.WONDER_LIVES_SET_HEAD + "    recomp_store32(c,c->x[0],c->x[1]);\n    f_82a0d240(c);\n}\n"
        dam1 = P.WONDER_DAMAGE_SITES
        addrs = sorted({s[0] for s in dam1})
        out = '#include "a64.h"\n' + lives + setter
        for addr in addrs:
            if addr == 0x802ecb20:
                continue
            body = "".join(dict.fromkeys(s[2] for s in dam1 if s[0] == addr))
            out += "void f_%x(Ctx *__restrict A64_NOESC c) {\n%s}\n" % (addr, body)
        out += P.WONDER_MOON_JUMP_UPDATE_HEAD + (
            "    recomp_store32(c,(c->x[20]+101ULL),0);\n"
            + P.WONDER_MOON_JUMP_UPDATE_LABEL +
            "    recomp_store32(c,(c->x[19]+8ULL),0);\n}\n")
        out += P.WONDER_MOON_JUMP_AUX_HEAD + (
            "    recomp_store32(c,(c->x[20]+101ULL),0);\n"
            + P.WONDER_MOON_JUMP_AUX_LABEL +
            "    recomp_store32(c,(c->x[20]+8ULL),0);\n}\n")
        return out

    def test_every_new_site_once_and_order(self):
        raw = self.lifted()
        damage = P.patch_wonder_player_damage(raw)
        self.assertEqual(damage.count("    " + P.WONDER_INVINCIBLE_CALL + "\n"), 2)
        self.assertIn("L_80435918:;\n    " + P.WONDER_INVINCIBLE_CALL +
                      "\n    hos_wonder_damage_hit(c, c->x[19]);\n" + P.WONDER_DAMAGE_COST, damage)
        self.assertIn("L_80d246b0:;\n    " + P.WONDER_INVINCIBLE_CALL +
                      "\n    hos_wonder_damage_hit(c, c->x[19]);\n" + P.WONDER_DAMAGE_COST, damage)
        out = P.patch_wonder_cheats(damage)
        self.assertEqual(out.count("    " + P.WONDER_LIVES_CALL + "\n"), 1)
        self.assertIn(P.WONDER_LIVES_HEAD + "    " + P.WONDER_LIVES_CALL + "\n", out)
        self.assertEqual(out.count(P.WONDER_LIVES_SET_CALL), 1)
        self.assertIn(P.WONDER_LIVES_SET_HEAD + "    " + P.WONDER_LIVES_SET_CALL + "\n", out)
        self.assertEqual(out.count(P.WONDER_MOON_JUMP_UPDATE_CALL), 1)
        self.assertEqual(out.count(P.WONDER_MOON_JUMP_AUX_CALL), 1)
        self.assertEqual(out.count("hos_wonder_invincible_hit(c, c->x[19],"), 2)
        self.assertIn("extern void hos_wonder_lives_tick(Ctx *, uint64_t, uint64_t, uint64_t, uint64_t);", out)
        self.assertIn("extern uint32_t hos_wonder_lives_property_set("
                      "Ctx *, uint64_t, uint32_t, uint32_t, int32_t, uint64_t);", out)
        self.assertIn("extern void hos_wonder_moon_jump_tick(Ctx *, uint64_t, uint64_t, uint64_t);", out)
        self.assertNotIn("hos_wonder_moon_jump_velocity", out)
        self.assertEqual(P.patch_wonder_cheats(out), out)
        self.assertEqual(P.patch_wonder_player_damage(P.patch_wonder_player_damage(raw)), damage)
        # raw order: the new patch can also insert invincibility directly, before the cost load
        raw_out = P.patch_wonder_cheats(raw)
        self.assertIn("L_80435918:;\n    " + P.WONDER_INVINCIBLE_CALL + "\n" + P.WONDER_DAMAGE_COST, raw_out)
        self.assertIn("L_80d246b0:;\n    " + P.WONDER_INVINCIBLE_CALL + "\n" + P.WONDER_DAMAGE_COST, raw_out)
        self.assertEqual(P.patch_wonder_cheats(raw_out), raw_out)

    def test_shape_changes_stop_and_unrelated_code_is_left_alone(self):
        other = '#include "a64.h"\nvoid f_other(Ctx *c) {}\n'
        self.assertEqual(P.patch_wonder_cheats(other), other)
        raw = self.lifted()
        for bad in (
            raw.replace('recomp_store32(c,c->x[19] + 2184,(uint64_t)0);', ''),
            raw.replace("f_82a0d240(c);", "", 1),
            raw.replace(P.WONDER_MOON_JUMP_UPDATE_LABEL, "L_other:;", 1),
            raw.replace(P.WONDER_MOON_JUMP_AUX_LABEL, "L_other:;", 1),
        ):
            with self.subTest(bad=bad[:80]), self.assertRaises(RuntimeError):
                P.patch_wonder_cheats(bad)
        no_damage_shape = raw.replace("L_80435918:;\n" + P.WONDER_DAMAGE_COST, "L_other:;\n")
        with self.assertRaises(RuntimeError):
            P.patch_wonder_cheats(no_damage_shape)
        # a later lift of the old damage-only call upgrades in place, without duplicating it
        old = raw.replace("L_80d246b0:;\n" + P.WONDER_DAMAGE_COST,
                          "L_80d246b0:;\n    hos_wonder_damage_hit(c, c->x[19]);\n" + P.WONDER_DAMAGE_COST)
        upgraded = P.patch_wonder_player_damage(old)
        self.assertEqual(upgraded.count("    hos_wonder_damage_hit(c, c->x[19]);\n"), 2)
        self.assertEqual(upgraded.count(P.WONDER_INVINCIBLE_CALL), 2)


class LockoutTests(unittest.TestCase):
    def test_session_paths_lock_before_network_and_unlock_on_finalize(self):
        ldn = (ROOT / "host" / "nn_wonder_ldn.c").read_text(encoding="utf-8")
        expected = {
            "hos_wonder_discovery_socket_init": "hos_wonder_online_room(1);",
            "create_room": "hos_wonder_online_room(1);",
            "scan": "hos_wonder_online_room(1);",
            "join_room": "hos_wonder_online_room(1);",
        }
        for name, call in expected.items():
            body = block(ldn, name.startswith("hos_") and ("void " + name + "(") or ("static unsigned " + name + "("))
            self.assertIn(call, body, name)
        init = between(ldn, "HLE(_ZN2nn3ldn10InitializeEv)", "HLE(_ZN2nn3ldn8FinalizeEv)")
        self.assertIn("hos_wonder_online_room(1);", init)
        self.assertLess(init.index("hos_wonder_online_room(1)"), init.index("transition(INITIALIZED)"))
        final = between(ldn, "HLE(_ZN2nn3ldn8FinalizeEv)", "HLE(_ZN2nn3ldn8GetStateEv)")
        self.assertIn("hos_wonder_online_room(0);", final)
        # discovery init must check the online profile before any lock/socket setup
        disc = block(ldn, "void hos_wonder_discovery_socket_init(Ctx *c) {")
        self.assertLess(disc.index("wonder_profile_enabled()"), disc.index("hos_wonder_online_room(1)"))
        self.assertIn("hos_wonder_online_room(1)", disc.split("} else {")[-1])
        vi = (ROOT / "host" / "nn_vi.c").read_text(encoding="utf-8")
        room = block(vi, "void hos_wonder_online_room(int active) {")
        self.assertIn("if (active) hos_wonder_cheats_clear();", room)
        self.assertIn("rx_option_set(HOS_OPT_WONDER_ONLINE, active);", room)
        self.assertLess(room.index("if (active) hos_wonder_cheats_clear();"), room.index("hos_log("))
        # The renderer's online branch clears all gameplay cheats and persists the cleared file.
        menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
        opt = block(menu, "void menu_option_set(int id, int value) {")
        branch = between(opt, "if (id == HOS_OPT_WONDER_ONLINE) {", "if (id == HOS_OPT_WONDER_MENU)")
        self.assertIn("wonder_cheats::clear_options(", branch)
        self.assertNotIn("opts.player_damage", branch)
        self.assertIn("opts.wonder_lives", branch)
        self.assertIn("opts.wonder_invincibility", branch)
        self.assertIn("opts.wonder_moon_jump", branch)
        self.assertIn("opts.wonder_double_speed", branch)
        self.assertIn("opts.wonder_duplicate_characters", branch)
        self.assertIn("save();", branch)
        self.assertIn("menu_refresh = true;", branch)

    def test_online_room_lockout_behavior(self):
        cc = compiler_or_skip(self)
        vi = (ROOT / "host" / "nn_vi.c").read_text(encoding="utf-8")
        body = block(vi, "void hos_wonder_online_room(int active) {")
        now = vi[vi.index("int hos_wonder_online_now(void)"):]
        now = now[:now.index("\n") + 1]
        src_text = LOCKOUT_FIXTURE.replace("@BODY@", body + now)
        with tempfile.TemporaryDirectory(prefix="wonder-lockout-") as tmp:
            root = Path(tmp)
            src, exe = root / "lockout.c", root / "lockout.exe"
            src.write_text(src_text, encoding="utf-8")
            build = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)],
                                   capture_output=True, text=True)
            # The extracted function references HOS_OPT_WONDER_ONLINE and declarations from nn_vi.c's header; the
            # fixture supplies that one constant. Compile with the real vk_api enum if a header is needed.
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok lockout")


SHARED_RULES_TEST = r'''
#include "wonder_cheats.h"
#include <cassert>
#include <cstdio>
using namespace mkwvk::wonder_cheats;
int main() {
    assert(runtime_verified(Lives));
    assert(runtime_verified(Invincibility));
    assert(runtime_verified(MoonJump));
    assert(runtime_verified(DoubleMovementSpeed));
    assert(runtime_verified(DuplicateCharacters));
    int damage = 0, lives = 0, invincibility = 0, moon_jump = 0, speed = 0, duplicate = 0;
    assert(!clear_options(lives, invincibility, moon_jump, speed, duplicate));
    damage = 3, lives = invincibility = moon_jump = speed = duplicate = 1;
    assert(clear_options(lives, invincibility, moon_jump, speed, duplicate));
    assert(damage == 3 && lives == 0 && invincibility == 0 && moon_jump == 0 && speed == 0 && duplicate == 0);
    assert(!clear_options(lives, invincibility, moon_jump, speed, duplicate));
    lives = invincibility = moon_jump = 1, speed = 1, duplicate = 1;
    assert(!sanitize_new_options(lives, invincibility, moon_jump, speed, duplicate));
    assert(lives == 1 && invincibility == 1 && moon_jump == 1 && speed == 1 && duplicate == 1);
    puts("ok shared rules");
    return 0;
}
'''


class SharedSettingsAndUi(unittest.TestCase):
    def test_shared_header_rules(self):
        cc = CXX or CC
        if not cc:
            self.skipTest("no C++ compiler")
        with tempfile.TemporaryDirectory(prefix="wonder-shared-rules-") as tmp:
            root = Path(tmp)
            src, exe = root / "shared_rules.cpp", root / "shared_rules.exe"
            src.write_text(SHARED_RULES_TEST, encoding="utf-8")
            build = subprocess.run([cc, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                                    "-I", str(ROOT / "gpu" / "vk"), str(src), "-o", str(exe)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok shared rules")

    def test_shared_rows_both_views_and_defaults(self):
        from menu_model_fixture import module_rows
        rows = [r for r in module_rows(ROOT) if r["file"] == "cheats.cpp"]
        self.assertEqual([r["key"] for r in rows], [
            '"yoshi_nabbit_damage"', '"wonder_99_lives"', '"wonder_invincibility"', '"wonder_moon_jump"',
            '"wonder_double_movement_speed"', '"wonder_super_speed_factor"', '"wonder_duplicate_characters"'])
        factor = rows.pop(5)
        self.assertEqual((factor["label"], factor["value"], factor["lo"], factor["hi"]), ('"Speed"', "&opts.wonder_speed_factor", "2", "10"))
        self.assertIn("opts.wonder_double_speed != 0", factor["shown"])
        yoshi = rows[0]
        self.assertEqual((yoshi["page"], yoshi["label"], yoshi["value"], yoshi["hi"]),
                         ("cheats", '"Yoshi & Nabbit damage"', "&opts.player_damage", "3"))
        self.assertEqual(yoshi["choices"], '{"Off", "1 hit", "2 hits", "3 hits"}')
        self.assertIn("menu_wonder_online()", yoshi["locked"])
        expected = [
            ("wonder_99_lives", "99 Lives", "&opts.wonder_lives", "Lives"),
            ("wonder_invincibility", "Invincibility", "&opts.wonder_invincibility", "Invincibility"),
            ("wonder_moon_jump", "Moon Jump", "&opts.wonder_moon_jump", "MoonJump"),
            ("wonder_double_movement_speed", "Super Speed", "&opts.wonder_double_speed",
             "DoubleMovementSpeed"),
            ("wonder_duplicate_characters", "Duplicate characters", "&opts.wonder_duplicate_characters",
             "DuplicateCharacters"),
        ]
        for row, (key, label, value, feature) in zip(rows[1:], expected):
            self.assertEqual(row["page"], "cheats")
            self.assertEqual(row["key"], '"%s"' % key)
            self.assertEqual(row["label"], '"%s"' % label)
            self.assertEqual(row["value"], value)
            self.assertEqual(row["kind"], "menu::Kind::Toggle")
            self.assertEqual((row["lo"], row["hi"]), ("0", "1"))
            self.assertEqual(row["preset_exempt"], "true")
            self.assertIn("cheat_lock(wonder_cheats::%s)" % feature, row["locked"])
        cheats = (ROOT / "gpu" / "vk" / "menu" / "cheats.cpp").read_text(encoding="utf-8")
        self.assertIn('const char* const kOnlineLock = "Not available while playing online.";', cheats)
        self.assertIn('"Unavailable: runtime support for this cheat has not been verified for this game version.";',
                      cheats)
        self.assertIn("if (menu_wonder_online()) return kOnlineLock;", cheats)
        self.assertIn("return wonder_cheats::runtime_verified(feature) ? nullptr : kUnverifiedLock;", cheats)

        layout = (ROOT / "gpu" / "vk" / "pc_settings_layout.h").read_text(encoding="utf-8")
        match = re.search(r"PCS_LINES\(kCheats,(.*?)\);", layout, re.S)
        self.assertIsNotNone(match)
        keys = re.findall(r'\{"([^"]+)"\}', match.group(1))
        self.assertEqual(keys, ["yoshi_nabbit_damage", "wonder_99_lives", "wonder_invincibility",
                                    "wonder_moon_jump", "wonder_double_movement_speed", "wonder_super_speed_factor", "wonder_duplicate_characters"])

        header = (ROOT / "gpu" / "vk" / "vk_menu.h").read_text(encoding="utf-8")
        for field in ("wonder_lives", "wonder_invincibility", "wonder_moon_jump", "wonder_double_speed",
                      "wonder_duplicate_characters"):
            self.assertRegex(header, r"\bint %s = 0;" % field)
        replay = (ROOT / "gpu" / "vk" / "vk_replay.cpp").read_text(encoding="utf-8")
        self.assertIn("if (id == HOS_OPT_WONDER_LIVES) return opts.wonder_lives;", replay)
        self.assertIn("if (id == HOS_OPT_WONDER_INVINCIBLE) return opts.wonder_invincibility;", replay)
        self.assertIn("if (id == HOS_OPT_WONDER_MOON_JUMP) return opts.wonder_moon_jump;", replay)
        self.assertIn("if (id == HOS_OPT_WONDER_DOUBLE_SPEED) return opts.wonder_double_speed;", replay)
        self.assertIn("if (id == HOS_OPT_WONDER_DUPLICATE_CHARACTERS) return opts.wonder_duplicate_characters;", replay)
        menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
        self.assertIn("wonder_cheats::sanitize_new_options(opts.wonder_lives, opts.wonder_invincibility, "
                      "opts.wonder_moon_jump,", menu)
        self.assertIn("opts.wonder_double_speed, opts.wonder_duplicate_characters)", menu)

    def test_both_views_show_localized_locks(self):
        menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
        model = (ROOT / "gpu" / "vk" / "menu_model.cpp").read_text(encoding="utf-8")
        # Insert: locked rows refuse changes, are drawn fixed, and show their translated reason in the help box.
        self.assertIn("if (s.locked) v.locked = text_of(s.locked());", model)
        self.assertIn("if (s.locked && s.locked()) return o;", model)
        self.assertIn("if (r.setting && r.value == value && r.setting->locked && r.setting->locked()) return true;",
                      menu)
        self.assertIn("if (row_fixed(r.value)) return;", menu)
        self.assertIn("if (const char* locked = selr.setting->locked()) hint = locked;", menu)
        # PC Settings: greyed, refused, and its note is the translated locked reason.
        self.assertIn("bool pcs_locked(const Row& r) { return (r.value && row_fixed(r.value)) || "
                      "(r.setting && r.setting->locked && r.setting->locked()); }", menu)
        self.assertIn("if (pcs_locked(r)) out->flags |= MKWVK_PCM_GREY;", menu)
        self.assertIn("if (locked) note = i18n::tr(locked);", menu)
        self.assertIn("if (locked) return MKWVK_PCM_DID_REFUSE;", menu)

    def test_new_texts_translated_in_every_table(self):
        from menu_model_fixture import module_rows
        rows = [r for r in module_rows(ROOT) if r["file"] == "cheats.cpp"][1:]
        catalog = (ROOT / "gpu" / "vk" / "menu_i18n.h").read_text(encoding="utf-8")
        texts = [r["label"][1:-1] for r in rows] + [r["help"][1:-1] for r in rows]
        texts += ["Not available while playing online.",
                  "Unavailable: runtime support for this cheat has not been verified for this game version."]
        for text in texts:
            self.assertEqual(catalog.count('    {"%s",' % text), 15, text)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--cc")
    ap.add_argument("--cxx")
    known, rest = ap.parse_known_args()
    CC = known.cc or CC
    CXX = known.cxx or CXX
    unittest.main(argv=[sys.argv[0]] + rest, verbosity=2)
